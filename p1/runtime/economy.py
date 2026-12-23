"""Team timing and actual usage. Per-request usage remains the billing source."""

import hashlib
import time
import asyncio
import tempfile
from pathlib import Path
import metering
import installation
import pricing
import experience
import planning
import survey

PRIMARY = "gpt-6.3-astra"
_CACHE = (0, {})


def supported(rows, book):
    out = {}
    for row in rows:
        key = row.get("model")
        rate = pricing.rate(key, book)
        efforts = [
            e["reasoningEffort"]
            for e in row.get("supportedReasoningEfforts", [])
            if e.get("reasoningEffort")
            in ("low", "medium", "high", "xhigh", "max", "ultra")
        ]
        if (
            key
            and efforts
            and not row.get("hidden")
            and all(rate.get(k) for k in ("credits", "short", "long"))
        ):
            out[key] = dict(efforts=efforts, credits=rate["credits"])
    return out


async def discover(folder):
    from worker import Codex

    client = Codex("models", lambda *a, **kw: None, folder)
    client.workspace = True
    try:
        return await asyncio.wait_for(client.open(catalog_only=True), 12)
    finally:
        await client.close()


def catalog(book):
    global _CACHE
    t, rows = _CACHE
    if time.monotonic() - t > 300 or not rows:
        if not installation.cli().is_file():
            return {}
        try:
            base = installation.APP.parent / "work/p2"
            base.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                folder = Path(tmp) / "workspace"
                folder.mkdir()
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    rows = asyncio.run(discover(folder))
                else:
                    return {}
                _CACHE = (time.monotonic(), rows)
        except (OSError, ValueError, RuntimeError, TimeoutError, KeyError, EOFError):
            return {}
    return supported(rows, book)


def estimate(tokens, rate):
    return round(sum(a * b for a, b in zip(tokens, rate["credits"])) / 1e6, 7)


def alternatives(plan, available, book):
    from routing import TIERS

    out = {}
    for n in plan["nodes"]:
        if n.get("mode") != "codex":
            continue
        current = n["model"]
        if current not in TIERS:
            continue
        candidates = []
        for m in TIERS[TIERS.index(current) :]:
            efforts = available.get(m, {}).get("efforts", [])
            for e in ("medium", "high", "xhigh"):
                if (
                    e not in efforts
                    or m == current
                    and planning.EFFORT[e] <= planning.EFFORT.get(n["effort"], 0)
                ):
                    continue
                pred = planning.predict(
                    n["files"], m, e, n.get("delivery", "workspace"), book, []
                )
                candidates.append(
                    dict(
                        model=m,
                        effort=e,
                        rate=pricing.rate(m, book)["credits"][2],
                        seconds=pred["seconds"],
                    )
                )
                break
        if candidates:
            # First favor a larger family for persistent logical faults. Same-model
            # escalation remains available when no larger family is supported.
            out[n["id"]] = min(
                candidates, key=lambda v: (v["model"] == current, v["rate"])
            )
    for item in out.values():
        item.pop("rate", None)
    return out


def quote(
    plan, book, runs, primary=PRIMARY, *, available=None, facts=None, native=None
):
    """Check models and plan elapsed time. Only reported usage has a price."""
    import cost_profile
    import dsh_native

    host = native or dsh_native.HOST.get()
    if host:
        primary = host["primary"]
    elif not pricing.rate(primary, book).get("credits"):
        raise ValueError("主会话缺少可核对的费率，未启动")
    if available is None:
        available = (
            catalog(book)
            if any(
                n["mode"] == "codex" and not n["model"].startswith("dsh:")
                for n in plan["nodes"]
            )
            else {}
        )
    facts = facts or {}
    records = experience.load(runs)
    rows, workers = {}, []
    for n in plan["nodes"]:
        pm = n["mode"] == "pm"
        mode = "pm" if pm else n.get("delivery", "workspace")
        model = primary if pm else n["model"]
        effort = "host" if pm else n["effort"]
        if not pm:
            workers.append(model)
            for cfg in [n] + ([n["fallback"]] if n.get("fallback") else []):
                native_node = cfg["model"].startswith("dsh:")
                if native_node and (not host or mode != "source"):
                    raise ValueError("DSH 独立节点请选 delivery=source")
                pool = host["models"] if native_node else available
                if cfg["effort"] not in pool.get(cfg["model"], {}).get("efforts", []):
                    raise ValueError(
                        n["id"] + " 型号或强度不可用，请按 models 重新配置"
                    )
        row = planning.predict(n["files"], model, effort, mode, book, records)
        row.update(model=model)
        if not pm:
            row["effort"] = effort
            size = sum(
                facts.get(k, {}).get("size", 0)
                for k in n.get("references", list(facts))
            )
            observed = cost_profile.calibrate(
                records, experience.signature(n["files"]), model, effort, mode, size
            )
            if observed:
                row.update(
                    seconds=observed["seconds"],
                    calibration=dict(
                        contextBytes=size,
                        requests=observed["requestCount"],
                        samples=observed["samples"],
                        medianTokens=observed["tokens"],
                    ),
                )
        row["seconds"] = round(row["seconds"] + survey.penalty(n["files"], facts), 1)
        rows[n["id"]] = row
    coordination = planning.overhead(plan["nodes"], records, book, primary)
    schedule = planning.schedule(plan, rows)
    result = dict(
        primary=primary,
        worker=" / ".join(dict.fromkeys(workers)) or "经理独立交付",
        perNode=rows,
        schedule=schedule,
        coordination=coordination,
        alternatives=alternatives(plan, available, book),
        projectedSeconds=round(schedule["peak"] + coordination["seconds"], 1),
    )
    if host:
        result["dsh"] = host
    else:
        result["pmRate"] = pricing.rate(primary, book)
    if "targetCredits" in plan:
        result["target"] = plan["targetCredits"]
    return result


def preflight(*args, **kwargs):
    return quote(*args, **kwargs)


def host_cost(state):
    # Only the host-bound thread and the original turn may supply PM usage.
    import monitor

    tid = survey.THREAD.get()
    quote = state.get("estimate") or {}
    if not tid or not state.get("turnRef") or not quote.get("pmRate"):
        return None
    if monitor.snapshot(tid).get("state") in ("unavailable", "waiting"):
        return None
    return monitor.reader(tid.lower()).costs.charge(
        state["turnRef"], quote["pmRate"], quote["primary"]
    )


def refresh_budget(state, root=None):
    """Refresh from cumulative meters. Never add a previous snapshot to a new one."""
    import live_budget

    if not state.get("estimate"):
        return None
    if root is not None:
        import routing

        phases = routing.receipts(root)
        if phases:
            state["stageBudget"] = metering.aggregate([p["cost"] for p in phases])
    manager = host_cost(state)
    result = live_budget.snapshot(state, manager)
    state["budgetLive"] = result
    return result


def check_start(projection, plan, turn):
    state = dict(
        estimate=projection,
        plan=plan,
        turnRef=(turn or {}).get("key"),
        final=next(n["id"] for n in plan["nodes"] if n["mode"] == "pm"),
        tasks={n["id"]: {"status": "waiting"} for n in plan["nodes"]},
    )
    live = refresh_budget(state)
    if live.get("exhausted"):
        raise ValueError(f"已上报 {live['known']:.3f} 积分，已达到指定预算，未启动。")
    return live


def allow_fallback(state, k):
    return bool(state.get("estimate") and not refresh_budget(state).get("exhausted"))


def ledger(state, manager=None):
    """Reported charges only. The PM turn may span more than one run."""
    if not state.get("estimate") or state["estimate"].get("dsh"):
        return
    import live_budget

    live = live_budget.snapshot(state, manager)
    known = live["known"]
    complete = state.get("status") == "delivered" and not live["partial"]
    if manager and manager.get("credits") != live["manager"]:
        manager = None
    charges = dict(
        pm=manager,
        reportedManager=live["manager"],
        managerKnown=round(known - live["nodes"], 10),
        known=known,
        complete=complete,
        partial=not complete,
    )
    if "target" in live:
        charges.update(target=live["target"], remaining=live["remaining"])
    state["charges"] = charges


def binding(turn):
    return (
        hashlib.sha256(turn.encode()).hexdigest()
        if isinstance(turn, str) and turn
        else None
    )


class Turns:
    """Delta of cumulative host counters, isolated by the host turn, never by the latest chat."""

    def __init__(self):
        self.previous = None
        self.active = None
        self.rows = {}
        self.model = ""

    def ingest(self, p):
        kind = p.get("type")
        if kind in ("task_started", "turn_started"):
            k = binding(p.get("turn_id"))
            if k and k != self.active:
                self.active = k
                self.rows[k] = dict(base=self.previous, closed=False, model=self.model)
                if len(self.rows) > 96:
                    del self.rows[next(iter(self.rows))]
            return
        if p.get("turn_id") and binding(p["turn_id"]) != self.active:
            return
        row = self.rows.get(self.active)
        if kind in ("turn_context", "thread_settings_applied"):
            name = (p.get("thread_settings") or p).get("model")
            if isinstance(name, str) and name:
                self.model = name
                if row:
                    if row.get("meter") and name != row.get("model"):
                        row["mixed"] = True
                    row["model"] = name
        elif kind in ("task_complete", "turn_complete", "turn_aborted") and row:
            row["closed"] = True
        elif kind == "token_count":
            info = p.get("info") or {}

            def convert(counts):
                if not isinstance(counts, dict):
                    return {}
                return {
                    dst: counts[src]
                    for src, dst in (
                        ("input_tokens", "inputTokens"),
                        ("cached_input_tokens", "cachedInputTokens"),
                        ("cache_write_input_tokens", "cacheWriteInputTokens"),
                        ("output_tokens", "outputTokens"),
                        ("total_tokens", "totalTokens"),
                        ("reasoning_output_tokens", "reasoningOutputTokens"),
                    )
                    if src in counts
                }

            total = convert(info.get("total_token_usage"))
            if not metering.counts(total):
                return
            self.previous = total
            if not row or row["closed"]:
                return
            base = row["base"] or {}
            delta = {k: v - base.get(k, 0) for k, v in total.items()}
            if not metering.counts(delta) or delta["totalTokens"] < row.get(
                "tokens", 0
            ):
                row["mixed"] = True
                return
            if delta["totalTokens"]:
                metering.update(
                    row, dict(total=delta, last=convert(info.get("last_token_usage")))
                )

    def charge(self, key, price, model):
        row = self.rows.get(key)
        if (
            not row
            or not row.get("meter")
            or row.get("mixed")
            or row.get("model") != model
        ):
            return None
        cost = metering.one(None, dict(**row, price=price), {})
        return dict(
            model=model,
            closed=row["closed"],
            **{
                k: cost[k]
                for k in (
                    "tokens",
                    "credits",
                    "usd",
                    "input",
                    "cached",
                    "output",
                    "written",
                )
            },
        )

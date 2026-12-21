"""Autonomous team cost estimates. Per-request usage remains the billing source."""

import hashlib
import json
from statistics import median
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
SOLO = (12688, 234717, 7463)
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


def reference(book, primary):
    rate = pricing.rate(primary, book)
    if not rate.get("credits"):
        return None
    return estimate(SOLO, rate)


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
                        credits=pred["credits"],
                        seconds=pred["seconds"],
                    )
                )
                break
        if candidates:
            # First favor a larger family for persistent logical faults. Same-model
            # escalation remains available when no larger family is supported.
            out[n["id"]] = min(
                candidates, key=lambda v: (v["model"] == current, v["credits"])
            )
    return out


def quote(
    plan, book, runs, primary=PRIMARY, *, available=None, facts=None, native=None
):
    import dsh_native

    host = native or dsh_native.HOST.get()
    if host:
        return host_quote(plan, book, runs, host, available, facts)
    delegated = any(n.get("mode") == "codex" for n in plan["nodes"])
    if delegated and available is None:
        available = catalog(book)
    if delegated and not available:
        raise ValueError("未取得可用型号与档位，未启动。请检查本机 Codex 隔离运行时")
    solo = reference(book, primary)
    if not solo:
        raise ValueError("主会话缺少可核对的费率，未启动")
    pmRate = pricing.rate(primary, book)
    target = plan.get("targetCredits", solo)
    records = experience.load(runs)
    history = {}
    if runs:
        for f in sorted(runs.glob("*/state.json"), reverse=True)[:12]:
            try:
                if (
                    f.is_symlink()
                    or f.parent.is_symlink()
                    or f.stat().st_size > 8000000
                ):
                    continue
                old = json.loads(f.read_bytes())
                if (
                    old["status"] != "delivered"
                    or old["plan"]["name"] != plan["name"]
                    or old.get("previous")
                ):
                    continue
                for prev in old["plan"]["nodes"]:
                    row = old["tasks"][prev["id"]]
                    if (
                        prev.get("mode") != "codex"
                        or not prev.get("files")
                        or not row.get("meter")
                    ):
                        continue
                    m = row["meter"]
                    sig = (
                        row["model"],
                        row["effort"],
                        tuple(sorted(prev["files"])),
                        prev.get("delivery", "workspace"),
                    )
                    history.setdefault(sig, []).append(
                        estimate(
                            (
                                m["input"] + m.get("written", 0),
                                m["cached"],
                                m["output"],
                            ),
                            pricing.rate(row["model"], book),
                        )
                    )
            except (ValueError, KeyError, OSError, TypeError, AttributeError):
                continue
    facts = facts or {}

    def adjust(row, model, files, refs=None):
        if facts:
            scope = facts if refs is None else {k: facts[k] for k in refs if k in facts}
            extra = estimate(
                (sum(x.get("size", 0) for x in scope.values()) // 3, 0, 0),
                pricing.rate(model, book),
            )
            row["referenceCredits"] = extra
            row["credits"] = round(row["credits"] + extra, 7)
            row["seconds"] = round(row["seconds"] + survey.penalty(files, facts), 1)

    costs = {}
    workers = []
    for n in plan["nodes"]:
        mode = "pm" if n["mode"] == "pm" else n.get("delivery", "workspace")
        if mode == "pm":
            row = planning.predict(n["files"], primary, "host", mode, book, records)
            adjust(row, primary, n["files"])
            manager = row["credits"]
            costs[n["id"]] = dict(row, model=primary)
            continue

        def price(config):
            model, effort = config["model"], config["effort"]
            if effort not in available.get(model, {}).get("efforts", []):
                raise ValueError(n["id"] + " 型号或强度不可用，请按 models 重新配置")
            row = planning.predict(n["files"], model, effort, mode, book, records)
            sample = history.get((model, effort, tuple(sorted(n["files"])), mode))
            if sample:
                row.update(credits=round(median(sample), 7), measured=True)
            adjust(row, model, n["files"], n.get("references"))
            return dict(row, model=model, effort=effort)

        row = price(n)
        cost, seen = row["credits"], row["measured"]
        workers.append(n["model"])
        costs[n["id"]] = row
        base = estimate(
            (14000, 0, 0) if mode == "source" else (17570, 61165, 0),
            pricing.rate(n["model"], book),
        )
        extra = cost * 0.25 if seen else max(0, cost - base) + base * 0.25
        costs[n["id"]]["stress"] = round(cost + extra, 7)
        if n.get("fallback"):
            costs[n["id"]]["reserve"] = price(n["fallback"])["credits"]
    node = round(sum(c["credits"] for c in costs.values() if "effort" in c), 7)
    extra = planning.overhead(plan["nodes"], records, book, primary)
    manager = round(manager + extra["credits"], 7)
    total = round(manager + node, 7)
    stress = round(manager + sum(c.get("stress", 0) for c in costs.values()), 7)
    return dict(
        primary=primary,
        alternatives=alternatives(plan, available or {}, book),
        worker=" / ".join(dict.fromkeys(workers)) or "经理独立交付",
        solo=solo,
        manager=manager,
        node=node,
        total=total,
        stress=stress,
        atRisk=stress > target,
        perNode=costs,
        schedule=planning.schedule(plan, costs),
        pmRate=pmRate,
        target=target,
        over=total > target,
        coordination=extra,
        successCost=planning.success_cost(total, list(costs.values())),
        projectedSeconds=round(
            planning.schedule(plan, costs)["peak"] + extra["seconds"], 1
        ),
        basis="按文件、档位、历史用量及集成返工估算",
    )


def host_quote(plan, book, runs, host, available, facts):
    # Codex credit limits apply only to the Codex share. Never price DSH as GPT.
    rows = {}
    workers = [n for n in plan["nodes"] if n["mode"] == "codex"]
    native = host["models"]
    if available is None:
        available = (
            catalog(book)
            if any(not n["model"].startswith("dsh:") for n in workers)
            else {}
        )
    for node in workers:
        model = node["model"]
        if model.startswith("dsh:"):
            if node.get("delivery") != "source":
                raise ValueError("DSH 独立节点请选 delivery=source")
            for cfg in [node] + ([node["fallback"]] if node.get("fallback") else []):
                if cfg["effort"] not in native.get(cfg["model"], {}).get("efforts", []):
                    raise ValueError("DSH 型号或强度不可用，未替换")
            rows[node["id"]] = dict(model=model, effort=node["effort"], credits=None)
        else:
            if node["effort"] not in available.get(model, {}).get("efforts", []):
                raise ValueError("Codex 型号或强度不可用，未替换")
            mode = node.get("delivery", "workspace")

            def predict(cfg):
                if cfg["effort"] not in available.get(cfg["model"], {}).get(
                    "efforts", []
                ):
                    raise ValueError("Codex 备选不可用")
                return planning.predict(
                    node["files"],
                    cfg["model"],
                    cfg["effort"],
                    mode,
                    book,
                    experience.load(runs),
                )

            row = predict(node)
            if facts:
                extra = estimate(
                    (sum(x.get("size", 0) for x in facts.values()) // 3, 0, 0),
                    pricing.rate(model, book),
                )
                row["credits"] += extra
            if node.get("fallback"):
                row["reserve"] = predict(node["fallback"])["credits"]
            rows[node["id"]] = dict(
                row, model=model, effort=node["effort"], stress=row["credits"] * 1.25
            )
    total = sum(x["credits"] or 0 for x in rows.values())
    stress = sum(x.get("stress", 0) for x in rows.values())
    target = plan.get("targetCredits", reference(book, PRIMARY))
    return dict(
        dsh=host,
        primary=host["primary"],
        worker=" / ".join(n["model"] for n in workers),
        perNode=rows,
        solo=None,
        manager=None,
        node=total,
        total=total,
        stress=stress,
        target=target,
        over=total > target,
        atRisk=stress > target,
        alternatives=alternatives(plan, available, book),
        coordination=None,
        successCost=None,
        basis="仅 Codex 节点积分预估，DSH 另计，非全组总价",
    )


def preflight(*args, **kwargs):
    plan = args[0]
    projection = quote(*args, **kwargs)
    if projection["atRisk"] and not plan.get("budgetReason"):
        rows = projection["perNode"]
        largest = max(
            (k for k in rows if "stress" in rows[k]),
            key=lambda k: rows[k]["stress"],
            default="项目经理",
        )
        raise ValueError(
            "预算预检，节点未启动。"
            + ("仅 Codex 部分，DSH 另计。" if projection.get("dsh") else "全组")
            + f"估计 {projection['total']:.3f} 积分，输出增加时可能达 {projection['stress']:.3f}，目标 {projection['target']:.3f}。先查 {largest}，不得削弱验收。保留必要的推理档位，节省重复工作或用 budgetReason 说明质量取舍，不得上调目标。"
        )
    return projection


def allow_fallback(state, k):
    s = state.get("estimate")
    if not s:
        return False
    reserve = s["perNode"][k].get("reserve")
    if not reserve:
        return False
    cost = s["manager"] or 0
    for key, row in state["tasks"].items():
        if key == state["final"]:
            continue
        expected = s["perNode"][key]
        spent = 0
        for t in [*state.get("previous", {}).get(key, []), row]:
            if t.get("meter") and t.get("price", {}).get("credits"):
                m = t["meter"]
                spent += estimate(
                    (m["input"] + m.get("written", 0), m["cached"], m["output"]),
                    t["price"],
                )
            elif key == k:
                return False
        cost += max(
            spent,
            (expected.get("stress", expected["credits"]) or 0)
            + (
                expected.get("reserve", 0)
                if row.get("escalated") or row.get("escalate")
                else 0
            ),
        )
    return cost + reserve <= s["target"]


def ledger(state, manager=None):
    """Keep the measured node subtotal intact. Never assume a missing PM costs zero."""
    s = state.get("estimate")
    if not s:
        return
    if s.get("dsh"):
        return
    nodes = state["budget"]
    done = state.get("status") == "delivered"
    partial = nodes["partial"] or nodes.get("credits") is None
    known = nodes.get("credits") or 0
    stages = state.get("stageBudget", {})
    partial = partial or stages.get("partial", 0)
    pm = manager.get("credits") if manager else None
    extra = stages.get("credits") or 0
    known += extra
    if pm is not None:
        known += pm
    complete = bool(
        done and not partial and manager and manager.get("closed") and pm is not None
    )
    prediction = (
        known
        if complete
        else max(nodes.get("credits") or 0, 0 if done and not partial else s["node"])
        + max((pm or 0) + extra, s["manager"])
    )
    state["charges"] = dict(
        pm=manager,
        managerKnown=round((pm or 0) + extra, 8),
        known=round(known, 8),
        complete=complete,
        forecast=round(prediction, 8),
        remaining=round(s["target"] - known, 8),
        premium=round((prediction / s["solo"] - 1) * 100, 2) if s["solo"] else None,
    )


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

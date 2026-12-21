"""Isolated DSH source requests. The host holds the provider, never its credentials here."""

import asyncio
from contextvars import ContextVar
import json
import re
import secrets

HOST = ContextVar("dsh_host", default=None)


class Source:
    direct = True
    proc = None
    violations = False

    def __init__(self, folder, record):
        self.folder = folder
        self.record = record
        self.messages = []

    async def open(self, instructions, tools, requested, effort):
        self.model = requested
        self.effort = effort
        self.instructions = instructions
        self.record(
            "start",
            thread="dsh-" + secrets.token_hex(16),
            ephemeral=True,
            model=requested,
            effort=effort,
        )

    async def turn(self, prompt, tag):
        from engine import save, read

        nonce = secrets.token_hex(16)
        self.messages.append(
            dict(
                role="user",
                content=[
                    dict(
                        type="text",
                        text=prompt
                        + "\nJSON schema: "
                        + json.dumps(self.schema, ensure_ascii=False),
                    )
                ],
            )
        )
        request = self.folder / ("dsh-" + nonce + ".job")
        reply = request.with_suffix(".reply")
        save(
            request,
            dict(
                id=nonce,
                model=self.model,
                effort=self.effort,
                system=self.instructions,
                messages=self.messages,
            ),
        )
        try:
            async with asyncio.timeout(510):
                while not reply.exists():
                    await asyncio.sleep(0.15)
            row = read(reply)
            self.record("native", receipt=row["receipt"])
            if row.get("error") or row["receipt"].get("resolved") != self.model:
                raise RuntimeError(row.get("error") or "DSH 型号不一致")
            if getattr(self, "receipt", None):
                self.receipt()
                self.receipt = None
            text = row["text"].strip()
            if text.startswith(("```json\n", "```\n")) and text.endswith("```"):
                text = text.split("\n", 1)[1][:-3].strip()
            self.final_answer = text
            self.messages.append(
                dict(role="assistant", content=[dict(type="text", text=text)])
            )
        finally:
            request.unlink(missing_ok=True)
            reply.unlink(missing_ok=True)

    async def verify_history(self):
        # A provider stream does not create any host chat.
        return

    async def close(self):
        self.messages.clear()


def exchange(args):
    import gateway
    from engine import read, save

    rid = args["run"]
    if gateway.current() != rid:
        return dict(active=False)
    root = gateway.folder(rid)
    state = read(root / "state.json")
    if state["status"] not in gateway.BUSY or not state.get("estimate", {}).get("dsh"):
        return dict(active=False)
    jobs = []
    live = []
    possible = False
    for n in state["plan"]["nodes"]:
        k = n["id"]
        t = state["tasks"][k]
        if not n.get("model", "").startswith("dsh:") or t["status"] in (
            "done",
            "cancelled",
            "failed",
        ):
            continue
        possible = True
        if t["status"] != "running" or not t.get("attempt"):
            continue
        folder = root / k / str(t["attempt"])
        for p in folder.glob("dsh-*.job"):
            if p.is_symlink() or not re.fullmatch("dsh-[a-f0-9]{32}", p.stem):
                continue
            job = read(p)
            if (
                job["id"] != p.stem[4:]
                or job["model"] not in state["estimate"]["dsh"]["models"]
            ):
                continue
            live.append(job["id"])
            claim = p.with_suffix(".claim")
            if "response" in args:
                answer = args["response"]
                if (
                    answer["receipt"]["id"] == job["id"]
                    and claim.is_file()
                    and not p.with_suffix(".reply").exists()
                ):
                    save(p.with_suffix(".reply"), answer)
                    return dict(saved=True)
            else:
                try:
                    claim.touch(exist_ok=False)
                except FileExistsError:
                    continue
                jobs.append(job)
    return dict(active=possible, jobs=jobs, live=live)


def capture(args):
    import gateway
    from engine import read, save

    path = gateway.folder(args["run"])
    if not read(path / "state.json").get("estimate", {}).get("dsh"):
        return dict(ok=False)
    # First attribution wins, even if two projects share the same host turn.
    target = path / "manager-usage.json"
    with gateway.lock(path.parent.parent / "meter.lock"):
        entries = read(target) if target.is_file() else {}
        for row in args["rows"]:
            if not re.fullmatch(r"\d+", row["id"]):
                raise ValueError("无效调用标识")
            owner = path.parent.parent / ("meter-" + row["id"])
            if not owner.exists():
                save(owner, path.name)
            if read(owner) == path.name:
                entries[row["id"]] = row
        save(target, entries)
    return dict(ok=True)


RATES = {
    "deepseek-flash": (0.15, 0.003, 0.6),
    "deepseek-v4-flash": (0.15, 0.003, 0.6),
    "deepseek-v4-flash-vision-exp": (0.15, 0.003, 0.6),
    "deepseek-v4-pro": (0.66, 0.022, 1.98),
}


def priced(row):
    r = dict(row)
    rate = RATES.get(r.get("model"))
    if (
        rate
        and r.get("provider") in ("deepseek-account", "deepseek-official")
        and not r.get("written")
        and all(type(r.get(k)) is int for k in ("input", "cached", "output"))
    ):
        lo = (
            sum(rate[i] * r[k] for i, k in enumerate(("input", "cached", "output")))
            / 1e6
        )
        r.update(low=round(lo, 10), high=round(lo * 2, 10))
    return r


def bill(state, folder):
    from engine import read

    f = folder / "manager-usage.json"
    items = []
    if f.is_file():
        items = [dict(priced(x), role="经理", route="DSH") for x in read(f).values()]
    if not items:
        items.append(dict(role="经理", route="DSH"))

    def codex(role, c, model):
        usd = c.get("usd")
        items.append(
            dict(
                role=role,
                route="Codex",
                model=model,
                low=usd,
                high=usd,
                credits=c.get("credits"),
                **{
                    k: c.get(k)
                    for k in ("input", "output", "cached", "tokens", "written")
                },
            )
        )

    for k, t in state["tasks"].items():
        for a in [*state.get("previous", {}).get(k, []), t]:
            if (
                a.get("local")
                or a.get("manager")
                or not a.get("attempt")
                or a.get("reused")
            ):
                continue
            label = k + " · " + str(a["attempt"])
            if (a.get("model") or "").startswith("dsh:"):
                rows = a.get("requests", {})
                for r in list(rows.values()) or [{}]:
                    items.append(dict(priced(r), role=label, route="DSH"))
            else:
                codex(label, a.get("cost", {}), a.get("model"))
    for stage in state.get("managerStages", []):
        codex("经理委派", stage["cost"], stage.get("model"))

    def subtotal(field):
        values = [x[field] for x in items if x.get(field) is not None]
        return round(sum(values), 10) if values else None

    missing = sum(x.get("tokens") is None for x in items)
    unknown = sum(x.get("low") is None for x in items)
    allin = sum(
        (x.get("tokens") or 0) - (x.get("output") or 0)
        for x in items
        if x.get("tokens") is not None
    )
    hit = (
        round((subtotal("cached") or 0) / allin, 6)
        if allin and not missing and all(x.get("cached") is not None for x in items)
        else None
    )
    return dict(
        rows=items,
        tokens=subtotal("tokens"),
        input=allin if subtotal("tokens") is not None else None,
        cached=subtotal("cached"),
        output=subtotal("output"),
        hitRate=hit,
        missing=missing,
        unpriced=unknown,
        low=subtotal("low"),
        high=subtotal("high"),
        codexCredits=subtotal("credits"),
        currency="USD",
        actual=None,
        source="DeepSeek API 2026-12-21 谷峰区间 https://api-docs.deepseek.com/quick_start/pricing/ · Codex 按请求费率快照或随包参考价；只含已知模型调用，非实扣",
    )

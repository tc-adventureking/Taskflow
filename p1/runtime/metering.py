"""Use cumulative Codex usage once per attempt. Never count cached or reasoning tokens twice."""

from functools import lru_cache
import json
import pricing

COUNTS = ("input", "cached", "output", "written")


def number(x):
    return type(x) is int and 0 <= x < 10**14


def counts(raw):
    if not isinstance(raw, dict):
        return None
    i, c, o, w, r, total = [
        raw.get(
            k, 0 if k in ("cacheWriteInputTokens", "reasoningOutputTokens") else None
        )
        for k in (
            "inputTokens",
            "cachedInputTokens",
            "outputTokens",
            "cacheWriteInputTokens",
            "reasoningOutputTokens",
            "totalTokens",
        )
    ]
    if (
        not all(map(number, [i, c, o, w, r, total]))
        or c + w > i
        or r > o
        or total != i + o
    ):
        return None
    return dict(
        input=i - c - w, cached=c, output=o, written=w, reasoning=r, tokens=total
    )


def update(row, raw):
    if not isinstance(raw, dict):
        return
    total = raw.get("total") or {}
    tok = total.get("totalTokens") if isinstance(total, dict) else None
    if not number(tok) or tok < (row.get("tokens") or 0):
        return
    before = row.get("meter") or {}
    if before and tok == before["tokens"]:
        return
    row["tokens"] = tok
    cur = counts(total)
    if cur is None:
        row.pop("meter", None)
        return
    # The API context cutoff is per request, never per node or entire workflow.
    last = counts(raw.get("last"))
    known = before.get("split", True)
    parts = before.get("long", [0, 0, 0, 0])
    if last and all(cur[k] - before.get(k, 0) == last[k] for k in COUNTS):
        if last["tokens"] - last["output"] > pricing.LIMIT:
            parts = [parts[i] + last[k] for i, k in enumerate(COUNTS)]
    elif cur["tokens"] - cur["output"] > pricing.LIMIT:
        known = False
    row["meter"] = dict(**cur, long=parts, split=known)


@lru_cache(maxsize=256)
def trace(path, size, mtime):
    row = {}
    if size > 16 * 1024 * 1024:
        return row
    with path.open(encoding="utf8") as f:
        for line in f:
            try:
                event = json.loads(line)
                if isinstance(event, dict) and event.get("event") == "usage":
                    update(row, event.get("usage"))
            except (ValueError, RecursionError):
                continue
    return row


def lookup(path, row):
    if "meter" in row or "price" in row:
        return row.get("meter")
    try:
        stat = path.stat()
        info = trace(path, stat.st_size, stat.st_mtime_ns)
        if row.get("tokens") in (None, info.get("tokens")):
            return info.get("meter")
    except (ValueError, OSError):
        pass
    return None


def one(path, row, seed):
    if row.get("local"):
        return dict(
            tokens=0,
            credits=0,
            usd=0,
            input=0,
            cached=0,
            written=0,
            output=0,
            reasoning=0,
        )
    data = lookup(path, row)
    tokens = data["tokens"] if data else row.get("tokens")
    result = dict(tokens=tokens if number(tokens) else None, credits=None, usd=None)
    if not data:
        return result
    price = row.get("price")
    if price is None:
        price = pricing.rate(row.get("model"), seed)
        result["backfill"] = True
    result.update(data, price=price)
    if "credits" in price:
        cr = price["credits"]
        result["credits"] = round(
            (
                (data["input"] + data["written"]) * cr[0]
                + data["cached"] * cr[1]
                + data["output"] * cr[2]
            )
            / 1e6,
            10,
        )
        if data["split"]:
            usd = sum(
                (data[k] - data["long"][j]) * price["short"][j]
                + data["long"][j] * price["long"][j]
                for j, k in enumerate(COUNTS)
            )
            result["usd"] = round(usd / 1e6, 10)
    return result


def aggregate(items):
    total = dict(
        attempts=len(items),
        missing=sum(x["tokens"] is None for x in items),
        partial=sum(x["usd"] is None or x["credits"] is None for x in items),
        backfill=any(x.get("backfill") for x in items),
    )
    for key in ("tokens", "usd", "credits", *COUNTS, "reasoning"):
        known = [x[key] for x in items if x.get(key) is not None]
        total[key] = round(sum(known), 10) if known else None
    inputs = sum(total.get(k) or 0 for k in ("input", "cached", "written"))
    total["hitRate"] = (
        round((total.get("cached") or 0) / inputs, 6)
        if inputs and not total["partial"]
        else None
    )
    return total


def enrich(state, folder):
    seed = pricing.bundled()
    all_costs = []
    for node, row in state["tasks"].items():
        attempts = []
        for entry in [*state.get("previous", {}).get(node, []), row]:
            if not entry.get("attempt"):
                continue
            entry["cost"] = one(
                folder / node / str(entry["attempt"]) / "trace.jsonl", entry, seed
            )
            attempts.append(entry["cost"])
        row["budget"] = aggregate(attempts)
        all_costs.extend(attempts)
    state["budget"] = aggregate(all_costs)
    if state.get("estimate"):
        import routing

        stages = routing.receipts(folder)
        if stages:
            state["managerStages"] = stages
            state["stageBudget"] = aggregate([v["cost"] for v in stages])
        if state["estimate"].get("dsh"):
            import dsh_native

            state["unified"] = dsh_native.bill(state, folder)

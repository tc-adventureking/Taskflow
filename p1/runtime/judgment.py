"""Explicit PM findings, stored outside disposable branches and candidate files."""

import json
import hashlib


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and 0 < len(value.strip()) and len(value) <= 1200


def validate(items):
    require(
        isinstance(items, list) and 1 <= len(items) <= 16, "每次登记 1 至 16 个重大冲突"
    )
    for item in items:
        require(
            isinstance(item, dict)
            and item.keys() == {"issue", "evidence", "impact"}
            and all(text(v) for v in item.values()),
            "请分别写明契约冲突、复现证据和调用方影响，每项不超过 1200 字",
        )


def findings(root):
    path = root / "concerns.json"
    return json.loads(path.read_bytes()) if path.is_file() else {}


def register(root, items):
    # Called under the scoped writer lock before releasing a submission or recovery.
    from engine import save

    validate(items)
    known = findings(root)
    for row in items:
        normalized = {k: v.strip() for k, v in row.items()}
        key = hashlib.sha256(
            json.dumps(normalized, sort_keys=True).encode()
        ).hexdigest()[:16]
        known[key] = normalized
    save(root / "concerns.json", known)
    return known


def guidance(root):
    # Do not forward diagnostic evidence or private conversation to worker prompts.
    return [
        {"issue": row["issue"], "impact": row["impact"]}
        for row in findings(root).values()
    ]


def attach(root, receipt):
    issues = findings(root)
    if issues:
        receipt["concerns"] = issues
    return receipt


def report(root, state, version, revision, items):
    """Record a finding without consuming, replacing or waiting for a file slot."""
    from contribution import slot

    final = state["final"]
    row = state["tasks"][final]
    node = next(n for n in state["plan"]["nodes"] if n["id"] == final)
    require(
        state.get("applied") == version
        and version
        and node.get("mode") == "pm"
        and state["status"] in ("running", "paused", "held")
        and row["status"] in ("waiting", "running", "ready", "held")
        and not row.get("sealedForDelivery")
        and row.get("needsFix", row.get("processingRevision", 0)) == revision,
        "该候选已封存或版本、修订已变化，请核对当前状态",
    )
    path = slot(root, state, revision)
    if path.is_file():
        require(
            "decision" not in json.loads(path.read_bytes()), "决定已提交，重新核对状态"
        )
    return register(root, items)


async def auto_close(flow, row):
    """Serialize the final findings read and closure with scoped PM writes."""
    import asyncio
    from contextlib import ExitStack
    from gateway import lock

    async with asyncio.timeout(10):
        while True:
            with ExitStack() as stack:
                try:
                    stack.enter_context(lock(flow.dir.parent.parent / "write.lock"))
                except ValueError:
                    await asyncio.sleep(0.025)
                    continue
                if findings(flow.dir):
                    return False
                row["sealedForDelivery"] = True
                flow.snapshot()
                return True


def check(root, decision):
    """Bind each resolution to the exact candidate accepted by contribution.decide."""
    issues = findings(root)
    if decision["action"] != "accept" or not issues:
        require("resolutions" not in decision, "仅验收已登记冲突时填写 resolutions")
        return
    rows = decision.get("resolutions")
    require(
        isinstance(rows, list) and len(rows) == len(issues),
        "重大冲突尚未逐项核验，不能仅凭测试通过交付",
    )
    seen = set()
    for row in rows:
        require(isinstance(row, dict), "冲突处置格式无效")
        key = row.get("id")
        require(
            isinstance(key, str) and key in issues and key not in seen,
            "冲突编号重复或已变化",
        )
        seen.add(key)
        fields = {"id", "outcome", "basis", "boundary", "verification"}
        if row.get("outcome") == "authorized":
            fields.add("authorization")
        else:
            require(
                row.get("outcome") == "compatible",
                "仍未解决的冲突不能交付，请修复或说明取舍并停止",
            )
        require(
            row.keys() == fields and all(text(v) for v in row.values()),
            "请说明契约依据、局部兼容边界、调用方和不变量实测结果。改变原约定须写明用户明确授权",
        )

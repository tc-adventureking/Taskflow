"""Run-scoped public communication. No reasoning items, environment or raw tool payloads."""

import json
import peer_mail
from functools import lru_cache


@lru_cache(maxsize=200)
def legacy(path, mtime, size):
    if size > 16 * 1024 * 1024:
        return ""
    with path.open(encoding="utf8") as file:
        for line in file:
            try:
                entry = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if (
                isinstance(entry, dict)
                and entry.get("event") == "turn_end"
                and isinstance(entry.get("output"), str)
            ):
                return entry["output"]
    return ""


def transcript(s, folder):
    result = []
    attempts = {}
    replied = set()
    by_id = {n["id"]: n for n in s["plan"]["nodes"]}
    records = {
        (k, row["attempt"]): row
        for k, t in s["tasks"].items()
        for row in [*s.get("previous", {}).get(k, []), t]
        if row.get("attempt")
    }
    received = {
        i: e for e in s["events"] if e["kind"] == "inbox" for i in e.get("received", [])
    }

    def add(kind, sender, target, text, **extra):
        if isinstance(text, str) and text.strip():
            result.append(
                dict(
                    seq=len(result) + 1,
                    at=e["at"],
                    kind=kind,
                    sender=sender,
                    target=target,
                    text=text,
                    attempt=attempts.get(k),
                    **extra,
                )
            )

    for e in s["events"]:
        kind = e["kind"]
        k = e.get("node")
        if kind in ("planning", "revised"):
            for msg in e.get("dialogue", []):
                user = msg.get("role") == "user"
                add(
                    "request" if user else "plan",
                    "你" if user else "项目经理",
                    "项目经理" if user else "你",
                    msg.get("text"),
                )
        if k not in by_id:
            continue
        if kind == "launch":
            attempts[k] = e["attempt"]
            add("assignment", "项目经理", k, e.get("assignment") or by_id[k]["task"])
            for src in e.get("inputs", {}):
                add("handoff", src, k, s["tasks"].get(src, {}).get("output"))
        pair = (k, attempts.get(k))
        if kind == "message":
            add(
                "progress" if e.get("phase") == "commentary" else "reply",
                k,
                "项目经理",
                e.get("text"),
            )
            replied.add(pair)
        if kind == "peer":
            ack = received.get(e["seq"])
            add(
                "peer",
                k,
                e["to"],
                e.get("text"),
                received=bool(ack),
                messageId=e["seq"],
                replyTo=e.get("replyTo"),
                recipientAttempt=e.get("recipientAttempt"),
                via=(ack or {}).get("via"),
                receivedAt=(ack or {}).get("at"),
                expired=not ack and not peer_mail.current(s, e),
            )
        if kind == "activity":
            add(
                e.get("category", "tool"),
                k,
                "Codex",
                e.get("text"),
                status=e.get("status"),
                code=e.get("code"),
            )
        if kind == "recovery_needed":
            add("message", k, "项目经理", "隔离复验未通过，等待经理处理")
        if kind == "manager_recovery":
            label = {"upgrade": "切换配置", "takeover": "接管修复", "stop": "终止节点"}[
                e["action"]
            ]
            add(
                "message",
                "项目经理",
                k,
                " ".join([label, e.get("model", ""), e.get("effort", ""), e["reason"]]),
            )
        if kind == "pm_files":
            add("workspace", "项目经理", k, "提交开发文件 " + "、".join(e["files"]))
        if kind == "integration":
            add(
                "command",
                k,
                "项目经理",
                e["summary"],
                status="completed" if e["ok"] else "failed",
                code=e["code"],
            )
        if kind == "workspace":
            add("workspace", k, "项目经理", "\n".join(e["files"]))
        if kind in (
            "exit",
            "accepted",
            "failed",
            "suspended",
            "cancelled",
            "review",
            "rejected",
        ):
            row = records.get(pair, {})
            if pair not in replied and pair in records:
                messages = row.get("messages", [])
                if not messages and not row.get("price"):
                    path = folder / k / str(pair[1]) / "trace.jsonl"
                    try:
                        st = path.stat()
                        messages = [legacy(path, st.st_mtime_ns, st.st_size)]
                    except (OSError, ValueError):
                        pass
                for message in messages:
                    add("reply", k, "项目经理", message)
                replied.add(pair)
            if kind in (
                "accepted",
                "review",
                "failed",
                "suspended",
                "cancelled",
                "rejected",
            ):
                if kind == "review" or (
                    kind == "accepted" and not by_id[k].get("review")
                ):
                    add("artifact", k, "项目经理", row.get("output"))
                if kind in ("failed", "suspended", "cancelled", "rejected"):
                    add(
                        "stopped",
                        k,
                        "项目经理",
                        row.get("error")
                        or {
                            "rejected": "验收未通过",
                            "suspended": "已挂起",
                            "cancelled": "已停止",
                        }.get(kind, "执行失败"),
                    )
    return result


def page(s, folder, node, after):
    if node and node not in s["tasks"]:
        raise ValueError("找不到任务")
    if type(after) is not int or after < 0:
        raise ValueError("游标错误")
    items = []
    for e in transcript(s, folder):
        if node and node not in (e["sender"], e["target"]):
            continue
        chunks = [e["text"][i : i + 4000] for i in range(0, len(e["text"]), 4000)]
        items.extend(
            dict(e, text=t, part=i + 1, parts=len(chunks)) for i, t in enumerate(chunks)
        )
    return dict(
        run=s["id"],
        messages=items[after : after + 6],
        next=after + 6 if len(items) > after + 6 else None,
    )

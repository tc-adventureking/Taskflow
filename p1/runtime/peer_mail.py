"""Only the run owner writes the event stream. No extra thread, store or model turn."""


def capability(node):
    if node.get("mode") in ("merge", "pm"):
        return "none"
    return "startup" if node.get("delivery") == "source" else "tools"


def destination(t):
    return t["attempt"] + int(t["status"] != "running")


def current(state, e):
    tasks = state["tasks"]
    sender = tasks.get(e["node"])
    target = tasks.get(e["to"])
    return bool(
        sender
        and target
        and e.get("generation") == state.get("generation", 0)
        and e.get("version") == state.get("applied")
        and e.get("attempt") == sender["attempt"]
        and sender["status"] in ("running", "done", "review")
        and target["status"] in ("running", "waiting", "ready", "blocked")
        and e.get("recipientAttempt") == destination(target)
    )


def exchange(run, k, op, x):
    from engine import require

    state = run.state
    tasks = run.tasks
    row = tasks[k]
    cap = capability(run.nodes[k])
    require(
        not run.stop and row["status"] == "running" and cap != "none",
        "当前节点不能通信",
    )
    events = state["events"]
    delivered = {
        seq
        for e in events
        if e["kind"] == "inbox"
        and e["node"] == k
        and e.get("attempt") == row["attempt"]
        for seq in e["received"]
    }
    if op in ("agent_send", "agent_reply"):
        require(cap == "tools", "源码节点无通信工具")
        target = x.get("to")
        reply = None
        if op == "agent_reply":
            key = x.get("replyTo")
            require(
                isinstance(key, str)
                and key.isascii()
                and key.isdecimal()
                and len(key) <= 12,
                "请使用收件箱消息编号",
            )
            reply = int(key)
            require(
                reply in delivered and 0 < reply <= len(events),
                "只能回复本次已取件消息",
            )
            parent = events[reply - 1]
            require(
                parent["kind"] == "peer"
                and parent["to"] == k
                and current(state, parent),
                "原消息已失效",
            )
            target = parent["node"]
        require(
            isinstance(target, str) and target in run.nodes and target != k,
            "收件节点无效",
        )
        dest = tasks[target]
        channel = capability(run.nodes[target])
        require(channel != "none", "本地合并和经理主聊天不接收节点信箱")
        require(
            dest["status"] in ("waiting", "ready", "blocked", "running"),
            "收件节点未开放",
        )
        require(
            channel != "startup" or dest["status"] != "running",
            "源码节点仅在启动时读取排队消息",
        )
        text = x.get("text")
        require(
            isinstance(text, str) and 0 < len(text.strip()) <= 1600,
            "消息应为 1 至 1600 字",
        )
        require(
            sum(
                e["kind"] == "peer"
                and e["node"] == k
                and e["attempt"] == row["attempt"]
                for e in events
            )
            < 16,
            "本次尝试的消息已达上限",
        )
        if channel == "startup":
            require(
                sum(
                    e["kind"] == "peer" and e["to"] == target and current(state, e)
                    for e in events
                )
                < 20,
                "启动收件箱已满",
            )
        attempt = destination(dest)
        run.log(
            "peer",
            k,
            to=target,
            text=text.strip(),
            attempt=row["attempt"],
            recipientAttempt=attempt,
            generation=state.get("generation", 0),
            version=state.get("applied"),
            replyTo=reply,
        )
        return dict(
            queued=True,
            to=target,
            seq=len(events),
            recipientAttempt=attempt,
            channel=channel,
        )
    require(op in ("agent_inbox", "mail_peek", "mail_ack"), "未知信箱操作")
    require(op != "agent_inbox" or cap == "tools", "源码节点无通信工具")
    fresh = [
        e
        for e in events
        if e["kind"] == "peer"
        and e["to"] == k
        and e["seq"] not in delivered
        and current(state, e)
    ]
    batch = fresh[:20]
    if op == "mail_ack":
        batch = [e for e in batch if e["seq"] in x["received"]]
    if op != "mail_peek" and batch:
        run.log(
            "inbox",
            k,
            received=[e["seq"] for e in batch],
            attempt=row["attempt"],
            via=x.get("via", "tool"),
        )
    return dict(
        messages=[
            dict(
                sender=e["node"],
                attempt=e["attempt"],
                seq=e["seq"],
                text=e["text"],
                replyTo=e.get("replyTo"),
            )
            for e in batch
        ],
        more=len(fresh) > len(batch),
    )

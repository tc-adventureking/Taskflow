"""Read-only projection of public events from this Codex conversation only.

Loaded lazily for the thread panel. Nothing is copied into workflow history or
sent to a model. A missing local log never falls back to a different session.
"""

import json
import economy
import os
import re
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path


def locate(tid):
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", tid):
        return None
    root = (
        Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")) / "sessions"
    ).resolve()
    # UUIDv7 timestamp. Check adjacent dates to account for timezone changes.
    date = datetime.fromtimestamp(
        int(tid.replace("-", "")[:12], 16) / 1000, timezone.utc
    ).date()
    for delta in (0, -1, 1):
        day = root / (date + timedelta(days=delta)).strftime("%Y/%m/%d")
        if not day.resolve().is_relative_to(root):
            continue
        for path in day.glob(f"rollout-*-{tid}.jsonl"):
            if not path.resolve().is_relative_to(root) or path.is_symlink():
                continue
            with path.open("rb") as stream:
                head = json.loads(stream.readline(2_000_000))
            if (
                head.get("type") == "session_meta"
                and head.get("payload", {}).get("id") == tid
            ):
                return path
    return None


def message(item):
    content = item.get("content", [])
    if not isinstance(content, list):
        return ""
    return "".join(
        c.get("text", "")
        for c in content
        if isinstance(c, dict) and c.get("type") in ("text", "Text")
    ).strip()


class Live:
    def __init__(self, tid):
        self.tid = tid
        self.path = None
        self.inode = None
        self.offset = 0
        self.title = ""
        self.model = ""
        self.turn = ""
        self.state = "waiting"
        self.updated = None
        self.total = None
        self.base = None
        self.events = deque(maxlen=70)
        self.agents = {}
        self.tools = 0
        self.turns = 0
        self.costs = economy.Turns()

    def push(self, kind, body, status=None):
        if not body:
            return
        self.events.append(
            dict(at=self.updated, kind=kind, body=str(body)[:3200], status=status)
        )

    def ingest(self, p, stamp):
        if not isinstance(p, dict) or p.get("thread_id") not in (None, self.tid):
            return
        self.costs.ingest(p)
        typ = p.get("type")
        if typ in ("task_started", "turn_started"):
            self.turn = p.get("turn_id")
            self.turns += 1
            self.tools = 0
            self.agents = {}
            self.base = self.total
            self.title = ""
            self.state = "active"
            self.updated = stamp
            self.push("turn", "第 " + str(self.turns) + " 轮")
        elif typ == "thread_settings_applied":
            self.model = (p.get("thread_settings") or {}).get("model") or self.model
        elif typ == "token_count":
            total = ((p.get("info") or {}).get("total_token_usage") or {}).get(
                "total_tokens"
            )
            if type(total) is int and total >= 0:
                self.total = total
        elif self.turn and p.get("turn_id") and p["turn_id"] != self.turn:
            return
        elif typ in ("task_complete", "turn_complete", "turn_aborted"):
            self.updated = stamp
            self.state = "stopped" if typ == "turn_aborted" else "idle"
        elif typ == "item_completed":
            self.updated = stamp
            self.item(p.get("item") or {})
        elif typ == "agent_message":
            self.updated = stamp
            self.push("reply", p.get("message"))
        elif typ in ("collab_agent_spawn_end", "collab_wait_end"):
            self.updated = stamp
            self.collab(p)

    def item(self, it):
        kind = it.get("type", "")
        if kind in ("UserMessage", "userMessage"):
            text = message(it).split("# My request:")[-1].strip()
            if text and not text.startswith(("<", "# AGENTS.md", "[", "You are ")):
                self.title = " ".join(text.split())[:110]
                self.push("user", self.title)
        elif kind in ("AgentMessage", "agentMessage"):
            if it.get("phase") not in (None, "commentary", "final_answer"):
                return
            self.push(
                "progress" if it.get("phase") == "commentary" else "reply", message(it)
            )
        elif kind in (
            "McpToolCall",
            "mcpToolCall",
            "DynamicToolCall",
            "dynamicToolCall",
        ):
            server = it.get("server") or ""
            tool = it.get("tool") or ""
            if server == "taskflow" and tool == "taskflow_panel":
                return
            self.tools += 1
            self.push(
                "tool",
                " · ".join(x for x in [server, tool] if x) or "工具调用",
                it.get("status"),
            )
        elif kind in ("CommandExecution", "commandExecution"):
            self.tools += 1
            code = it.get("exit_code", it.get("exitCode"))
            self.push(
                "tool",
                "本地命令" + (" · 退出码 " + str(code) if type(code) is int else ""),
                it.get("status"),
            )
        elif kind in ("FileChange", "fileChange"):
            self.tools += 1
            changes = it.get("changes") or {}
            paths = (
                changes.keys()
                if isinstance(changes, dict)
                else [v.get("path", "") for v in changes]
            )
            names = [Path(str(name)).name for name in paths]
            self.push("files", "文件变更 · " + "、".join(names[:8]), it.get("status"))
        elif kind in (
            "CollabAgentToolCall",
            "collabAgentToolCall",
            "SubAgentActivity",
            "subAgentActivity",
            "CollabAgentSpawn",
            "CollabAgentInteraction",
            "CollabAgentWaiting",
        ):
            self.collab(it)
        elif kind in ("Plan", "plan"):
            self.push("plan", it.get("text"))
        elif kind in ("WebSearch", "webSearch") or (
            kind == "Extension" and "search" in str(it.get("kind", "")).lower()
        ):
            self.tools += 1
            self.push("tool", "搜索")

    def collab(self, it):
        states = (
            it.get("agents_states")
            or it.get("agentsStates")
            or it.get("statuses")
            or {}
        )
        if not isinstance(states, dict):
            states = {}
        targets = it.get("receiver_thread_ids") or it.get("receiverThreadIds") or []
        single = (
            it.get("new_agent_id")
            or it.get("agentThreadId")
            or it.get("agent_thread_id")
        )
        ids = [*targets, *states.keys()] + ([single] if single else [])
        for ident in dict.fromkeys(ids):
            if not isinstance(ident, str) or ident == self.tid:
                continue
            value = states.get(ident) or {}
            state = value.get("status") if isinstance(value, dict) else value
            if not isinstance(state, str):
                state = "running"
            entry = dict(
                label=str(
                    it.get("agentPath")
                    or it.get("agent_path")
                    or it.get("agent_nickname")
                    or "Agent " + ident[-6:]
                )[:56],
                status=state[:40],
            )
            self.agents[ident] = entry
            self.push("agent", entry["label"] + " · " + entry["status"])

    def read(self):
        if not self.path:
            self.path = locate(self.tid)
        if not self.path:
            return dict(state="unavailable")
        path = self.path
        if path.is_symlink():
            return dict(state="unavailable")
        stat = path.stat()
        if stat.st_size < self.offset or (
            self.inode is not None and self.inode != stat.st_ino
        ):
            self.__init__(self.tid)
            return dict(state="waiting")
        self.inode = stat.st_ino
        if stat.st_size > self.offset:
            with path.open("rb") as f:
                f.seek(self.offset)
                while f.tell() < stat.st_size:
                    line = f.readline()
                    if not line.endswith(b"\n"):
                        break
                    self.offset = f.tell()
                    if (
                        b'"event_msg"' not in line[:128]
                        and b'"turn_context"' not in line[:128]
                    ):
                        continue
                    try:
                        rec = json.loads(line)
                        if rec.get("type") == "turn_context":
                            payload = rec.get("payload", {})
                            self.costs.ingest(
                                dict(
                                    type="turn_context",
                                    model=payload.get("model"),
                                    turn_id=payload.get("turn_id"),
                                )
                            )
                        if rec.get("type") == "event_msg":
                            self.ingest(rec.get("payload"), rec.get("timestamp"))
                    except (ValueError, TypeError, AttributeError, RecursionError):
                        continue
        delta = (
            self.total - self.base
            if self.base is not None
            and self.total is not None
            and self.total >= self.base
            else None
        )
        return dict(
            state=self.state,
            question=self.title,
            model=self.model,
            updated=self.updated,
            turns=self.turns,
            tools=self.tools,
            tokens=self.total,
            turnTokens=delta,
            agents=list(self.agents.values())[:32],
            events=list(self.events),
        )


@lru_cache(maxsize=4)
def reader(tid):
    return Live(tid)


def snapshot(tid):
    try:
        return reader(tid.lower()).read()
    except (OSError, ValueError, AttributeError, OverflowError, TypeError):
        return dict(state="unavailable")

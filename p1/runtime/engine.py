"""Single-writer DAG scheduler. One isolated process per attempt, immutable after acceptance."""

from __future__ import annotations
import asyncio
import graphlib
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from worker import execute
import handoff
import contribution
import judgment
import experience
import planning
import survey
import economy
import workload
import metering
import peer_mail
import recovery
import acceptance
import pricing


def require(ok, text):
    if not ok:
        raise ValueError(text)


def now():
    return round(time.time() * 1000)


def digest(s):
    return hashlib.sha256(s.encode("utf8")).hexdigest()


def write(path, text):
    temp = path.with_suffix(".part")
    temp.write_bytes(text.encode("utf8"))
    # A Windows reader can briefly hold the previous snapshot open.
    for attempt in range(7):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 6:
                raise
            time.sleep(0.005 * (2**attempt))


def save(path, obj):
    if path.name == "state.json":
        # Keep every event durable while avoiding indentation on the hot path.
        write(path, json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
        return
    write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def read(path):
    # Brief sharing violations during Windows snapshot replacement must not replay a PM submission.
    for attempt in range(7):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except PermissionError:
            if path.name != "state.json" or attempt == 6:
                raise
            time.sleep(0.005 * (2**attempt))


def validate(plan):
    require(isinstance(plan, dict), "计划格式不正确")
    require(type(plan.get("reuse", False)) is bool, "增量复用参数无效")
    if "pageTitle" in plan:
        title = plan["pageTitle"]
        require(
            isinstance(title, str)
            and 0 < len(title) <= 100
            and title == title.strip()
            and title.isprintable(),
            "首页标题格式无效",
        )
        require(
            isinstance(plan.get("nodes"), list)
            and any(
                isinstance(n, dict) and n.get("mode") == "pm" for n in plan["nodes"]
            ),
            "首页核验需要项目经理集成节点",
        )
    if "contract" in plan:
        require(
            isinstance(plan["contract"], str) and len(plan["contract"]) <= 6000,
            "公共约定限 6000 字",
        )
    ns = plan.get("nodes")
    require(isinstance(ns, list) and 1 <= len(ns) <= 24, "请设置 1 至 24 个任务")
    require(
        type(plan.get("limit")) is int and 1 <= plan["limit"] <= 4, "并发数为 1 至 4"
    )

    def text(v, n):
        return isinstance(v, str) and 0 < len(v.strip()) and len(v) <= n

    require(text(plan.get("name"), 80), "请填写流程名称")
    ids = set()
    for n in ns:
        require(
            isinstance(n, dict) and re.fullmatch("T[1-9][0-9]{0,4}", str(n.get("id"))),
            "任务编号无效",
        )
        k = n["id"]
        require(k not in ids, "任务编号重复")
        ids.add(k)
        require(
            text(n.get("title"), 48) and text(n.get("task"), 5000),
            k + " 需要标题和任务说明",
        )
        require(
            n.get("mode", "text") in ("text", "codex", "merge", "pm"), "未知执行模式"
        )
        req = n.get("required")
        require(
            isinstance(req, list) and len(req) <= 25 and all(text(s, 150) for s in req),
            k + " 验收词不能为空或过长",
        )
        require(type(n.get("review", False)) is bool, "人工验收开关错误")
    used = set()
    for n in ns:
        k = n["id"]
        deps = n.get("needs")
        require(
            isinstance(deps, list)
            and all(isinstance(x, str) and x in ids for x in deps),
            k + " 引用了不存在的任务",
        )
        require(
            k not in deps and len(set(deps)) == len(deps), k + " 有自依赖或重复依赖"
        )
        if n.get("mode") == "merge":
            require(bool(deps), "合并节点必须有前置任务")
        used.update(deps)
    try:
        list(
            graphlib.TopologicalSorter({n["id"]: n["needs"] for n in ns}).static_order()
        )
    except graphlib.CycleError as e:
        raise ValueError("依赖成环：" + " → ".join(e.args[1])) from e
    require(len(ids - used) == 1, "需要唯一的交付节点，请将多个末端任务汇合到同一任务")
    final = next(iter(ids - used))
    for n in ns:
        if n.get("mode") == "pm":
            require(
                n["id"] == final and (bool(n["needs"]) or len(ns) == 1),
                "项目经理必须为末端",
            )
            require(n.get("check", "files") in ("files", "unittest"), "未知集成校验")
        else:
            require(n.get("check") in (None, "files"), "仅项目经理节点可运行集成测试")
    workload.validate(plan)
    return final


class Run:
    def __init__(self, root, plan, worker=execute):
        end = validate(plan)
        key = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
        self.dir = root / key
        self.dir.mkdir(parents=True)
        self.state = dict(
            id=key,
            plan=plan,
            final=end,
            status="running",
            started=now(),
            events=[],
            tasks={n["id"]: dict(status="waiting", attempt=0) for n in plan["nodes"]},
        )
        if "concerns" in plan:
            judgment.register(self.dir, plan["concerns"])
        self.setup(worker)
        self.log("start")

    def setup(self, worker):
        self.worker = worker
        self.nodes = {n["id"]: n for n in self.state["plan"]["nodes"]}
        self.tasks = self.state["tasks"]
        self.active = {}
        self.signal = asyncio.Event()
        self.paused = False
        self.stop = False

    @classmethod
    def restore(cls, folder, worker=execute):
        x = cls.__new__(cls)
        x.dir = folder
        x.state = read(folder / "state.json")
        require(validate(x.state["plan"]) == x.state["final"], "计划记录不匹配")
        x.setup(worker)
        if x.state["status"] in {"running", "paused", "review", "held", "stopping"}:
            for t in x.tasks.values():
                if t["status"] == "running":
                    t.pop("pendingRecovery", None)
                    t.update(status="failed", error="上次执行中断，请手动重试")
            x.state["status"] = "interrupted"
            x.log("interrupted")
        return x

    def snapshot(self):
        save(self.dir / "state.json", self.state)

    def log(self, kind, node=None, **data):
        events = self.state["events"]
        events.append(dict(seq=len(events) + 1, at=now(), kind=kind, node=node, **data))
        self.snapshot()

    def emit(self, k, kind, **data):
        record = self.tasks[k]
        if kind == "roster":
            return {
                node: dict(
                    title=n["title"],
                    mail=peer_mail.capability(n),
                    needs=n["needs"],
                    status=self.tasks[node]["status"],
                )
                for node, n in self.nodes.items()
            }
        if kind in (
            "agent_send",
            "agent_reply",
            "agent_inbox",
            "mail_ack",
            "mail_peek",
        ):
            return peer_mail.exchange(self, k, kind, data)
        if kind == "node_check":
            record.setdefault("validation", []).append(data)
        if kind == "workspace":
            record["files"] = data["files"]
        if kind == "agent":
            tid = data["thread"]
            require(
                tid and not any(e.get("thread") == tid for e in self.state["events"]),
                "复用了已有会话",
            )
            record.update(
                thread=tid,
                model=data["model"],
                effort=data.get("effort"),
                tier=data.get("tier"),
                ephemeral=data.get("ephemeral", False),
            )
            record["price"] = pricing.rate(
                data["model"],
                pricing.load(
                    pricing.DEFAULT
                    if self.dir.parent.parent.parent == pricing.DEFAULT / "sessions"
                    else self.dir.parent.parent
                ),
            )
        if kind == "native":
            requests = record.setdefault("requests", {})
            receipt = data["receipt"]
            requests[receipt["id"]] = receipt
            record["tokens"] = (
                sum(x.get("tokens") or 0 for x in requests.values()) or None
            )
        if kind == "history":
            record["listed"] = data["listed"]
        if kind == "message":
            record.setdefault("messages", []).append(data["text"])
        if kind == "process":
            record.update(pid=data["pid"])
        if kind == "repair_budget":
            quote = self.state.get("estimate")
            if not quote:
                return True
            live = economy.refresh_budget(self.state, self.dir)
            self.snapshot()
            return not live.get("exhausted")
        if kind == "usage":
            if "usage" in data:
                before = record.get("tokens") or 0
                metering.update(record, data["usage"])
                if (record.get("tokens") or 0) > before:
                    record["requestCount"] = record.get("requestCount", 0) + 1
            elif metering.number(data.get("tokens")):
                record["tokens"] = data["tokens"]
            self.snapshot()
            return
        self.log(kind, k, **data)

    def workspace(self, k):
        return self.dir / k / str(self.tasks[k]["attempt"]) / "workspace"

    def reuse(self, prior):
        """Opt-in, same project and session, only when all dependencies are reusable."""
        if (
            not self.state["plan"].get("reuse")
            or prior.resolve().parent != self.dir.resolve().parent
            or prior == self.dir
        ):
            return
        state = read(prior / "state.json")
        if (
            state["status"] != "delivered"
            or state["plan"]["name"] != self.state["plan"]["name"]
            or "economy" in state["plan"]
            or state["plan"].get("browser") != self.state["plan"].get("browser")
            or state["plan"].get("pageTitle") != self.state["plan"].get("pageTitle")
            or state["plan"].get("contract") != self.state["plan"].get("contract")
            or state["plan"].get("requirements")
            != self.state["plan"].get("requirements")
        ):
            return
        old = Run.restore(prior)
        touched = {
            i
            for e in state["events"]
            if e["kind"] == "peer"
            for i in (e["node"], e["to"])
        }
        for k in graphlib.TopologicalSorter(
            {k: n["needs"] for k, n in self.nodes.items()}
        ).static_order():
            n = self.nodes[k]
            if (
                k in touched
                or n.get("mode") == "pm"
                or n != old.nodes.get(k)
                or n.get("review")
                or any(self.tasks[d]["status"] != "done" for d in n["needs"])
            ):
                continue
            row = old.tasks[k]
            if n.get("mode") == "codex" and "manifest" not in row:
                continue
            body = old.checked(k)
            if not all(v in body for v in n["required"]):
                continue
            target = self.dir / k / "1"
            target.mkdir(parents=True)
            t = self.tasks[k]
            if "manifest" in row:
                handoff.stage(
                    [(old.workspace(k), row["manifest"])], target / "workspace"
                )
                t.update(manifest=row["manifest"], files=list(row["manifest"]))
            write(target / "output.md", body)
            t.update(
                attempt=1,
                output=body,
                reused=state["id"],
                local=True,
                tokens=0,
                started=now(),
            )
            self.accept(k)
            self.log("reused", k, source=state["id"])

    def checked(self, k):
        t = self.tasks[k]
        require(t["status"] == "done", k + " 未完成")
        content = (self.dir / k / str(t["attempt"]) / "output.md").read_bytes().decode()
        require(
            digest(content) == t["sha"] == digest(t["output"]), k + " 上游文件校验失败"
        )
        if "manifest" in t:
            handoff.verify(self.workspace(k), t["manifest"])
        return content

    def accept(self, k):
        t = self.tasks[k]
        body = t["output"]
        require(
            (self.dir / k / str(t["attempt"]) / "output.md").read_bytes()
            == body.encode(),
            "候选文件已变更",
        )
        if "manifest" in t:
            handoff.verify(self.workspace(k), t["manifest"])
        t.update(status="done", sha=digest(body), finished=now())
        self.log("accepted", k, sha=t["sha"])

    def emitter(self, k):
        attempt = self.tasks[k]["attempt"]
        generation = self.state.get("generation", 0)

        def emit(kind, **data):
            require(
                self.tasks[k]["attempt"] == attempt
                and self.state.get("generation", 0) == generation,
                "执行请求已过期",
            )
            return self.emit(k, kind, **data)

        emit.can_repair = lambda: emit("repair_budget")
        return emit

    async def perform(self, k):
        t = self.tasks[k]
        node = self.nodes[k]
        try:
            sources = [
                {"id": d, "title": self.nodes[d]["title"], "content": self.checked(d)}
                for d in node["needs"]
            ]
            refs = {x["id"]: digest(x["content"]) for x in sources}
            folder = self.dir / k / str(t["attempt"])
            folder.mkdir(parents=True)
            save(folder / "inputs.json", sources)
            choice = t.get("escalation") or (
                node["fallback"] if t.get("escalated") else node
            )
            self.log(
                "launch",
                k,
                agentRole=node.get("role"),
                delivery=node.get("delivery"),
                reason=node.get("reason"),
                model=choice.get("model"),
                effort=choice.get("effort"),
                attempt=t["attempt"],
                inputs=refs,
                assignment=node["task"],
                title=node["title"],
                mode=node.get("mode", "text"),
            )
            mode = node.get("mode", "text")
            assets = [
                (self.workspace(d), self.tasks[d]["manifest"])
                for d in node["needs"]
                if "manifest" in self.tasks[d]
            ]
            wd = folder / "workspace"
            if mode in ("codex", "merge", "pm") and assets:
                handoff.stage(assets, wd)
            if mode == "pm":
                result = await contribution.integrate(self, k, wd, node)
            elif mode == "merge":
                t.update(local=True, tokens=0)
                result = "\n\n".join(x["content"] for x in sources)
                self.log("merged", k, inputs=refs)
            else:
                async with asyncio.timeout(1200):
                    spec = dict(
                        node,
                        _concerns=judgment.guidance(self.dir),
                        _contract=self.state["plan"].get("contract", ""),
                        _requirements=self.state["plan"].get("requirements", ""),
                        _external=[
                            f
                            for other in self.state["plan"]["nodes"]
                            if other["id"] != k
                            for f in other.get("files", [])
                        ],
                        _project=self.state["plan"]["name"],
                        _reference=survey.reference(
                            self.dir, self.state["plan"], node.get("references")
                        ),
                        _change=self.state["plan"].get("change"),
                        _assigned=node.get("files"),
                        _pageTitle=self.state["plan"].get("pageTitle"),
                        _worker=choice.get("model"),
                        _effort=choice.get("effort"),
                    )
                    if t.get("revisedFromAttempt") and mode == "codex":
                        prior = self.state["previous"][k][-1]
                        wd0 = self.dir / k / str(prior["attempt"]) / "workspace"
                        manifest = prior["manifest"]
                        names = [p for p in node["files"] if p in manifest]
                        spec["_reference"] = {
                            **spec["_reference"],
                            **recovery.read_files(wd0, names, manifest),
                        }
                    t["contextBytes"] = sum(
                        len(v.encode("utf8")) for v in spec["_reference"].values()
                    )
                    if t.get("escalated"):
                        prev = self.state["previous"][k][-1]
                        spec["_rescue"] = recovery.retry_context(
                            folder.parent, prev, spec
                        )
                    try:
                        result = await self.worker(
                            spec,
                            sources,
                            folder,
                            self.emitter(k),
                        )
                    except acceptance.Rejected as err:
                        if (
                            not self.state.get("applied")
                            or not self.state.get("estimate")
                            or node.get("review")
                            or mode != "codex"
                            or self.stop
                        ):
                            raise
                        if (
                            node.get("fallback")
                            and not t.get("escalated")
                            and economy.allow_fallback(self.state, k)
                        ):
                            t["rescueNote"] = dict(
                                reason="预设候补",
                                diagnostic=str(err),
                                minimum=max(v["tests"] for v in t["validation"]),
                                manifest=handoff.collect(wd),
                            )
                            manifest = t["rescueNote"]["manifest"]
                            inherited = {
                                name: h for _, m in assets for name, h in m.items()
                            }
                            require(
                                all(
                                    manifest.get(path) == h
                                    for path, h in inherited.items()
                                )
                                and set(manifest) - inherited.keys()
                                <= set(node["files"]),
                                "交付文件越界",
                            )
                            raise
                        result = await recovery.assist(self, k, spec, wd, assets)
                        if result is None:
                            t.update(
                                status="waiting",
                                error=str(err)[:300],
                                escalate=True,
                                finished=now(),
                            )
                            self.log(
                                "reassign",
                                k,
                                model=t["nextConfig"]["model"],
                                effort=t["nextConfig"]["effort"],
                            )
                            return
            if mode in ("codex", "pm") or (mode == "merge" and assets):
                files = handoff.collect(wd)
                if mode == "codex" and node.get("files"):
                    workload.verify_output(node, wd, files, assets)
                require(len(files) > 0, "代码节点没有可交付文件")
                t.update(manifest=files, files=list(files))
            if self.stop:
                raise asyncio.CancelledError
            require(
                isinstance(result, str) and 0 < len(result.strip()) <= 20000,
                "产物为空或超过 20000 字",
            )
            write(folder / "output.md", result)
            t.update(output=result)
            missing = [v for v in node["required"] if v not in result]
            if missing:
                raise workload.OutputError("缺少指定内容：" + "、".join(missing))
            if node.get("review"):
                t.update(status="review")
                self.log("review", k)
            else:
                self.accept(k)
        except asyncio.CancelledError:
            if t is not self.tasks[k]:
                return  # a superseded integration must not touch the new attempt
            if t["status"] == "held":
                self.log("suspended", k)
                return
            t.update(status="cancelled", error="本次尝试已停止")
            self.log("cancelled", k)
        except Exception as e:
            err = "超过 1200 秒时限" if isinstance(e, TimeoutError) else str(e)[:420]
            if t["status"] == "held":
                return
            if (
                isinstance(e, workload.OutputError)
                and node.get("fallback")
                and not t.get("escalated")
                and not self.stop
                and economy.allow_fallback(self.state, k)
            ):
                t.update(status="waiting", error=err, escalate=True, finished=now())
                self.log(
                    "reassign",
                    k,
                    error=err,
                    model=node["fallback"]["model"],
                    effort=node["fallback"]["effort"],
                )
                return
            t.update(status="failed", error=err, finished=now())
            self.log("failed", k, error=err)
        finally:
            self.signal.set()

    def revise(self, proposal):
        from manager import can_revise, board_id

        require(
            not self.stop
            and proposal["run"] == self.state["id"]
            and proposal["base"] == board_id(self.state)
            and self.state.get("applied") != proposal["id"],
            "提案已过期",
        )
        plan = proposal["plan"]
        can_revise(self.state, plan)
        if workload.coordinated(plan):
            late = contribution.revision_guard(self.dir, self.state)
            projection = economy.preflight(
                plan,
                pricing.load(pricing.DEFAULT),
                self.dir.parent,
                self.state["estimate"]["primary"],
                facts=self.state.get("projectFacts"),
                native=self.state["estimate"].get("dsh"),
            )
            if late:
                self.reintegrate(proposal, projection)
                return
            self.state["estimate"] = projection
        self.state.setdefault("versions", []).append(self.state["plan"])
        self.state.update(applied=proposal["id"], plan=plan, final=validate(plan))
        self.nodes = {n["id"]: n for n in plan["nodes"]}
        self.state.pop("warning", None)
        for k, node in self.nodes.items():
            self.tasks.setdefault(k, dict(status="waiting", attempt=0))
            if self.tasks[k]["status"] == "failed":
                self.tasks[k].update(status="held")
        self.log(
            "revised", proposal=proposal["id"], dialogue=proposal.get("dialogue", [])
        )
        self.signal.set()

    def reintegrate(self, proposal, projection):
        """Publish a fully checked replacement before cancelling the old PM attempt."""
        import copy
        from revision import affected

        old = self.state
        plan = proposal["plan"]
        final = old["final"]
        changed = affected(old, plan)
        require(
            final in changed and re.fullmatch(r"[a-f0-9]{16}", proposal["id"]),
            "变更必须重新验收且使用有效版本",
        )
        for k in self.nodes:
            if k != final:
                self.checked(k)
        pm = self.tasks[final]
        if pm.get("repairManifest") is not None:
            handoff.verify(self.workspace(final), pm["repairManifest"])
        staged = copy.deepcopy(old)
        staged.setdefault("versions", []).append(old["plan"])
        staged.setdefault("priorVersions", []).append(old["applied"])
        require(proposal["id"] not in staged["priorVersions"], "不能复用旧版本")
        staged.update(
            plan=plan,
            applied=proposal["id"],
            estimate=projection,
            generation=old.get("generation", 0) + 1,
        )
        staged.pop("warning", None)
        rows = staged["tasks"]
        for node in plan["nodes"]:
            key = node["id"]
            if key not in changed:
                continue
            prior = rows.get(key, {})
            if prior.get("attempt"):
                staged.setdefault("previous", {}).setdefault(key, []).append(prior)
            rows[key] = dict(
                status="waiting",
                attempt=prior.get("attempt", 0),
                revisedFrom=prior.get("attempt", 0),
            )
        live = economy.refresh_budget(staged, self.dir)
        require(not (live.get("exhausted") and changed - {final}), "已达到指定预算")
        events = staged["events"]
        events.append(
            dict(
                seq=len(events) + 1,
                at=now(),
                kind="revised",
                node=None,
                proposal=proposal["id"],
                affected=sorted(changed),
                dialogue=proposal.get("dialogue", []),
            )
        )
        # One writer, no await: a failed atomic replace leaves the old job intact.
        save(self.dir / "state.json", staged)
        job = self.active.pop(final, None)
        self.state, self.tasks = staged, rows
        self.nodes = {n["id"]: n for n in plan["nodes"]}
        if job is not None:
            job.cancel()
        self.signal.set()

    def control(self, action, k=None):
        self.state.pop("warning", None)
        if action == "stop":
            self.stop = True
            self.state["status"] = "stopping"
            self.log("stopping")
            for job in self.active.values():
                job.cancel()
        elif action in ("hold", "release"):
            require(k in self.tasks, "未知节点")
            t = self.tasks[k]
            if action == "hold":
                require(
                    t["status"] in ("running", "ready", "waiting", "blocked"),
                    "任务已完成或已挂起",
                )
                if k in self.active and not self.active[k].done():
                    self.active[k].cancel()
                t.update(status="held")
            else:
                require(
                    t["status"] == "held"
                    and (k not in self.active or self.active[k].done()),
                    "正在释放进程，请稍后继续",
                )
                t.update(status="waiting")
            self.log(action, k)
        elif action in ("pause", "resume"):
            self.paused = action == "pause"
            self.log(action)
        elif action in ("accept", "reject"):
            require(
                k in self.tasks and self.tasks[k]["status"] == "review",
                "任务未等待验收",
            )
            if action == "accept":
                self.accept(k)
            else:
                self.tasks[k].update(status="failed", error="人工验收未通过")
                self.log("rejected", k)
        else:
            raise ValueError("未知控制指令")
        self.signal.set()

    def retry(self):
        require(
            self.state["status"] in ("failed", "cancelled", "interrupted"),
            "当前运行无法重试",
        )
        for k, t in self.tasks.items():
            if t["status"] == "done":
                self.checked(k)
        for t in self.tasks.values():
            if t["status"] not in ("done", "review"):
                t.update(status="waiting")
        self.stop = self.paused = False
        self.state["generation"] = self.state.get("generation", 0) + 1
        if self.state.get("applied") and workload.coordinated(self.state["plan"]):
            self.state["applied"] = secrets.token_hex(8)
            row = self.tasks[self.state["final"]]
            for key in (
                "needsFix",
                "processingRevision",
                "sealedForDelivery",
                "awaitingValidation",
                "repairManifest",
            ):
                row.pop(key, None)
        self.state.pop("error", None)
        self.state.update(status="running")
        self.log("retry")

    def refresh(self):
        changed = True
        while changed:
            changed = False
            for k, n in self.nodes.items():
                t = self.tasks[k]
                if t["status"] not in ("waiting", "ready", "blocked"):
                    continue
                deps = [self.tasks[d]["status"] for d in n["needs"]]
                status = (
                    "blocked"
                    if any(s in ("failed", "blocked", "cancelled") for s in deps)
                    else "ready"
                    if all(s == "done" for s in deps)
                    else "waiting"
                )
                if status != t["status"]:
                    t["status"] = status
                    changed = True
                    if status in ("blocked", "ready"):
                        self.log(status, k)

    async def run(self):
        try:
            while True:
                self.signal.clear()
                for k, job in list(self.active.items()):
                    if job.done():
                        if not job.cancelled():
                            job.result()
                        self.active.pop(k)
                if self.stop:
                    await asyncio.gather(*self.active.values(), return_exceptions=True)
                    self.active.clear()
                    for t in self.tasks.values():
                        if t["status"] not in ("done", "review", "failed"):
                            t.update(status="cancelled")
                    self.state["status"] = "cancelled"
                    self.log("stopped")
                    return
                self.refresh()
                if all(t["status"] == "done" for t in self.tasks.values()):
                    for k in self.tasks:
                        self.checked(k)
                    body = self.checked(self.state["final"])
                    final = self.tasks[self.state["final"]]
                    if final.get("manager") and judgment.findings(self.dir):
                        decision = final["checkResult"].get("host", {})
                        require(
                            decision.get("action") == "accept"
                            and decision.get("digest")
                            == contribution.manifest_id(final["manifest"]),
                            "当前合并产物的重大冲突尚未核验",
                        )
                        judgment.check(self.dir, decision)
                    write(self.dir / "delivery.md", body)
                    self.state.update(
                        status="delivered", finished=now(), sha=digest(body)
                    )
                    self.log("delivered", self.state["final"])
                    return
                if not self.paused:
                    clock = now()
                    ready = planning.dispatch(self.state, clock)
                    for key, t in self.tasks.items():
                        if t.get("slowAt") == clock and not t.get("slowReported"):
                            t["slowReported"] = True
                            self.log(
                                "slow",
                                key,
                                seconds=round((clock - t["started"]) / 1000, 1),
                            )
                    for k in ready:
                        t = self.tasks[k]
                        if len(self.active) >= self.state["plan"]["limit"]:
                            break
                        if t["status"] != "ready":
                            continue
                        if (
                            self.state.get("estimate")
                            and self.nodes[k]["mode"] == "codex"
                        ):
                            live = economy.refresh_budget(self.state, self.dir)
                            if live.get("exhausted"):
                                t.update(
                                    status="failed",
                                    error="已达到指定预算，未启动本节点",
                                )
                                self.log("failed", k, error=t["error"])
                                self.signal.set()
                                continue
                        attempt = t["attempt"] + 1
                        revised_from = t.get("revisedFrom")
                        if t.get("attempt") and revised_from is None:
                            self.state.setdefault("previous", {}).setdefault(
                                k, []
                            ).append(dict(t))
                        config = t.get("nextConfig")
                        escalate = t.get("escalate", False)
                        t.clear()
                        t.update(status="running", attempt=attempt, started=now())
                        if revised_from:
                            t["revisedFromAttempt"] = revised_from
                        if escalate:
                            t["escalated"] = True
                            if config:
                                t["escalation"] = config
                        self.active[k] = asyncio.create_task(self.perform(k))
                pending = any(
                    t["status"] in ("review", "held") for t in self.tasks.values()
                )
                if not self.active and not self.paused and not pending:
                    self.state.update(status="failed")
                    self.log("halt")
                    return
                self.state.update(
                    status="paused"
                    if self.paused
                    else "running"
                    if self.active
                    else "review"
                    if any(t["status"] == "review" for t in self.tasks.values())
                    else "held"
                )
                self.snapshot()
                if self.state.get("estimate") and self.active and not self.paused:
                    try:
                        await asyncio.wait_for(self.signal.wait(), 5)
                    except TimeoutError:
                        pass
                else:
                    await self.signal.wait()
        except Exception as e:
            self.state.update(status="failed", error=str(e)[:360])
            self.log("halt", error=str(e)[:360])
        finally:
            for job in self.active.values():
                job.cancel()
            await asyncio.gather(*self.active.values(), return_exceptions=True)
            self.active.clear()
            experience.persist(self.dir, self.state)


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 4 or sys.argv[1] != "--run":
        raise SystemExit("Use --run <plan.json> <output directory>")
    flow = Run(Path(sys.argv[3]).resolve(), read(Path(sys.argv[2])))
    print("Run", flow.dir, flush=True)
    asyncio.run(flow.run())
    print(
        flow.state["status"],
        {k: (v["status"], v.get("error", "")) for k, v in flow.tasks.items()},
    )
    if flow.state["status"] != "delivered":
        sys.exit(1)

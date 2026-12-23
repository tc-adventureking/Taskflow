"""Conversation-scoped workspaces. IPC is local files plus a Windows lock, no network listener."""

import asyncio
import contextlib
import os
from contextvars import ContextVar
import json
import sys
import time
import re
import subprocess
import secrets
import msvcrt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manager as pm
import pricing
import metering
import contribution
import judgment
import recovery
import routing
import economy
import workload
import survey
import journal
from engine import Run, validate, read, save, now, require, digest

ROOT = Path(__file__).resolve().parents[2]
STORE = pricing.DEFAULT
_SCOPE = ContextVar("taskflow_scope", default="")


_TURN = ContextVar("host_turn", default=None)


@contextlib.contextmanager
def host_turn(turn):
    token = _TURN.set(turn)
    try:
        yield
    finally:
        _TURN.reset(token)


def storage():
    key = _SCOPE.get()
    return STORE / "sessions" / key if key else STORE


@contextlib.contextmanager
def scoped(key):
    require(
        isinstance(key, str) and (not key or re.fullmatch("[0-9a-f]{32}", key)),
        "会话标识无效",
    )
    token = _SCOPE.set(key)
    try:
        yield
    finally:
        _SCOPE.reset(token)


def available():
    base = STORE / "sessions"
    if not base.is_dir():
        return []
    return [
        p.name
        for p in base.iterdir()
        if re.fullmatch("[0-9a-f]{32}", p.name)
        and p.is_dir()
        and not p.is_symlink()
        and any(
            (p / v).is_file() for v in ("manager.json", "current.json", "draft.json")
        )
    ]


BUSY = {"running", "paused", "review", "held", "stopping"}
ACTIONS = {"pause", "resume", "stop", "accept", "reject", "hold", "release", "revise"}


@contextlib.contextmanager
def lock(path):
    with path.open("a+b") as stream:
        if not stream.tell():
            stream.write(b"1")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as e:
            raise ValueError("另一入口正在处理请求，请刷新。") from e
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def current():
    p = storage() / "current.json"
    return read(p)["id"] if p.is_file() else None


def folder(rid):
    require(
        isinstance(rid, str) and re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{6}", rid),
        "运行编号无效",
    )
    return storage() / "runs" / rid


def get(rid):
    path = folder(rid)
    s = read(path / "state.json")
    if s["status"] in BUSY and now() - s.get("dispatched", s["started"]) > 12000:
        try:
            with lock(path / "owner.lock"):
                s = Run.restore(path).state
        except ValueError:
            pass
    return s


def snapshot(request):
    latest = current()
    key = request.get("id") or latest
    draft = storage() / "draft.json"
    runs = storage() / "runs"
    history = sorted([p.parent.name for p in runs.glob("*/state.json")], reverse=True)[
        :40
    ]
    state = get(key) if key else None
    if state:
        metering.enrich(state, folder(key))
        economy.ledger(state)
        judgment.attach(folder(key), state)
        state["workTiming"] = workload.timing(state)
        state["dialogue"] = journal.transcript(state, folder(key))
        for k, row in state["tasks"].items():
            row["needsRecovery"] = (
                bool(row.pop("pendingRecovery", None)) and row["status"] == "running"
            )
            row.pop("rescueNote", None)
            if row.get("files"):
                row["workspace"] = str(
                    folder(key) / k / str(row["attempt"]) / "workspace"
                )
        # Keep past attempts local. Do not expose their full identifiers or duplicate payloads.
        for k, attempts in state.pop("previous", {}).items():
            if k in state["tasks"]:
                state["tasks"][k]["previous"] = [
                    {
                        **{
                            f: t[f]
                            for f in (
                                "attempt",
                                "pid",
                                "tokens",
                                "error",
                                "model",
                                "effort",
                                "cost",
                                "recoveries",
                            )
                            if f in t
                        },
                        "excerpt": t.get("output", "")[:600],
                    }
                    for t in attempts[-8:]
                    if t.get("attempt")
                ]

        state.pop("versions", None)
        # Keep full session IDs in the local evidence and never in host UIs.
        for row in [*state["tasks"].values(), *state["events"]]:
            if row.get("thread"):
                row["thread"] = row["thread"][:13]
        if state["status"] == "delivered":
            state["file"] = str(folder(key) / "delivery.md")
    manager = pm.public(storage())
    manager["proposal"] = pm.visible_proposal(manager, state) if key == latest else None
    return dict(
        manager=manager,
        scope=_SCOPE.get(),
        pricing=pricing.status(STORE, request.get("prices"), lock),
        latest=latest,
        history=history,
        draft=read(draft) if draft.exists() else None,
        run=state,
    )


def spawn(flow):
    flow.state["dispatched"] = now()
    flow.snapshot()
    with (flow.dir / "supervisor.log").open("ab") as log:
        try:
            subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    "--drive",
                    flow.state["id"],
                    _SCOPE.get(),
                ],
                cwd=flow.dir,
                env={**os.environ, "TASKFLOW_METER_THREAD": survey.THREAD.get() or ""},
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
                close_fds=True,
            )
        except OSError:
            flow.state["status"] = "interrupted"
            flow.log("interrupted")
            raise


def ask_pm(data, state, manager):
    job = pm.enqueue(storage(), manager, data, state)
    directory = storage() / "manager" / job
    try:
        with (directory / "service.log").open("ab") as log:
            subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    "--pm",
                    job,
                    _SCOPE.get(),
                ],
                cwd=directory,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
                close_fds=True,
            )
    except OSError:
        manager["pending"] = None
        pm.message(manager, "pm", "启动产品经理失败，请检查 Python 安装。")
        save(storage() / "manager.json", manager)
        raise


async def run_pm(job):
    require(re.fullmatch("[a-f0-9]{24}", job), "无效编号")
    directory = storage() / "manager" / job
    try:
        answer = await pm.consult(directory)
        failure = None
    except Exception as exc:
        failure = str(exc)[:240] or "模型请求超时"
    for _ in range(80):
        try:
            with lock(storage() / "write.lock"):
                manager = pm.load(storage())
                if (manager["pending"] or {}).get("id") != job:
                    return
                try:
                    require(not failure, failure)
                    original = read(directory / "request.json")["context"]["current"]
                    last = current()
                    if answer.get("plan") is not None:
                        latest = get(last) if last else None
                        require(
                            last == (original["id"] if original else None)
                            and pm.board_id(latest) == pm.board_id(original),
                            "任务图已经改变，请按最新版本重发需求。",
                        )
                        if original and original["status"] in BUSY:
                            pm.can_revise(latest, answer["plan"])
                    pm.apply_answer(manager, answer, original)
                    save(directory / "reply.json", answer)
                except (ValueError, TypeError, KeyError) as exc:
                    pm.message(manager, "pm", "我没能完成本次请求。" + str(exc)[:240])
                    manager["pending"] = None
                save(storage() / "manager.json", manager)
                return
        except ValueError:
            await asyncio.sleep(0.05)
    raise RuntimeError("无法写入产品经理回复")


def launch(plan, manager, proposal=None):
    """Called only inside the scoped write lock, after version checks."""
    if any(n.get("mode") == "pm" for n in plan.get("nodes", [])):
        require(
            proposal and _SCOPE.get(), "项目经理开发需要在当前 Codex 对话中提交计划"
        )
    validate(plan)
    turn = _TURN.get()
    snap = survey.attach(plan, _SCOPE.get())
    projection = None
    if workload.coordinated(plan):
        projection = economy.preflight(
            plan,
            pricing.load(pricing.DEFAULT),
            storage() / "runs",
            (turn or {}).get("model") or economy.PRIMARY,
            facts=snap["facts"] if snap else None,
        )
    if projection:
        live = economy.check_start(projection, plan, turn)
    run = Run(storage() / "runs", plan)
    if (
        proposal
        and workload.coordinated(plan)
        and current()
        and not plan.get("newProject")
    ):
        previous = folder(current())
        if read(previous / "state.json")["status"] != "delivered":
            inherited = list(judgment.findings(previous).values())
            for offset in range(0, len(inherited), 16):
                judgment.register(run.dir, inherited[offset : offset + 16])
    if snap:
        save(run.dir / "reference.json", snap["source"])
        run.state["projectFacts"] = snap["facts"]
    if projection:
        run.state["estimate"] = projection
        run.state["budgetLive"] = live
        if turn:
            run.state["turnRef"] = turn["key"]
    if plan.get("reuse") and current():
        prior = folder(current())
        run.reuse(prior)
    if proposal:
        run.state["applied"] = proposal["id"]
        run.log("planning", dialogue=proposal.get("dialogue", []))
    if manager.get("proposal"):
        manager["proposal"] = None
        manager["seq"] += 1
        save(storage() / "manager.json", manager)
    save(storage() / "current.json", dict(id=run.state["id"]))
    spawn(run)
    return run.state["id"]


def enqueue(key, state, command):
    command["generation"] = state.get("generation", 0)
    save(
        folder(key)
        / ("cmd-" + str(time.time_ns()) + "-" + secrets.token_hex(3) + ".json"),
        command,
    )


def start_planned(key, state, manager):
    proposal = manager["proposal"]
    if proposal["mode"] == "new":
        rid = launch(proposal["plan"], manager, proposal)
        started = dict(action="started", run=rid, version=proposal["id"])
        if workload.coordinated(proposal["plan"]):
            s = get(rid)
            proj = s["estimate"]
            pm_node = next(n for n in s["plan"]["nodes"] if n["mode"] == "pm")
            started.update(
                managerFiles=next(
                    n["files"] for n in s["plan"]["nodes"] if n["mode"] == "pm"
                ),
                coordination=proj["coordination"],
                budgetLive=s.get("budgetLive"),
                next="用 taskflow_delivery(park=true) 统一等候交付或验收，无需提交空文件。"
                if not pm_node["files"]
                else "使用宿主授权工具在开发副本实现并 pm_commit，收到 needs_validation 时按目标验收。"
                if s["plan"].get("preflight")
                else "按分工提交经理文件并等待统一验收。",
            )
        return judgment.attach(folder(rid), started)
    require(
        proposal["run"] == key and proposal["base"] == pm.board_id(state),
        "流程版本已变化",
    )
    pm.can_revise(state, proposal["plan"])
    if workload.coordinated(proposal["plan"]):
        require(not contribution.pending_revision(folder(key)), "已有待处理计划变更")
        contribution.revision_guard(folder(key), state)
        economy.preflight(
            proposal["plan"],
            pricing.load(pricing.DEFAULT),
            storage() / "runs",
            state["estimate"]["primary"],
            facts=state.get("projectFacts"),
            native=state["estimate"].get("dsh"),
        )
    manager["proposal"] = None
    manager["seq"] += 1
    save(storage() / "manager.json", manager)
    enqueue(key, state, dict(op="revise", proposal=proposal))
    return dict(action="revision_queued", run=key, version=proposal["id"])


def repair_source(args):
    require(
        isinstance(args, dict)
        and set(args) == {"run", "version", "revision", "paths", "offset"}
        and type(args["revision"]) is int
        and args["revision"] > 0,
        "需要当前集成修订号",
    )
    rid = args["run"]
    require(rid and rid == current(), "流程已变化")
    with lock(storage() / "write.lock"):
        s = get(rid)
        end = s["final"]
        t = s["tasks"][end]
        require(
            current() == rid
            and s["status"] == "running"
            and t.get("needsFix") == args["revision"]
            and args["version"] == s.get("applied")
            and not contribution.slot(folder(rid), s, args["revision"]).exists(),
            "修订已变化",
        )
        paths = args["paths"]
        start = args["offset"]
        require(
            isinstance(paths, list)
            and 1 <= len(paths) <= 6
            and all(isinstance(p, str) for p in paths)
            and type(start) is int
            and 0 <= start <= 256000,
            "需要1至6份诊断文件及偏移量",
        )
        wd = folder(rid) / end / str(t["attempt"]) / "workspace"
        data = recovery.read_files(wd, paths, t["repairManifest"])
        stop = start + 12000 // len(paths)
        return dict(
            **judgment.attach(folder(rid), {}),
            source={k: v[start:stop] for k, v in data.items()},
            more=[k for k, v in data.items() if len(v) > stop],
            nextOffset=stop,
        )


def repair_excerpt(path, s, t):
    """Provide only verified local lines cited in the integration traceback."""
    manifest = t.get("repairManifest", {})
    msg = (t.get("checkResult") or {}).get("summary", "").replace("\\", "/")
    matches = re.findall(r'File "([^"\r\n]+)", line (\d{1,8})', msg)
    wanted = {}
    for raw, num in reversed(matches):
        files = [
            name
            for name in manifest
            if name.endswith(".py") and (raw == name or raw.endswith("/" + name))
        ]
        if len(files) == 1 and len(wanted) < 2:
            wanted.setdefault(files[0], int(num))
    if not wanted:
        return []
    try:
        wd = path / s["final"] / str(t["attempt"]) / "workspace"
        src = recovery.read_files(wd, list(wanted), manifest)
        out = []
        for name, num in wanted.items():
            lines = src[name].splitlines()
            start = max(0, num - 5)
            if 1 <= num <= len(lines):
                out.append(
                    dict(
                        path=name,
                        line=num,
                        start=start + 1,
                        text="\n".join(lines[start : num + 4])[:900],
                    )
                )
        return out
    except (OSError, ValueError):
        return []


def manager_commit(args):
    """Only the scoped host manager can submit. No panel bridge can commit."""
    require(_SCOPE.get(), "需要 Codex 当前对话")
    require(type(args.get("park", True)) is bool, "等待模式无效")
    rid = args["run"]
    if "decision" in args:
        require(not {"files", "route"} & args.keys(), "验收决定不能与文件或路由混用")
    if "route" in args:
        until = time.monotonic() + 475
        phase = routing.submit(args)
        receipt = delivery(rid, park=args.get("park", True), deadline=until)
        receipt["managerPhase"] = phase
        return receipt
    with lock(storage() / "write.lock"):
        require(rid and current() == rid, "运行已变化")
        state = get(rid)
        if "concerns" in args and not {"files", "decision"} & args.keys():
            rev = args.get("revision", 0)
            issues = judgment.report(
                folder(rid), state, args["version"], rev, args["concerns"]
            )
            return dict(
                run=rid,
                version=args["version"],
                revision=rev,
                status="recorded",
                concerns=issues,
                next="继续可做的部分，修复后核验合并候选。未解决时说明选项和影响，不得宣称已交付。",
            )
        if state.get("applied"):
            require(
                not routing.active(folder(rid), state, args.get("revision", 0)),
                "经理阶段执行中，不可重复提交",
            )
        if "concerns" in args:
            rev = args.get("revision", 0)
            routing.guard(folder(rid), state, args["version"], rev)
            judgment.register(folder(rid), args["concerns"])
        if "decision" in args:
            contribution.decide(
                folder(rid), state, args["version"], args["revision"], args["decision"]
            )
        else:
            contribution.submit(
                folder(rid),
                state,
                args["version"],
                args.get("revision", 0),
                args["files"],
            )
    return delivery(rid, park=args.get("park", True))


def manager_recover(args):
    require(_SCOPE.get(), "需要 Codex 当前对话")
    require(
        isinstance(args, dict) and type(args.get("park", True)) is bool, "接管参数无效"
    )
    rid = args["run"]
    require(storage().is_dir(), "当前会话尚无运行")
    with lock(storage() / "write.lock"):
        require(rid and current() == rid, "运行已变化")
        state = get(rid)
        economy.refresh_budget(state, folder(rid))
        result = recovery.submit(folder(rid), state, args)
    if result is not None:
        return judgment.attach(folder(rid), result)
    return delivery(rid, park=args.get("park", True))


def candidate(path, s, t, rev):
    if not rev or "repairManifest" not in t:
        return {}
    manifest = t["repairManifest"]
    export = path / s["final"] / str(t["attempt"]) / f"candidate-{rev}" / "workspace"
    info = dict(
        folder=str(export),
        digest=contribution.manifest_id(manifest),
        sha256=manifest,
        hostHelper=str(Path(__file__).with_name("development.py").resolve()),
    )
    if workload.dsh_page(s["plan"]):
        info["visibleBrowser"] = dict(
            provider="dsh",
            visible=True,
            instructions="可信静态页审阅后用 taskflow_preview 传 run、revision、digest、files（入口排首位），仅准备预览，用户主动点击当前拓扑「查看候选预览」后才打开。打开不代表交互。需用 taskflow_interact 在右栏当前可见页 observe、click，并核对真实前后结果。仅经理同一可见页实测后 accept 并附 dshObservation={source:host,previewId:预览编号,before:操作前,steps:操作,result:操作后}。不通过请修复后重新预览。无能力用 blocked，不能用 Edge 代替。",
        )
    elif workload.visible_page(s["plan"]):
        info["visibleBrowser"] = dict(
            provider="iab",
            visible=True,
            previewHelper=str(Path(__file__).with_name("preview.py").resolve()),
            instructions="仅用户明确要求可见验收时，当前经理用宿主工具在 Codex 内置可见浏览器打开已核实的本机候选，实际操作后 accept 时传 decision.iabObservation。缺工具用 blocked，不用 Edge 代替。可信静态页可执行 python -I -B -X utf8 <previewHelper> <folder> <digest> index.html [逐个列出的资源]，读取输出 url。动态项目用隔离副本本地服务。",
        )
    estimate = s.get("estimate") or {}
    metering.enrich(s, path)
    pm = None
    if survey.THREAD.get() and s.get("turnRef") and estimate:
        import monitor

        monitor.snapshot(survey.THREAD.get())
        pm = monitor.reader(survey.THREAD.get().lower()).costs.charge(
            s["turnRef"], estimate["pmRate"], estimate["primary"]
        )
    economy.ledger(s, pm)
    return dict(
        candidate=info,
        preflight=workload.preflight(s["plan"]),
        progress=dict(
            elapsedSeconds=max(0, now() - s.get("dispatched", s["started"])) / 1000,
            **(
                {"targetCredits": s["plan"]["targetCredits"]}
                if "targetCredits" in s["plan"]
                else {}
            ),
            charges=s.get("unified", s.get("charges")),
            mainSessionMeasured=bool(pm and pm.get("credits") is not None),
        ),
        validation="经理用宿主授权工具在独立开发副本验证候选，勿修改导出目录。通过后 decision.accept，未过改交 files/route，或 decision.stop。权限不足用 decision.blocked 如实说明。"
        if t.get("awaitingValidation")
        else "修复后提交变更。仅环境变化可 decision.recheck，无法继续用 decision.stop，缺权限用 decision.blocked。",
    )


def delivery(rid, seconds=0, *, park=False, deadline=None):
    observed = []
    receipt = _delivery(rid, seconds, park=park, deadline=deadline, observed=observed)
    if observed and observed[0].get("estimate"):
        receipt["budgetLive"] = economy.refresh_budget(observed[0], folder(rid))
    judgment.attach(folder(rid), receipt)
    if receipt.get("concerns") and receipt["status"] == "needs_validation":
        receipt["validation"] = (
            "使用宿主授权工具核验合并副本。权限不足用 blocked，说明未验证项。"
        )
        receipt["next"] = (
            "按当前摘要逐项核对 concerns 与可选 preflight。accept 需 resolutions，说明契约、局部边界与调用方不变量验证。未解决则修复或 stop，说明证据、选项和取舍。"
        )
    return receipt


def _delivery(rid, seconds=0, *, park=False, deadline=None, observed=None):
    """Wait only on an exact run under this thread. Never launch or approve anything."""
    require(type(seconds) is int and 0 <= seconds <= 15, "等待时间须为 0 到 15 秒")
    require(type(park) is bool, "等待模式无效")
    if park:
        seconds = 480
    path = folder(rid)
    require((path / "state.json").is_file(), "本会话没有这个运行")
    until = time.monotonic() + seconds
    if deadline is not None:
        until = min(until, deadline)
    while True:
        s = get(rid)
        if observed is not None:
            observed[:] = [s]
        require(s["id"] == rid, "运行标识不匹配")
        pending = recovery.pending(path, s)
        t = s["tasks"].get(s.get("final"), {})
        rev = t.get("needsFix", 0)
        phase = (
            routing.phase_state(path, s, rev)
            if s.get("applied") and s["status"] == "running"
            else {}
        )
        if pending:
            if phase:
                pending["managerPhase"] = phase
            return pending
        if (
            phase.get("status") == "failed"
            and not contribution.slot(path, s, rev).is_file()
        ):
            node = next(n for n in s["plan"]["nodes"] if n["id"] == s["final"])
            return dict(
                run=rid,
                version=s["applied"],
                revision=rev,
                managerPhase=phase,
                status="needs_validation"
                if t.get("awaitingValidation")
                else "needs_fix"
                if rev
                else "needs_files",
                **candidate(path, s, t, rev),
                files=list(t.get("repairManifest", {})) if rev else node["files"],
                diagnostic=t.get("checkResult"),
                next="阶段已停止，直接 pm_commit(files) 接管。禁止重复路由。",
            )
        if (
            s["status"] == "running"
            and t.get("status") == "running"
            and (t.get("awaitingManager") or t.get("needsFix"))
        ):
            rev = t.get("needsFix", 0)
            if (
                not contribution.slot(path, s, rev).is_file()
                and phase.get("status") != "running"
            ):
                return dict(
                    run=rid,
                    version=s.get("applied"),
                    status="needs_validation"
                    if t.get("awaitingValidation")
                    else "needs_fix"
                    if rev
                    else "needs_files",
                    **candidate(path, s, t, rev),
                    revision=rev,
                    diagnostic=t.get("checkResult"),
                    files=list(t.get("repairManifest", {})),
                    excerpts=repair_excerpt(path, s, t) if rev else [],
                    next="按 preflight 验证，可用 pm_context(repair) 读源码。"
                    if t.get("awaitingValidation")
                    else "若需要定位错误，pm_context 仅传 repair={run,version,revision,paths,offset:0}。提交修复时用原修订号。"
                    if rev
                    else "提交经理文件",
                    task=s["final"],
                )
        remaining = until - time.monotonic()
        if s["status"] not in ("running", "stopping") or remaining <= 0:
            break
        time.sleep(min(0.35, remaining))
    tasks = s["tasks"]
    result = dict(
        run=rid,
        status=s["status"],
        version=s.get("applied"),
        tasks={
            k: dict(status=t["status"], error=t.get("error")) for k, t in tasks.items()
        },
        warning=s.get("warning"),
        error=s.get("error"),
    )
    if s["status"] == "delivered":
        if _SCOPE.get() and rid == current():
            manager = pm.public(storage())
            if not manager.get("proposal"):
                result["after"] = dict(
                    seq=manager["seq"], base=pm.board_id(s), expected=rid
                )
        target = path / "delivery.md"
        require(
            not target.is_symlink() and target.resolve().is_relative_to(path.resolve()),
            "交付文件路径无效",
        )
        body = target.read_bytes().decode("utf-8")
        final = tasks[s["final"]]
        require(
            final["status"] == "done"
            and digest(body) == s.get("sha") == final.get("sha")
            and body == final["output"],
            "交付文件校验失败",
        )
        if final.get("manifest") is not None:
            from handoff import verify

            verify(
                path / s["final"] / str(final["attempt"]) / "workspace",
                final["manifest"],
            )
        result.update(file=str(target), content=body, sha256=s["sha"], final=s["final"])
        if final.get("manager"):
            result["integration"] = final.get("checkResult")
            result["contributions"] = final.get("contributions", [])
        result["workspaces"] = {
            k: dict(
                folder=str(path / k / str(t["attempt"]) / "workspace"), files=t["files"]
            )
            for k, t in tasks.items()
            if t.get("files")
        }
    if s["status"] not in ("running", "stopping"):
        metering.enrich(s, path)
        result["budget"] = s["budget"]
        if "unified" in s:
            result["unified"] = s["unified"]
        if s.get("managerStages"):
            result["managerStages"] = s["managerStages"]
        result["workTiming"] = workload.timing(s)
    return result


def request(data, *, native_auto=False):
    require(isinstance(data, dict), "无效请求")
    op = data.get("op")
    require(
        not native_auto or (_SCOPE.get() and op == "pm_propose"),
        "自动执行需要当前 Codex 会话",
    )
    storage().mkdir(parents=True, exist_ok=True)
    if op == "status":
        return snapshot(data)
    if op == "pm_delivery":
        return delivery(
            data.get("run"), data.get("seconds", 0), park=data.get("park", False)
        )
    if op == "pm_history":
        key = data.get("run") or current()
        if not key:
            return dict(run=None, messages=[], next=None)
        return journal.page(
            get(key), folder(key), data.get("node"), data.get("after", 0)
        )
    if op == "pm_context":
        key = current()
        state = get(key) if key else None
        context = pm.context(pm.public(storage()), state)
        if state:
            metering.enrich(state, folder(key))
            judgment.attach(folder(key), context)
            context["current"]["budget"] = state["budget"]
            context["budgetLive"] = economy.refresh_budget(state)
            for node, row in state["tasks"].items():
                context["current"]["tasks"][node]["budget"] = row["budget"]
        return context
    with lock(storage() / "write.lock"):
        key = current()
        if op in ("pm_say", "pm_propose", "pm_dismiss", "pm_reset"):
            manager = pm.load(storage())
            state = get(key) if key else None
            if op == "pm_say":
                ask_pm(data, state, manager)
            else:
                pm.ensure_fresh(manager, data.get("seq"))
                if op == "pm_dismiss":
                    require(
                        (manager.get("proposal") or {}).get("id")
                        == data.get("proposal"),
                        "提案已更新",
                    )
                    manager["proposal"] = None
                    manager["seq"] += 1
                elif op == "pm_reset":
                    require(data.get("confirm") is True, "请确认新建项目对话")
                    require(
                        not state or state["status"] not in BUSY, "请先完成当前运行"
                    )
                    save(
                        storage() / ("pm-archive-" + str(time.time_ns()) + ".json"),
                        manager,
                    )
                    manager = {**pm.initial(), "seq": manager["seq"] + 1}
                else:
                    require(
                        "expected" in data
                        and data["expected"] == key
                        and data.get("base") == pm.board_id(state),
                        "任务图已变化，请重新读取",
                    )
                    require(
                        data.get("plan") is None or isinstance(data["plan"], dict),
                        "提案格式无效",
                    )
                    pm.message(manager, "user", data["goal"])
                    pm.apply_answer(manager, data, state)
                    if native_auto and data.get("plan") is not None:
                        submitted = start_planned(key, state, manager)
                        return dict(manager=manager, submitted=submitted)
                save(storage() / "manager.json", manager)
        elif op == "save":
            validate(data["plan"])
            save(storage() / "draft.json", data["plan"])
        elif op == "start":
            require(data.get("confirm") is True, "请确认启动独立智能体")
            require(
                "expected" in data and data["expected"] == key,
                "其他入口已启动流程，请刷新",
            )
            if key:
                require(get(key)["status"] not in BUSY, "当前已有运行中的流程")
            manager = pm.load(storage())
            pm.ensure_fresh(manager, manager["seq"])
            if data.get("proposal"):
                proposal = manager["proposal"]
                require(
                    proposal
                    and proposal["id"] == data["proposal"]
                    and proposal["mode"] == "new"
                    and proposal["run"] == key
                    and proposal["plan"] == data["plan"],
                    "提案已更新，请重新确认",
                )
            launch(data["plan"], manager, proposal if data.get("proposal") else None)
        elif op in ACTIONS or op == "retry":
            require(key and data.get("id") == key, "只能操作当前运行")
            state = get(key)
            if op == "retry":
                require(data.get("confirm") is True, "请确认重试")
                require(state["status"] not in BUSY, "当前任务正在执行")
                run = Run.restore(folder(key))
                run.retry()
                spawn(run)
            else:
                require(state["status"] in BUSY, "流程已结束")
                if op in ["accept", "reject"]:
                    require(
                        state["tasks"].get(data.get("node"), {}).get("status")
                        == "review",
                        "未等待验收",
                    )
                command = dict(op=op, node=data.get("node"))
                if op in ("hold", "release"):
                    task = state["tasks"].get(data.get("node"), {})
                    require(
                        task.get("status")
                        in (
                            ("held",)
                            if op == "release"
                            else ("ready", "waiting", "running", "blocked")
                        ),
                        "当前状态不可操作",
                    )
                    require(data.get("confirm") is True, "请确认节点操作")
                if op == "revise":
                    manager = pm.load(storage())
                    pm.ensure_fresh(manager, manager["seq"])
                    proposal = manager["proposal"]
                    require(
                        data.get("confirm") is True
                        and proposal
                        and proposal["mode"] == "revise"
                        and proposal["id"] == data.get("proposal")
                        and proposal["run"] == key
                        and proposal["base"] == pm.board_id(state),
                        "方案已过期，请刷新后再规划",
                    )
                    pm.can_revise(state, proposal["plan"])
                    command["proposal"] = proposal
                if op in ("accept", "reject", "hold", "release"):
                    command["attempt"] = state["tasks"][data["node"]]["attempt"]
                enqueue(key, state, command)
        else:
            raise ValueError("不支持的指令")
        return snapshot({})


async def drive(rid):
    path = folder(rid)
    with lock(path / "owner.lock"):
        s = read(path / "state.json")
        require(
            s["status"] == "running" and s["id"] == rid and current() == rid,
            "运行已失效",
        )
        run = Run.__new__(Run)
        run.dir = path
        run.state = s
        from worker import execute

        validate(s["plan"])
        run.setup(execute)
        job = asyncio.create_task(run.run())
        while not job.done():
            for cmd in sorted(path.glob("cmd-*.json")):
                data = read(cmd)
                try:
                    require(
                        data.get("generation", 0) == run.state.get("generation", 0),
                        "已忽略旧运行指令",
                    )
                    if "attempt" in data:
                        require(
                            data["attempt"] == run.tasks[data["node"]]["attempt"],
                            "节点已变化",
                        )
                    if data["op"] == "revise":
                        if workload.coordinated(data["proposal"]["plan"]):
                            await asyncio.to_thread(
                                economy.catalog, pricing.load(pricing.DEFAULT)
                            )
                        run.revise(data["proposal"])
                    else:
                        run.control(data["op"], data["node"])
                except (ValueError, OSError) as exc:
                    run.state["warning"] = str(exc)
                    run.log("warning", error=str(exc))
                finally:
                    cmd.unlink(missing_ok=True)
            await asyncio.wait([job], timeout=0.22)
        await job


def reply(obj, *, native_auto=False):
    try:
        return dict(ok=True, data=request(obj, native_auto=native_auto))
    except Exception as e:
        return dict(ok=False, error=str(e)[:360])


def desktop(data):
    key = data.pop("selectedScope", "") if isinstance(data, dict) else ""
    choices = available()
    if key and key not in choices:
        return dict(ok=False, error="会话工作台不存在")
    with scoped(key):
        answer = reply(data)
        if answer["ok"] and "history" in answer["data"]:
            answer["data"]["scopes"] = choices
        return answer


if __name__ == "__main__":
    if len(sys.argv) in (3, 4) and sys.argv[1] in ("--pm", "--drive"):
        tid = os.environ.pop("TASKFLOW_METER_THREAD", "")
        if (
            sys.argv[1] == "--drive"
            and len(sys.argv) == 4
            and tid
            and digest(tid.lower())[:32] == sys.argv[3]
        ):
            survey.THREAD.set(tid)
        with scoped(sys.argv[3] if len(sys.argv) == 4 else ""):
            asyncio.run((run_pm if sys.argv[1] == "--pm" else drive)(sys.argv[2]))
    else:
        line = sys.stdin.buffer.readline(512000)
        print(json.dumps(desktop(json.loads(line)), ensure_ascii=True))

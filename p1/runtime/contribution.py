"""Versioned manager contributions. No model runs or host shell execution."""

import asyncio
import hashlib
import json
import re
import sys
import time
import os
import handoff
import judgment
import identity
import workload
from worker import Codex


def ensure(ok, msg):
    if not ok:
        raise ValueError(msg)


def validate_files(files):
    ensure(
        isinstance(files, list) and 1 <= len(files) <= 24, "请提交 1 至 24 个源码文件"
    )
    seen = set()
    total = 0
    for f in files:
        ensure(
            isinstance(f, dict) and set(f) == {"path", "content"}, "提交文件格式无效"
        )
        name = f["path"]
        ensure(
            isinstance(name, str)
            and re.fullmatch(r"[A-Za-z0-9_一-龥][\w.-]*(?:/[\w-][\w.-]*)*", name)
            and len(name) <= 165,
            "请使用相对源码路径",
        )
        ensure(
            all(
                not part.endswith(".")
                and not os.path.isreserved(part)
                and part.lower() not in ("node_modules", "__pycache__", "inputs.json")
                for part in name.split("/")
            ),
            "文件名不可用",
        )
        ensure(name.casefold() not in seen, "文件重名")
        seen.add(name.casefold())
        ensure(
            isinstance(f["content"], str)
            and f["content"].strip()
            and "\0" not in f["content"],
            "仅支持非空文本",
        )
        total += len(f["content"].encode("utf8"))
    ensure(total <= 256000, "提交总量不能超过 256000 字节")
    return {f["path"]: f["content"].encode("utf8") for f in files}


def slot(root, state, revision):
    version = state.get("applied")
    ensure(
        isinstance(version, str) and re.fullmatch("[a-f0-9]{16}", version),
        "缺少本次项目经理计划版本",
    )
    ensure(type(revision) is int and 0 <= revision, "修订号无效")
    return root / f"manager-{version}-{state.get('generation', 0)}-{revision}.json"


def revised_files(wd, files, *, source=None):
    """Resolve a bounded set of exact single-occurrence edits on this run only."""
    ensure(isinstance(files, list) and 1 <= len(files) <= 24, "改动数量无效")
    manifest = None
    out = []
    for f in files:
        ensure(isinstance(f, dict), "文件格式无效")
        if "content" in f:
            out.append(f)
            continue
        if set(f) == {"path", "unchanged"}:
            ensure(
                source is not None
                and f["unchanged"] is True
                and isinstance(f["path"], str)
                and f["path"] in source,
                "只能原样沿用已绑定的基线文件",
            )
            out.append(dict(path=f["path"], content=source[f["path"]]))
            continue
        ensure(set(f) == {"path", "find", "replace"}, "请提供 path、find 和 replace")
        name = f["path"]
        validate_files([dict(path=name, content="ok")])
        if source is None:
            if manifest is None:
                manifest = handoff.collect(wd)
            ensure(name in manifest, "只能修改已经合入的文件")
        else:
            ensure(name in source, "首次替换须来自本次引用源码")
        old, new = f["find"], f["replace"]
        ensure(
            isinstance(old, str)
            and old
            and isinstance(new, str)
            and len(new) + len(old) <= 256000,
            "替换文本无效",
        )
        if source is not None:
            text = source[name]
        else:
            content = (wd / name).read_bytes()
            ensure(
                len(content) <= 256000
                and hashlib.sha256(content).hexdigest() == manifest[name],
                "文件太大或已变更",
            )
            text = content.decode("utf8")
        ensure(text.count(old) == 1 and old != new, "原文必须唯一匹配且替换后有变化")
        out.append(dict(path=name, content=text.replace(old, new, 1)))
    validate_files(out)
    return out


def revision_guard(root, state):
    """Keep the existing submit barrier until integration actually begins."""
    import routing

    row = state["tasks"][state["final"]]
    if not row.get("attempt"):
        ensure(not slot(root, state, 0).exists(), "项目经理已提交本版，不能换版")
        return False
    rev = row.get("needsFix", 0)
    ensure(
        not row.get("sealedForDelivery") and not routing.active(root, state, rev),
        "当前候选已封存或阶段仍在运行",
    )
    if rev:
        ensure(not slot(root, state, rev).exists(), "候选已有待处理决定")
    return True


def pending_revision(root):
    from engine import read

    for path in root.glob("cmd-*.json"):
        try:
            if read(path).get("op") == "revise":
                return True
        except FileNotFoundError:
            continue
    return False


def submit(root, state, version, revision, files):
    from engine import save, read

    end = state["final"]
    row = state["tasks"][end]
    node = next(n for n in state["plan"]["nodes"] if n["id"] == end)
    ensure(
        node.get("mode") == "pm"
        and state["status"] == "running"
        and row["status"] in ("waiting", "running", "ready"),
        "本流程没有可提交的项目经理任务",
    )
    ensure(version == state.get("applied"), "流程版本不匹配")
    ensure(not pending_revision(root), "计划变更正在应用")
    target = slot(root, state, revision)
    fingerprint = hashlib.sha256(
        json.dumps(files, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    if target.exists():
        ensure(
            read(target).get("request") == fingerprint,
            "该修订已经收到，禁止重复覆盖",
        )
        return
    if revision:
        ensure(row.get("needsFix") == revision, "当前没有匹配的修复请求")
    else:
        ensure(not row.get("needsFix"), "请使用当前修订号")
    request = fingerprint
    if revision:
        wd = root / end / str(row["attempt"]) / "workspace"
        files = revised_files(wd, files)
        if "repairManifest" in row:
            handoff.verify(wd, row["repairManifest"])
            changed = {
                f["path"]: hashlib.sha256(f["content"].encode("utf8")).hexdigest()
                for f in files
            }
            ensure(
                row["repairManifest"] | changed != row["repairManifest"],
                "文件没有变化，请根据诊断修复、说明环境变化后复验或止损",
            )
        allowed = {f for n in state["plan"]["nodes"] for f in n.get("files", [])}
        ensure(
            not allowed or all(f["path"] in allowed for f in files), "修订超出文件清单"
        )
        fingerprint = hashlib.sha256(
            json.dumps(files, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    else:
        if isinstance(files, list) and any(
            isinstance(f, dict) and ("find" in f or "unchanged" in f) for f in files
        ):
            import survey

            files = revised_files(
                None, files, source=survey.reference(root, state["plan"])
            )
            fingerprint = hashlib.sha256(
                json.dumps(files, sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
        validate_files(files)
        if node.get("files"):
            expected = set(node["files"])
            ensure(
                {f["path"] for f in files} == expected,
                "首次提交须完整包含项目经理文件 " + "、".join(sorted(expected)),
            )
    save(
        target,
        dict(
            files=files,
            request=request,
            fingerprint=fingerprint,
            at=int(time.time() * 1000),
        ),
    )


async def unittest_check(wd, minimum=None):
    # A fresh non-model MXC command session. Never run candidate sources in the host interpreter.
    client = Codex("local-tests", lambda *a, **k: None, wd)
    client.workspace = True
    try:
        await client.open(tools=[])
        result = await client.rpc(
            "command/exec",
            dict(
                command=[
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    "-c",
                    "import sys,os,unittest;sys.path.insert(0,os.getcwd());s=unittest.defaultTestLoader.discover('.');r=unittest.TextTestRunner(verbosity=1).run(s);sys.exit(0 if r.testsRun and r.wasSuccessful() and len(r.skipped)<r.testsRun and (not int(sys.argv[1]) or (not r.skipped and r.testsRun>=int(sys.argv[1]))) else 1)",
                    str(minimum or 0),
                ],
                cwd=str(wd),
                timeoutMs=90000,
                sandboxPolicy=dict(
                    type="workspaceWrite",
                    writableRoots=[str(wd)],
                    networkAccess=False,
                    excludeTmpdirEnvVar=True,
                    excludeSlashTmp=True,
                ),
            ),
        )
        log = (result.get("stdout", "") + "\n" + result.get("stderr", "")).strip()
        ok = result.get("exitCode") == 0 and re.search(r"Ran [1-9]\d* tests? in ", log)
        return dict(
            ok=bool(ok),
            code=result.get("exitCode"),
            summary=log[-2200:].replace(str(wd), "."),
        )
    finally:
        await client.close()


def manifest_id(manifest):
    return hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def visible_evidence(plan, decision):
    if workload.dsh_page(plan) and decision["action"] == "accept":
        record = decision.get("dshObservation")
        ensure(
            "iabObservation" not in decision
            and isinstance(record, dict)
            and set(record) == {"source", "previewId", "before", "steps", "result"}
            and record["source"] == "host"
            and isinstance(record["previewId"], str)
            and re.fullmatch("[a-f0-9]{32}", record["previewId"])
            and all(
                isinstance(record[k], str)
                and record[k].strip()
                and len(record[k]) <= 1200
                for k in ("before", "steps", "result")
            ),
            "请记录 DSH 同一可见页的操作、结果和来源，只有预览或无工具用 blocked",
        )
        return
    ensure("dshObservation" not in decision, "仅 DSH 可见验收通过时填写交互记录")
    if workload.visible_page(plan) and decision["action"] == "accept":
        observation = decision.get("iabObservation")
        ensure(
            isinstance(observation, str)
            and observation.strip()
            and len(observation) <= 1200,
            "请记录 Codex 内置浏览器实际操作与结果，工具不可用请用 blocked",
        )
    else:
        ensure("iabObservation" not in decision, "仅 iab: 验收通过时填写内置浏览器记录")


def decide(root, state, version, revision, decision):
    ensure(not pending_revision(root), "计划变更正在应用")
    from engine import save

    row = state["tasks"][state["final"]]
    p = slot(root, state, revision)
    ensure(
        state["status"] == "running"
        and state.get("applied") == version
        and row["status"] == "running"
        and revision
        and row.get("needsFix") == revision
        and not p.exists(),
        "验收请求已失效",
    )
    ensure(
        isinstance(decision, dict)
        and {"action", "digest", "summary"}
        <= decision.keys()
        <= {
            "action",
            "digest",
            "summary",
            "artifactSha256",
            "resolutions",
            "iabObservation",
            "dshObservation",
        },
        "验收决定格式无效",
    )
    ensure(decision["digest"] == manifest_id(row["repairManifest"]), "候选已变化")
    action = decision["action"]
    ensure(
        action in ("stop", "blocked")
        or (
            action == "accept"
            and row.get("awaitingValidation")
            and row["checkResult"]["ok"]
        )
        or (action == "recheck" and not row["checkResult"]["ok"]),
        "不能跳过失败验收或重复确认",
    )
    summary = decision["summary"]
    ensure(
        isinstance(summary, str) and summary.strip() and len(summary) <= 1600,
        "请说明验证结果、环境变化或止损原因",
    )
    if "artifactSha256" in decision:
        ensure(
            action == "accept"
            and isinstance(decision["artifactSha256"], str)
            and re.fullmatch("[a-f0-9]{64}", decision["artifactSha256"]),
            "交付包摘要无效",
        )
    visible_evidence(state["plan"], decision)
    judgment.check(root, decision)
    save(p, dict(decision=decision))


async def checks(flow, k, wd, node, revision, verified):
    plan = flow.state["plan"]
    units_enabled = node.get("check", "files") == "unittest"
    if not units_enabled and "browser" not in plan:
        return dict(
            ok=True,
            code=None,
            filesOnly=True,
            summary="文件清单通过，未运行内置自动测试。",
        )
    import browser_check

    minimum = plan.get("minTests")

    async def units():
        if not units_enabled:
            return dict(ok=True, code=None, summary="未选择 unittest。")
        scratch = wd.parent / ("check-" + str(revision)) / "workspace"
        scratch.parent.mkdir()
        handoff.stage([(wd, verified)], scratch)
        result = (
            await unittest_check(scratch, minimum)
            if minimum
            else await unittest_check(scratch)
        )
        if minimum and not result["ok"]:
            result["summary"] = (
                f"至少通过 {minimum} 项，不允许跳过。" + result["summary"]
            )
        return result

    if (
        workload.visible_page(plan) and "browser" not in plan
    ) or not browser_check.enabled(plan, verified, wd):
        return await units()
    web = wd.parent / ("browser-" + str(revision)) / "workspace"
    web.parent.mkdir()
    handoff.stage([(wd, verified)], web)
    result, ui = await asyncio.gather(
        units(), browser_check.run(web, plan.get("browser", []))
    )
    flow.log("browser_check", k, revision=revision, **ui)
    result["browser"] = ui
    result["summary"] = result["summary"][-1700:] + "\n" + ui["summary"]
    if not ui["ok"]:
        result.update(ok=False, code=1)
    return result


async def integrate(flow, k, wd, node):
    from engine import read

    row = flow.tasks[k]
    row.update(local=True, manager=True, tokens=0)
    if not wd.exists():
        wd.mkdir()
    revision = 0
    while True:
        p = slot(flow.dir, flow.state, revision)
        integrate_only = not revision and node.get("files") == [] and node.get("needs")
        if integrate_only:
            # No synthetic source submission or extra model round trip.
            blob = {}
        else:
            if not revision:
                row["awaitingManager"] = True
                flow.snapshot()
            async with asyncio.timeout(1200):
                while not p.is_file() or flow.paused:
                    await asyncio.sleep(0.18)
            blob = read(p)
        decision = blob.get("decision")
        row["processingRevision"] = revision
        previous = row.pop("repairManifest", None)
        row.pop("needsFix", None)
        row.pop("awaitingValidation", None)
        if previous is not None:
            handoff.verify(wd, previous)
        if decision is not None:
            ensure(
                previous is not None and decision["digest"] == manifest_id(previous),
                "候选已变化",
            )
            visible_evidence(flow.state["plan"], decision)
            judgment.check(flow.dir, decision)
            flow.log("pm_validation", k, revision=revision, **decision)
            if decision["action"] in ("stop", "blocked"):
                reason = (
                    "未验证，宿主能力受限。"
                    if decision["action"] == "blocked"
                    else "经理停止集成。"
                ) + decision["summary"]
                row["checkResult"] = dict(
                    ok=False,
                    code=None,
                    summary=reason,
                    host=decision,
                    internal=row["checkResult"],
                )
                raise ValueError(reason)
            if decision["action"] == "accept":
                ensure(
                    (
                        workload.preflight(flow.state["plan"])
                        or judgment.findings(flow.dir)
                    )
                    and row["checkResult"]["ok"],
                    "内置验收未通过",
                )
                handoff.verify(
                    wd.parent / f"candidate-{revision}" / "workspace", previous
                )
                row["checkResult"] = dict(
                    row["checkResult"],
                    host=decision,
                    summary=row["checkResult"]["summary"]
                    + "\n经理验收。"
                    + decision["summary"],
                )
                return "经理完成交付前验证。" + decision["summary"]
            ensure(decision["action"] == "recheck", "验收决定无效")
        elif not integrate_only:
            files = validate_files(blob["files"])
            fingerprint = hashlib.sha256(
                json.dumps(blob["files"], sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
            ensure(blob["fingerprint"] == fingerprint, "项目经理提交已变更")
            row.pop("awaitingManager", None)
            manifest = handoff.collect(wd)
            original = {name.casefold(): name for name in manifest}
            for name in files:
                prior = original.get(name.casefold())
                ensure(
                    not prior or (name == prior and (revision or name == "project.md")),
                    "与前置文件冲突 " + name,
                )
                target = wd / name
                ensure(target.resolve().is_relative_to(wd.resolve()), "路径不在工作区")
                for base in target.parents:
                    if base == wd:
                        break
                    if base.exists():
                        handoff.regular(base, True)
            for name, content in files.items():
                dst = wd / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                with dst.open("wb" if name in manifest else "xb") as f:
                    f.write(content)
            row.setdefault("contributions", []).append(
                dict(revision=revision, submitted=blob["at"], files=list(files))
            )
            flow.log(
                "pm_files",
                k,
                revision=revision,
                submitted=blob["at"],
                files=list(files),
            )

        verified = handoff.collect(wd)
        outcome = workload.files_error(flow.state, wd, verified) or identity.reconcile(
            flow.state["plan"], wd, verified
        )
        if outcome is True:
            verified = handoff.collect(wd)
            row["titleAligned"] = True
            flow.log("title_aligned", k, revision=revision)
            outcome = None
        try:
            result = (
                dict(ok=False, code=None, summary=outcome)
                if outcome
                else await checks(flow, k, wd, node, revision, verified)
            )
        except (OSError, RuntimeError, TimeoutError) as exc:
            result = dict(
                ok=False,
                code=None,
                summary="验收环境不可用，未验证。"
                + type(exc).__name__
                + " "
                + str(exc)[:350],
            )
        handoff.verify(wd, verified)
        row["checkResult"] = result
        flow.log("integration", k, revision=revision, **result)
        if (
            result["ok"]
            and not workload.preflight(flow.state["plan"])
            and not pending_revision(flow.dir)
            and await judgment.auto_close(flow, row)
        ):
            return (
                "项目经理已整合文件 "
                + "、".join(verified)
                + "\n"
                + result["summary"][-600:]
            )
        revision += 1
        # A disposable export, never the mutable integration directory.
        export = wd.parent / f"candidate-{revision}" / "workspace"
        export.parent.mkdir()
        handoff.stage([(wd, verified)], export)
        row.update(
            repairManifest=verified, needsFix=revision, awaitingValidation=result["ok"]
        )
        flow.snapshot()

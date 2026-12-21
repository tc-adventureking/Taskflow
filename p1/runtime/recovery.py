"""A manager decision is bound to one rejected attempt, its hashes and its run."""

import asyncio
import ast
import hashlib
import json
import re
import secrets
from pathlib import Path
import acceptance
import contribution
import judgment
import economy
import handoff
import planning
import pricing
from contribution import ensure


def slot(root, ticket):
    ensure(
        isinstance(ticket, str) and re.fullmatch("[a-f0-9]{24}", ticket), "接管凭据无效"
    )
    return root / ("rescue-" + ticket + ".json")


def advise(state, key, p):
    """Choose an advisory action using observed diagnostics; never grant approval."""
    row = state["tasks"][key]
    errors = row.get("validation", [{}])[-1].get("errors", {})
    msg = str(p["diagnostic"])
    stats = [int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", msg)]
    many = sum(stats) > 1 or len(errors) > 1
    localized = not many and any(
        s in msg
        for s in (
            "SyntaxError",
            "IndentationError",
            "NameError",
            "JSONDecodeError",
            "AssertionError",
            "FAIL:",
            "缺少",
            "静态",
        )
    )
    failed_before = any(
        a.get("action") == "takeover" for a in row.get("recoveries", [])
    )
    severe = many or not localized or failed_before
    estimate = state.get("estimate", {})
    cfg = estimate.get("alternatives", {}).get(key)
    option = cfg if p["canUpgrade"] and not failed_before else None
    if not option:
        why = "无可用升级选项，分段查看源码，按原需求局部接管"
    elif severe:
        why = "多项或未定位失败，避免原配置重复生成，建议更换配置并复验"
    else:
        why = "单点诊断，核对需求、断言和实现，优先最小修改"
    action = "upgrade" if option and severe else "takeover"
    return dict(
        action=action,
        reason=why,
        alternative=option,
        requiresBudgetReason=bool(
            option and estimate["stress"] + option["credits"] > estimate["target"]
        ),
        advisory=True,
    )


def pending(root, state):
    if state["status"] != "running":
        return None
    for key, row in state["tasks"].items():
        p = row.get("pendingRecovery")
        if not p or row["status"] != "running" or slot(root, p["ticket"]).exists():
            continue
        node = next(n for n in state["plan"]["nodes"] if n["id"] == key)
        return dict(
            run=state["id"],
            version=state["applied"],
            status="needs_recovery",
            node=key,
            ticket=p["ticket"],
            attempt=row["attempt"],
            model=row.get("model"),
            effort=row.get("effort"),
            files=node["files"],
            task=node["task"][:1400],
            missing=[n for n in node["files"] if n not in p["manifest"]],
            diagnostic=p["diagnostic"],
            advice=advise(state, key, p),
            canUpgrade=p["canUpgrade"],
            repairsLeft=p["left"],
            next="立即用 taskflow_pm_recover。inspect 查看指定文件，takeover 提交最小修复，upgrade 换模型或提高强度。保留全部测试，区分实现和断言错误。",
        )
    return None


def test_guard(before, after):
    # Preserve test identities and assertions when correcting a mistaken expectation.
    def inventory(src):
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return {}
        out = {}
        for cls in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            for f in cls.body:
                if isinstance(
                    f, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and f.name.startswith("test"):
                    out[getattr(cls, "name", ""), f.name] = sum(
                        isinstance(x, ast.Assert)
                        or isinstance(x, ast.Call)
                        and getattr(x.func, "attr", "").startswith("assert")
                        for x in ast.walk(f)
                    )
        return out

    orig = inventory(before)
    now = inventory(after)
    ensure(
        all(now.get(k, -1) >= count for k, count in orig.items()),
        "不得移除已有测试或减少断言",
    )


def read_files(wd, names, manifest):
    handoff.verify(wd, manifest)
    data = {}
    for name in names:
        ensure(
            name in manifest and handoff.regular(wd / name).st_size <= 256000,
            "文件大小或归属无效",
        )
        raw = (wd / name).read_bytes()
        ensure(hashlib.sha256(raw).hexdigest() == manifest[name], "接管前源码有变更")
        data[name] = raw.decode("utf-8-sig")
    return data


def submit(root, state, args):
    from engine import save

    ensure(
        isinstance(args, dict)
        and set(args)
        <= {
            "run",
            "version",
            "node",
            "ticket",
            "concerns",
            "action",
            "reason",
            "paths",
            "offset",
            "files",
            "model",
            "effort",
            "budgetReason",
            "park",
        },
        "未知接管参数",
    )
    key = args["node"]
    row = state["tasks"][key]
    p = row.get("pendingRecovery")
    ensure(
        p
        and state["status"] == "running"
        and row["status"] == "running"
        and args["run"] == state["id"]
        and args["version"] == state.get("applied") == p["version"]
        and args["ticket"] == p["ticket"]
        and p["generation"] == state.get("generation", 0)
        and p["attempt"] == row["attempt"],
        "节点状态或版本已变化，重新核对交付状态",
    )
    dst = slot(root, args["ticket"])
    ensure(not dst.exists(), "该决策已收到，禁止重复派工")
    spec = next(n for n in state["plan"]["nodes"] if n["id"] == key)
    wd = root / key / str(row["attempt"]) / "workspace"
    action = args["action"]
    if "concerns" in args:
        judgment.register(root, args["concerns"])
    if action == "inspect":
        names = args.get("paths", [f for f in spec["files"] if f in p["manifest"]])
        offset = args.get("offset", 0)
        ensure(
            isinstance(names, list)
            and 1 <= len(names) <= 24
            and len(set(names)) == len(names)
            and set(names) <= set(spec["files"])
            and type(offset) is int
            and 0 <= offset <= 256000,
            "仅可读取本节点的分工文件",
        )
        out = read_files(wd, names, p["manifest"])
        limit = 16000 // len(names)
        return dict(
            status="needs_recovery",
            node=key,
            source={n: s[offset : offset + limit] for n, s in out.items()},
            more=[k for k, v in out.items() if len(v) > offset + limit],
            nextOffset=offset + limit,
        )
    ensure(action in ("takeover", "upgrade", "stop"), "未知接管操作")
    reason = args.get("reason", "")
    ensure(isinstance(reason, str) and 1 <= len(reason.strip()) <= 800, "说明判断依据")
    decision = dict(action=action, reason=reason)
    handoff.verify(wd, p["manifest"])
    if action == "takeover":
        edits = args["files"]
        ensure(
            isinstance(edits, list)
            and edits
            and all(
                isinstance(e, dict)
                and e.get("path") in spec["files"]
                and "unchanged" not in e
                for e in edits
            ),
            "仅能修改被拒节点负责的文件",
        )
        patches = contribution.revised_files(wd, edits)
        contents = contribution.validate_files(patches)
        if len(contents) > len(spec["files"]):
            raise ValueError("分工不匹配")
        old = read_files(wd, [n for n in contents if n in p["manifest"]], p["manifest"])
        for name, body in contents.items():
            if name not in old:
                continue
            text = body.decode("utf8")
            ensure(text != old[name], "文件没有变化")
            if Path(name).name.startswith("test") and name.endswith(".py"):
                test_guard(old[name], text)
        ensure(
            set(spec["files"]) <= set(p["manifest"]) | set(contents),
            "需要补齐缺失的归属文件",
        )
        decision["files"] = patches
    if action == "upgrade":
        ensure(p["canUpgrade"], "该节点已换过配置，请直接接管")
        book = pricing.load(pricing.DEFAULT)
        model, effort = args["model"], args["effort"]
        ensure(
            effort in economy.catalog(book).get(model, {}).get("efforts", []),
            "型号或档位不可用",
        )
        ensure(
            model != row["model"]
            or planning.EFFORT.get(effort, 0) > planning.EFFORT.get(row["effort"], 0),
            "同型号升级需提高推理强度",
        )
        quote = planning.predict(
            spec["files"], model, effort, spec.get("delivery", "workspace"), book, []
        )["credits"]
        s = state["estimate"]
        reserve = sum(
            t.get("escalation", {}).get("credits", 0) for t in state["tasks"].values()
        )
        for other in state["tasks"].values():
            wait = other.get("pendingRecovery")
            if wait:
                otherfile = slot(root, wait["ticket"])
                if otherfile.is_file():
                    reserve += (
                        json.loads(otherfile.read_bytes())
                        .get("config", {})
                        .get("credits", 0)
                    )
        projected = round(max(s["stress"], s["total"]) + reserve + quote, 5)
        budget = args.get("budgetReason", "")
        if projected > s["target"]:
            ensure(
                isinstance(budget, str) and 0 < len(budget.strip()) <= 600,
                f"含经理及升级估计 {projected} 积分，高于目标。请接管或用 budgetReason 说明必要性。",
            )
        decision.update(
            config=dict(model=model, effort=effort, credits=quote),
            projected=projected,
            budgetReason=budget,
        )
    save(dst, decision)


async def assist(flow, key, spec, wd, assets):
    from engine import read

    row = flow.tasks[key]
    state = flow.state
    ensure(
        not spec.get("review") and flow.nodes[state["final"]].get("mode") == "pm",
        "仅项目经理开发流程可接管",
    )
    manifest = handoff.collect(wd)
    inherited = {name: h for _, m in assets for name, h in m.items()}
    ensure(all(manifest.get(k) == h for k, h in inherited.items()), "前置产物已被修改")
    ensure(
        set(manifest) - inherited.keys() <= set(spec["_assigned"]), "分工外文件不可接管"
    )
    # Only a closed, checked attempt can be rescued. Never bypass a tool violation.
    ensure(
        row.get("validation") and not row["validation"][-1]["ok"],
        "没有可接管的验收记录",
    )
    limit = 1 if row.get("escalated") else 2
    minimum = max(x["tests"] for x in row["validation"])
    for i in range(limit):
        diagnostic = json.dumps(row["validation"][-1]["errors"], ensure_ascii=False)[
            :1800
        ]
        p = dict(
            ticket=secrets.token_hex(12),
            diagnostic=diagnostic,
            version=state["applied"],
            attempt=row["attempt"],
            generation=state.get("generation", 0),
            manifest=manifest,
            left=limit - i,
            canUpgrade=i == 0 and not row.get("escalated"),
        )
        row["pendingRecovery"] = p
        flow.log("recovery_needed", key, attempt=row["attempt"])
        dst = slot(flow.dir, p["ticket"])
        try:
            async with asyncio.timeout(720):
                while flow.paused or not dst.is_file():
                    await asyncio.sleep(0.18)
            ensure(p["version"] == state["applied"], "接管计划已变化")
            decision = read(dst)
        finally:
            row.pop("pendingRecovery", None)
        handoff.verify(wd, manifest)
        action = decision["action"]
        rec = dict(
            action=action,
            reason=decision["reason"],
            attempt=row["attempt"],
            suggested=advise(state, key, p)["action"],
        )
        if action == "upgrade":
            rec.update(decision["config"])
        row.setdefault("recoveries", []).append(rec)
        flow.log("manager_recovery", key, **rec)
        if action == "stop":
            raise ValueError("项目经理终止本节点，未放行")
        if action == "upgrade":
            row.update(
                nextConfig=decision["config"],
                rescueNote=dict(
                    reason=decision["reason"],
                    diagnostic=diagnostic,
                    minimum=minimum,
                    manifest=manifest,
                ),
            )
            return None
        edits = contribution.validate_files(decision["files"])
        ensure(set(edits) <= set(spec["_assigned"]), "修改超出节点分工")
        for name, body in edits.items():
            dest = wd / name
            if name not in manifest:
                parent = wd
                for part in Path(name).parts[:-1]:
                    parent = parent / part
                    parent.mkdir(exist_ok=True)
                    handoff.regular(parent, True)
                with dest.open("xb") as stream:
                    stream.write(body)
            else:
                handoff.regular(dest)
                dest.write_bytes(body)
        manifest = handoff.collect(wd)
        outcome = await acceptance.verify(spec, wd)
        if outcome["tests"] < minimum:
            outcome["ok"] = False
            outcome["errors"]["tests"] = "不得减少已执行的自测"
        flow.emit(
            key, "node_check", revision=len(row["validation"]), owner="pm", **outcome
        )
        if outcome["ok"]:
            return "项目经理接管后隔离复验通过 " + "、".join(spec["_assigned"])
    raise ValueError("接管后复验仍未通过，未放行")


def retry_context(parent, prior, spec):
    note = prior.get("rescueNote")
    if not note:
        return {}
    wd = parent / str(prior["attempt"]) / "workspace"
    snapshot = read_files(
        wd,
        [
            f
            for f in spec["_assigned"]
            if f in note["manifest"] and handoff.regular(wd / f).st_size <= 24000
        ],
        note["manifest"],
    )
    return dict(
        reason=note["reason"],
        diagnostic=note["diagnostic"],
        minimum=note["minimum"],
        previous={k: v for k, v in snapshot.items() if len(v) <= 16000}
        if sum(map(len, snapshot.values())) <= 24000
        else {},
    )

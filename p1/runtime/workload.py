"""Validate PM-defined roles and file ownership, with no implicit model substitution."""

from pathlib import PurePosixPath
import math


def visible_page(plan):
    return str(plan.get("preflight", "")).strip().startswith(("iab:", "dsh:"))


def dsh_page(plan):
    return str(plan.get("preflight", "")).strip().startswith("dsh:")


def coordinated(plan):
    return any(n.get("mode") == "pm" for n in plan["nodes"])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(plan):
    from contribution import validate_files

    require(
        not {"economy", "balance"} & plan.keys(),
        "旧版固定分工已移除，请由项目经理按节点重新规划",
    )
    if "requirements" in plan:
        require(
            isinstance(plan["requirements"], str)
            and 0 < len(plan["requirements"].strip()) <= 10000,
            "共享需求限 10000 字",
        )
    if "minTests" in plan:
        n = plan["minTests"]
        require(
            type(n) is int
            and 1 <= n <= 10000
            and any(t.get("check") == "unittest" for t in plan["nodes"]),
            "最低测试数只用于 unittest，范围 1 至 10000",
        )
    team = coordinated(plan)
    if "newProject" in plan:
        require(type(plan["newProject"]) is bool, "newProject 必须为布尔标识")
    if "concerns" in plan:
        import judgment

        require(team, "有重大冲突的文件交付需由经理负责集成")
        judgment.validate(plan["concerns"])
    if "preflight" in plan:
        goal = plan["preflight"]
        require(
            team
            and isinstance(goal, str)
            and 0 < len(goal.strip())
            and len(goal) <= 1200,
            "请简述经理交付前验收目标",
        )
    if "browser" in plan:
        import browser_check

        require(
            team and any(n.get("mode") == "pm" for n in plan["nodes"]),
            "浏览器预验收需由经理集成",
        )
        browser_check.validate(plan["browser"])
    if "baseline" in plan:
        ref = plan["baseline"]
        require(
            team
            and not plan.get("reuse")
            and isinstance(ref, dict)
            and set(ref) == {"id", "files"}
            and isinstance(ref["id"], str)
            and len(ref["id"]) == 24
            and isinstance(ref["files"], list)
            and 0 < len(ref["files"]) <= 16,
            "引用版本无效，须为当前对话源码，不能与旧成果复用混用",
        )
        validate_files([dict(path=f, content="_") for f in ref["files"]])
    if "change" in plan:
        require(
            team
            and isinstance(plan["change"], str)
            and 0 < len(plan["change"].strip()) <= 1400,
            "变更内容无效",
        )
    require(
        "dispatch" not in plan or team and plan["dispatch"] in ("adaptive", "listed"),
        "调度选项无效",
    )
    if "budgetReason" in plan:
        reason = plan["budgetReason"]
        require(
            team
            and isinstance(reason, str)
            and 0 < len(reason.strip()) <= 160
            and reason.isprintable(),
            "预算理由无效",
        )
    if "targetCredits" in plan:
        v = plan["targetCredits"]
        require(
            team and type(v) in (int, float) and 0 < v <= 1e6 and math.isfinite(v),
            "需由项目经理集成，预算目标为正数",
        )
    names = []
    for n in plan["nodes"]:
        k = n["id"]
        mode = n.get("mode", "text")
        if "references" in n:
            refs = n["references"]
            require(
                team
                and mode == "codex"
                and isinstance(refs, list)
                and len(refs) <= 16
                and all(
                    isinstance(x, str)
                    and x in plan.get("baseline", {}).get("files", [])
                    for x in refs
                )
                and len(set(refs)) == len(refs),
                "节点引用必须是 baseline 的子集",
            )
        if "staticIds" in n:
            import re

            ids = n["staticIds"]
            require(
                team
                and mode == "codex"
                and isinstance(ids, list)
                and len(ids) <= 48
                and all(
                    isinstance(x, str) and re.fullmatch(r"[\w:-]{1,96}", x) for x in ids
                )
                and any(
                    f.lower().endswith((".html", ".htm"))
                    for f in n.get("files", [])
                    if isinstance(f, str)
                ),
                "静态 id 仅供 HTML 节点",
            )
        if "delivery" in n:
            require(
                team and mode == "codex" and n["delivery"] in ("workspace", "source"),
                "交付方式只适用于独立开发节点",
            )
            if n["delivery"] == "source":
                require(
                    not n["needs"]
                    and not n["required"]
                    and bool(plan.get("contract", "").strip()),
                    "直接交付源码需要公共契约、无前置依赖、无摘要验收词",
                )
        if not team:
            require(
                not {"files", "model", "effort", "fallback", "reason", "role"}
                & n.keys(),
                "指定角色与资源时请使用 pm 集成",
            )
            continue
        require(mode in ("pm", "codex"), "自主开发由代码节点和项目经理构成")
        for field, limit in (("role", 48), ("reason", 160)):
            v = n.get(field)
            require(
                isinstance(v, str)
                and v.strip()
                and len(v) <= limit
                and v.isprintable(),
                k + " 需要简短的角色和分工理由",
            )
        files = n.get("files")
        require(
            isinstance(files, list)
            and (
                1 <= len(files) <= 24
                or (not files and mode == "pm" and bool(n["needs"]))
            ),
            k + " 需要列出负责的文件",
        )
        if files:
            validate_files([dict(path=f, content="_") for f in files])
        names.extend(files)
        if mode == "pm":
            require(
                not {"model", "effort", "fallback"} & n.keys(),
                "项目经理由当前主会话执行，请勿覆盖型号和强度",
            )
        else:
            for field in ("model", "effort"):
                value = n.get(field)
                require(
                    isinstance(value, str) and value.strip() and len(value) < 80,
                    k + " 缺少型号或推理强度",
                )
            if "fallback" in n:
                alt = n["fallback"]
                require(
                    isinstance(alt, dict)
                    and set(alt) == {"model", "effort"}
                    and all(isinstance(v, str) and v.strip() for v in alt.values())
                    and any(alt[f] != n[f] for f in alt),
                    k + " 备选配置无效",
                )
    paths = {p.casefold() for p in names}
    require(
        len(paths) == len(names)
        and not any(
            str(parent) in paths for p in paths for parent in PurePosixPath(p).parents
        ),
        "文件重名、跨角色重复或文件与目录冲突",
    )


def preflight(plan):
    if plan.get("preflight"):
        return plan["preflight"]
    if any(
        n.get("mode") == "pm" and n.get("files") == [] and n.get("needs")
        for n in plan.get("nodes", [])
    ):
        return "经理核对合并候选与测试证据后验收。"
    return None


def weight(path):
    f = PurePosixPath(path.lower())
    if f.name == "project.md":
        return 170
    if f.name.startswith(("test_", "test.")) or f.stem.endswith(
        ("_test", ".test", ".spec")
    ):
        return 1650
    return {
        ".html": 2500,
        ".css": 850,
        ".md": 600,
        ".json": 400,
        ".py": 2100,
        ".ts": 1800,
        ".js": 1650,
        ".tsx": 2100,
    }.get(f.suffix, 1200)


def timing(state):
    if not state.get("plan") or not coordinated(state["plan"]):
        return
    pm = state["tasks"][state["final"]]
    submissions = pm.get("contributions") or []
    nodes = [t for k, t in state["tasks"].items() if k != state["final"]]
    if (
        not submissions
        or not nodes
        or not all(t.get("started") and t.get("finished") for t in nodes)
    ):
        return
    start = min(t["started"] for t in nodes)
    end = max(t["finished"] for t in nodes)
    submitted = submissions[0]["submitted"]
    return dict(
        pmSeconds=max(0, submitted - start) / 1000,
        workerSeconds=(end - start) / 1000,
        pmWait=max(0, end - submitted) / 1000,
        workerWait=max(0, submitted - end) / 1000,
        overlap=max(0, min(end, submitted) - start) / 1000,
    )


def files_error(state, folder, manifest):
    names = {f for n in state["plan"]["nodes"] for f in n.get("files", [])}
    absent = sorted(
        p for p in names if p not in manifest or not (folder / p).read_bytes().strip()
    )
    if absent:
        return "缺少完整交付文件，请在修订时补齐 " + "、".join(absent)
    if names and set(manifest) - names:
        return "存在分工之外的文件 " + "、".join(sorted(set(manifest) - names))


class OutputError(ValueError):
    """Only a verified output problem may trigger a single pre-authorized retry."""


def verify_output(node, wd, files, assets):
    inherited = {path: h for _, manifest in assets for path, h in manifest.items()}
    if any(files.get(path) != h for path, h in inherited.items()):
        raise ValueError("不能覆盖前置节点的文件")
    own = set(node["files"])
    if set(files) - inherited.keys() != own or any(
        not (wd / f).read_bytes().strip() for f in own
    ):
        raise OutputError("须交付完整且非空的指定文件 " + "、".join(node["files"]))

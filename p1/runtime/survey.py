"""Explicit, bounded source selection. Only the host establishes the root."""

import ast
import hashlib
import json
import os
import re
from pathlib import Path
from contextvars import ContextVar
import handoff
import development
import experience

THREAD = ContextVar("project_thread", default=None)
EXT = {
    ".py",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
    ".go",
    ".rs",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".html",
    ".css",
    ".md",
    ".vue",
    ".sql",
}


def root():
    import monitor

    if not THREAD.get():
        raise ValueError("需在项目对话中选择源码")
    value = os.environ.get("TASKFLOW_PROJECT_ROOT")
    if not value:
        path = monitor.locate(THREAD.get().lower())
        if path:
            with path.open("rb") as f:
                value = json.loads(f.readline(2000000)).get("payload", {}).get("cwd")
    if not value or not Path(value).is_absolute():
        raise ValueError("没有宿主绑定的项目目录")
    base = Path(value).resolve(strict=True)
    if base == Path(base.anchor) or base == Path.home().resolve():
        raise ValueError("请选择具体的项目目录")
    handoff.regular(base, True)
    return base


def scan(files):
    facts = {}
    modules = {Path(f).stem: f for f in files}
    for name, src in files.items():
        imports = set()
        n = 0
        tests = 0
        parsed = None
        if name.casefold().endswith(".py"):
            try:
                tree = ast.parse(src)
                parsed = True
                for item in ast.walk(tree):
                    if isinstance(item, ast.Import):
                        imports.update(x.name for x in item.names)
                    if isinstance(item, ast.ImportFrom):
                        imports.add(item.module or "")
                        imports.update(x.name for x in item.names)
                    if isinstance(
                        item,
                        (
                            ast.If,
                            ast.IfExp,
                            ast.For,
                            ast.While,
                            ast.Try,
                            ast.Match,
                            ast.comprehension,
                            ast.BoolOp,
                        ),
                    ):
                        n += 1
                    if isinstance(
                        item, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ) and item.name.startswith("test_"):
                        tests += 1
            except (SyntaxError, ValueError, RecursionError):
                parsed = False
        else:
            imports.update(
                Path(x).stem
                for x in re.findall(
                    r"""(?:from\s+|require\(|import\s+)['"]([\w./-]+)['"]""", src
                )
            )
        deps = sorted(
            {
                modules[m.rsplit(".", 1)[-1]]
                for m in imports
                if m.rsplit(".", 1)[-1] in modules
            }
            - {name}
        )
        facts[name] = dict(
            lines=len(src.splitlines()),
            size=len(src.encode()),
            branches=n,
            tests=tests,
            parsed=parsed,
            uses=deps,
            kind=experience.kind(name),
        )
    return facts


def digest(scope, files):
    return hashlib.sha256(
        json.dumps([scope, files], sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:24]


def capture(names, scope, *, bound=False):
    from contribution import validate_files

    if not scope or not isinstance(names, list) or not 1 <= len(names) <= 16:
        raise ValueError("请选择 1 至 16 个相对源码文件")
    validate_files([dict(path=f, content="x") for f in names])
    base = root()
    data = {}
    remaining = 192000 if bound else 48000
    for name in names:
        file = base / name
        if file.suffix.lower() not in EXT or development.sensitive_path(name):
            raise ValueError("仅限非敏感项目源码")
        for parent in file.relative_to(base).parents:
            handoff.regular(base / parent, True)
        if (
            not file.resolve(strict=True).is_relative_to(base)
            or handoff.regular(file).st_size > remaining
        ):
            raise ValueError(
                "引用超出项目或容量。仅返回部分正文用 read 子集，全文限48KB，绑定限192KB"
            )
        raw = file.read_bytes()
        remaining -= len(raw)
        if remaining < 0 or b"\x00" in raw or development.sensitive_value(name, raw):
            raise ValueError("包含疑似私密值或非文本，请先脱敏")
        data[name] = raw.decode("utf-8-sig")
    return dict(
        baseline=dict(files=names, id=digest(scope, data)),
        facts=scan(data),
        source=data,
    )


def attach(plan, scope):
    ref = plan.get("baseline")
    if ref is None:
        return None
    snap = capture(ref["files"], scope, bound=True)
    if ref != snap["baseline"]:
        raise ValueError("引用版本不匹配，请在本会话重新读取")
    return snap


def reference(folder, plan, names=None):
    if not plan.get("baseline"):
        return {}
    data = json.loads((folder / "reference.json").read_bytes())
    if digest(folder.parent.parent.name, data) != plan["baseline"]["id"]:
        raise ValueError("源码副本有变化")
    return data if names is None else {k: data[k] for k in names}


def penalty(part, facts):
    return sum(
        min(
            120,
            v["lines"] * 0.065 + v["branches"] * 0.45 + 12 * (v["parsed"] is False),
        )
        for k, v in facts.items()
        if k in part
    )


def decision(files, choices, book, primary, records, facts):
    import planning
    import pricing

    if not pricing.rate(primary, book).get("credits"):
        return None
    pm = planning.predict(files, primary, "host", "pm", book, records)

    soloRisk = planning.success_cost(pm["credits"], [pm])
    single = round(pm["seconds"] + penalty(files, facts), 1)
    result = []
    for choice in choices:
        roles = choice["roles"]
        owner = {f: i for i, r in enumerate(roles) for f in r["files"]}
        edges = sum(
            owner[a] != owner[b]
            for a, row in facts.items()
            for b in row["uses"]
            if a in owner and b in owner
        )
        cost = planning.overhead(roles, records, book, primary, edges)
        eta = (
            max(r["seconds"] + penalty(r["files"], facts) for r in roles)
            + cost["seconds"]
        )
        # Coordination is heuristic. Source tokens are excluded until a plan is chosen.
        import economy

        added = sum(
            economy.estimate(
                (sum(f.get("size", 0) for f in facts.values()) // 3, 0, 0),
                pricing.rate(role["model"], book),
            )
            for role in roles[1:]
        )
        delta = choice["credits"] + cost["credits"] + added - pm["credits"]
        risk = planning.success_cost(pm["credits"] + delta, roles)
        result.append(
            dict(
                goal=choice["goal"],
                successCost=risk,
                riskAdjustedDelta=round(delta + risk["extra"] - soloRisk["extra"], 3),
                cross=edges,
                coordination=cost,
                secondsSaved=round(single - eta, 1),
                creditsAdded=round(delta, 3),
            )
        )
    best = max(
        result,
        key=lambda r: r["secondsSaved"] - 6 * r["riskAdjustedDelta"],
        default=None,
    )
    strategy = (
        "inspect"
        if any(r["parsed"] is False for r in facts.values())
        else "solo"
        if not best or best["secondsSaved"] <= max(3, 6 * best["riskAdjustedDelta"])
        else best["goal"]
    )
    return dict(
        advice=strategy,
        managerOnly=dict(
            seconds=single, credits=round(pm["credits"], 3), successCost=soloRisk
        ),
        alternatives=result,
    )

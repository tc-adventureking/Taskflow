"""A PM-authored short plan. Compile into the same validated graph and approval rules."""

from manager import obj, PLAN, TEXT, array
from workload import require
import secrets
import copy
import time
import threading

_drafts = {}
_guard = threading.Lock()


def remember(scope, proposal, result):
    if (
        scope
        and not result.get("ok")
        and str(result.get("error", "")).startswith("预算预检")
    ):
        with _guard:
            now = time.monotonic()
            for key, (_, expires, _) in list(_drafts.items()):
                if expires <= now:
                    del _drafts[key]
            if len(_drafts) >= 32:
                _drafts.pop(next(iter(_drafts)))
            ticket = secrets.token_hex(12)
            _drafts[ticket] = (scope, now + 300, copy.deepcopy(proposal))
        result.update(
            draft=ticket,
            next="原计划仍合适时，5 分钟内只用 taskflow_pm_start(draft,budgetReason)，不必重写。也可重新规划。",
        )
    return result


def resume(scope, args):
    require(
        set(args) == {"draft", "budgetReason"}
        and isinstance(args["draft"], str)
        and isinstance(args["budgetReason"], str)
        and 0 < len(args["budgetReason"].strip()) <= 160,
        "仅传 draft 和预算理由",
    )
    with _guard:
        item = _drafts.get(args["draft"])
        require(
            scope and item and item[0] == scope and item[1] > time.monotonic(),
            "计划已失效，请重新读取",
        )
        del _drafts[args["draft"]]
    proposal = item[2]
    proposal["plan"]["budgetReason"] = args["budgetReason"]
    return proposal


PART = obj(role=TEXT, task=TEXT, files=array(TEXT), model=TEXT, effort=TEXT)
PART["properties"]["references"] = PLAN["properties"]["nodes"]["items"]["properties"][
    "references"
]
PART["properties"]["staticIds"] = PLAN["properties"]["nodes"]["items"]["properties"][
    "staticIds"
]
PART["properties"]["fallback"] = PLAN["properties"]["nodes"]["items"]["properties"][
    "fallback"
]
PART["properties"]["delivery"] = dict(type="string", enum=["source", "workspace"])
FIELDS = obj(
    name=TEXT,
    reason=TEXT,
    own=array(TEXT),
    tests=dict(type="integer", minimum=0, maximum=10000),
)
FIELDS["properties"].update(
    branches=dict(type="array", items=PART, maxItems=4), contract=TEXT
)
for key in (
    "baseline",
    "budgetReason",
    "targetCredits",
    "pageTitle",
    "requirements",
    "browser",
    "preflight",
    "concerns",
    "newProject",
):
    FIELDS["properties"][key] = PLAN["properties"][key]

FIELDS["properties"]["after"] = obj(seq=dict(type="integer"), expected=TEXT, base=TEXT)
START = dict(
    name="taskflow_pm_start",
    title="项目经理 · 快速开工",
    description="明确交付文件时使用。新版本传 context.after，仅用户明确指定预算时传 targetCredits。reason 写简短理由，并行开发默认 own=[]，节点承担调查、开发与测试，经理仅规划和验收；独立交付时 own 列经理文件，tests 是 unittest 最低数，0 不运行 unittest。可选 preflight 用宿主工具验收候选，页面优先 iab: 加目标，经理在 Codex 内置可见浏览器实测。可选 branches 并发独立节点，节点看不到原对话，共享验收原文放 requirements，模块接口放 contract，型号档位按 context.models。已有源码传 baseline 或直接用 inspect 一次绑定开工。own 为空用 taskflow_delivery(park=true)，否则 pm_commit。预览、人工验收和复杂依赖走 pm_propose。",
    inputSchema=dict(
        type="object",
        additionalProperties=False,
        properties=dict(
            **FIELDS["properties"],
            draft=TEXT,
            inspect=dict(
                type="array",
                items=TEXT,
                minItems=1,
                maxItems=16,
                description="已明确授权且无需先读正文时，一次绑定已有文件并开工。不与 baseline 同传。",
            ),
        ),
        required=[],
    ),
    annotations=dict(readOnlyHint=False, destructiveHint=False, openWorldHint=False),
)


def expand(data):
    """Fresh thread only. Reject unknown fields, including review/preview or overrides."""
    require(
        isinstance(data, dict)
        and set(FIELDS["required"]) <= data.keys() <= FIELDS["properties"].keys(),
        "开工参数不符，复杂计划请用 pm_propose",
    )
    name, why, tests = data["name"], data["reason"], data["tests"]
    require(
        isinstance(name, str)
        and isinstance(why, str)
        and type(tests) is int
        and 0 <= tests <= 10000,
        "名称、理由或测试数无效",
    )
    branches = data.get("branches", [])
    require(isinstance(branches, list) and len(branches) <= 4, "最多四个独立分支")
    nodes = []
    for i, b in enumerate(branches, 1):
        require(
            isinstance(b, dict)
            and set(PART["required"]) <= b.keys() <= PART["properties"].keys(),
            "独立节点字段无效",
        )
        nodes.append(
            dict(
                **b,
                id=f"T{i}",
                title=b["role"],
                mode="codex",
                reason=why,
                required=[],
                review=False,
                needs=[],
            )
        )
    nodes.append(
        dict(
            id=f"T{len(nodes) + 1}",
            title=name[:48],
            task=name,
            mode="pm",
            role="项目经理",
            reason=why,
            files=data["own"],
            check="unittest" if tests else "files",
            required=[],
            review=False,
            needs=[n["id"] for n in nodes],
        )
    )
    plan = dict(name=name, limit=max(1, len(branches)), nodes=nodes)
    if tests:
        plan["minTests"] = tests
    for key in (
        "contract",
        "baseline",
        "budgetReason",
        "targetCredits",
        "pageTitle",
        "browser",
        "preflight",
        "concerns",
        "newProject",
        "requirements",
    ):
        if key in data:
            plan[key] = data[key]
    if branches and data["own"] == []:
        plan.setdefault("preflight", "经理核对合并候选与测试证据后验收。")
    after = data.get("after")
    if "after" in data:
        require(
            isinstance(after, dict)
            and set(after) == {"seq", "base", "expected"}
            and type(after["seq"]) is int
            and all(
                isinstance(after[k], str) and after[k] for k in ("base", "expected")
            ),
            "原样传 after",
        )
    return dict(
        op="pm_propose",
        **(after or dict(seq=0, expected=None, base=None)),
        goal=name,
        reply=why,
        memory=name,
        plan=plan,
    )


def compact(data):
    """Keep the identifiers needed for edits, never replay previous source or logs."""
    if data.get("proposal"):
        return data
    view = {
        k: data[k]
        for k in (
            "seq",
            "base",
            "current",
            "budgetLive",
            "split",
            "project",
            "models",
            "concerns",
        )
        if k in data
    }
    current = data.get("current")
    if current:
        view["memory"] = data.get("memory", "")[:500]
        view["current"] = {k: current[k] for k in ("id", "status")}
        view["current"]["tasks"] = {
            k: {f: t[f] for f in ("status", "attempt", "error", "tokens") if f in t}
            for k, t in current["tasks"].items()
        }
        if current["status"] in ("delivered", "failed", "cancelled"):
            view["after"] = dict(
                seq=data["seq"], expected=current["id"], base=data["base"]
            )
        else:
            view["current"]["plan"] = current["plan"]
    elif data.get("seq"):
        view["memory"] = data.get("memory", "")
    decision = data.get("decision")
    if decision:
        view["decision"] = {k: decision[k] for k in ("advice", "managerOnly")}
        recommended = next(
            (x for x in decision["alternatives"] if x["goal"] == decision["advice"]),
            None,
        )
        if not recommended and decision["alternatives"]:
            view["decision"]["bestSplit"] = max(
                decision["alternatives"],
                key=lambda x: x["secondsSaved"],
            )
        if recommended:
            view["decision"]["timing"] = recommended
            view["decision"]["roles"] = next(
                (
                    c["roles"]
                    for c in data["choices"]
                    if c["goal"] == recommended["goal"]
                ),
                [],
            )
    return view


def context_view(data):
    """No unsolicited transcript or source excerpts. Explicit reads stay scoped."""
    data.pop("recent", None)
    current = data.get("current")
    if current:
        current.pop("estimate", None)
        for row in current.get("tasks", {}).values():
            row.pop("output_excerpt", None)
            if row.get("error"):
                row["error"] = "节点失败，详情可按节点查阅"
        if "plan" in current:
            plan = current["plan"]
            current["plan"] = {
                "name": plan["name"],
                "nodes": [
                    {
                        k: n[k]
                        for k in ("id", "mode", "delivery", "files", "needs")
                        if k in n
                    }
                    for n in plan["nodes"]
                ],
            }
    return data


def receipt(data):
    from result_view import compact_result, safe_detail

    if data.get("status") == "delivered" and data.get("integration"):
        for field in ("run", "version", "final", "file", "workspaces"):
            if field not in data:
                raise KeyError(field)
    view = compact_result(data)
    if "tasks" in data:
        view["tasks"] = {
            k: {"status": v.get("status")} for k, v in data["tasks"].items()
        }
    if "workspaces" in data:
        view["workspaces"] = data["workspaces"]
    if (
        data.get("content")
        and not data.get("integration")
        and not data.get("workspaces")
    ):
        view["content"] = data["content"][:500]
    if isinstance(data.get("diagnostic"), str):
        view["diagnostic"] = safe_detail(data["diagnostic"])
    if (data.get("diagnostic") or {}) and isinstance(data["diagnostic"], dict):
        if str(data["diagnostic"].get("summary", "")).startswith("验收环境不可用"):
            view["diagnostic"]["summary"] = "验收环境不可用，未验证。"
    for key in (
        "budgetLive",
        "budget",
        "after",
        "canUpgrade",
        "missing",
        "repairsLeft",
        "attempt",
        "effort",
        "model",
        "unified",
    ):
        if key in data:
            view[key] = data[key]
    if data.get("status") == "needs_recovery":
        view.pop("task", None)
    if data.get("workspaces") and data.get("final") in data["workspaces"]:
        view["workspace"] = data["workspaces"][data["final"]]
    if (data.get("candidate") or {}).get("visibleBrowser"):
        view["candidate"]["visibleBrowser"] = data["candidate"]["visibleBrowser"]
    host = (data.get("integration") or {}).get("host")
    if host:
        view.setdefault("integration", {})["host"] = {
            k: host[k]
            for k in (
                "action",
                "digest",
                "artifactSha256",
                "resolutions",
                "iabObservation",
                "dshObservation",
            )
            if k in host
        }
    if data.get("error") or data.get("status") == "failed":
        view["error"] = "执行未通过，请按失败节点查阅证据"
        view["failed"] = [k for k, t in data.get("tasks", {}).items() if t.get("error")]
    return view

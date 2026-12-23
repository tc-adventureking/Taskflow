"""Private run observations for Taskflow. Store category counters, never prompts or paths."""

from pathlib import Path
import json
import cost_profile
from statistics import median

SEED = Path(__file__).with_name("experience.json")
KINDS = {"test", "page", "code", "doc", "status", "style", "other"}


def kind(file):
    p = Path(file.lower())
    if p.name == "project.md":
        return "status"
    if p.name.startswith(("test_", "test.")) or p.stem.endswith(
        ("_test", ".test", ".spec")
    ):
        return "test"
    if p.suffix in (".html", ".htm", ".tsx", ".jsx", ".vue"):
        return "page"
    if p.suffix in (".md", ".txt", ".rst"):
        return "doc"
    if p.suffix in (".css", ".scss"):
        return "style"
    return (
        "code"
        if p.suffix in (".py", ".js", ".ts", ".rs", ".go", ".java", ".cpp", ".cs", ".c")
        else "other"
    )


def signature(files):
    return sorted(map(kind, files))


def valid(x):
    return (
        isinstance(x, dict)
        and x.get("mode") in ("workspace", "source", "pm")
        and type(x.get("ok")) is bool
        and all(
            type(x.get(f, 0)) in (int, float) and 0 <= x.get(f, 0) <= 7200
            for f in ("branches", "repairSeconds", "integrationSeconds")
        )
        and isinstance(x.get("model"), str)
        and isinstance(x.get("effort"), str)
        and isinstance(x.get("kinds"), list)
        and 0 < len(x["kinds"]) <= 24
        and all(isinstance(k, str) and k in KINDS for k in x["kinds"])
        and type(x.get("seconds")) in (int, float)
        and 0 < x["seconds"] < 7200
        and (
            x.get("tokens") is None
            or isinstance(x["tokens"], list)
            and len(x["tokens"]) == 3
            and all(type(i) is int and 0 <= i < 100000000 for i in x["tokens"])
        )
    )


def rows(state):
    if state.get("status") not in ("delivered", "failed") or not state.get("estimate"):
        return []
    if any(
        e["kind"] in ("pause", "review", "suspended", "reused", "revised")
        for e in state.get("events", [])
    ):
        return []
    tasks = state["tasks"]
    pm = tasks[state["final"]]
    integrate_only = any(
        n["id"] == state["final"] and n.get("files") == [] and n.get("needs")
        for n in state["plan"]["nodes"]
    )
    checks = [e for e in state.get("events", []) if e["kind"] == "integration"]
    first = (
        not any(state.get("previous", {}).values())
        and len(pm.get("contributions", [])) == (0 if integrate_only else 1)
        and (
            not integrate_only
            or (
                len(checks) == 1
                and checks[0].get("ok") is True
                and checks[0].get("revision", 0) == 0
            )
        )
    )
    ok = (
        state["status"] == "delivered"
        and first
        and not any(
            t.get("recoveries") or any(not v.get("ok") for v in t.get("validation", []))
            for t in tasks.values()
        )
    )
    result = []
    for n in state["plan"]["nodes"]:
        k = n["id"]
        t = tasks[k]
        if not n.get("files") or t.get("reused"):
            continue
        if n["mode"] == "pm":
            if not pm.get("contributions"):
                continue
            starts = [
                a["started"] for a in tasks.values() if a.get("started") and a is not pm
            ]
            if not starts:
                continue
            seconds = (pm["contributions"][0]["submitted"] - min(starts)) / 1000
            integration = [
                e["at"]
                for e in state.get("events", [])
                if e["kind"] == "integration" and "at" in e
            ]
            branches = len(starts)
            spans = {}
            if integration:
                spans = dict(
                    branches=branches,
                    repairSeconds=round((integration[-1] - integration[0]) / 1000, 3),
                    integrationSeconds=max(
                        0,
                        (
                            integration[0]
                            - max(
                                [pm["contributions"][0]["submitted"]]
                                + [
                                    t.get("finished") or 0
                                    for key, t in tasks.items()
                                    if key != state["final"]
                                ]
                            )
                        )
                        / 1000,
                    ),
                )
            # A manager's generating duration is known without extrapolating missing spend.
            result.append(
                dict(
                    mode="pm",
                    **spans,
                    model=state["estimate"]["primary"],
                    effort="host",
                    seconds=seconds,
                    kinds=signature(n["files"]),
                    tokens=None,
                    ok=ok,
                )
            )
            continue
        for a in [*state.get("previous", {}).get(k, []), t]:
            m = a.get("meter")
            if (
                not m
                or not a.get("started")
                or not a.get("model")
                or not a.get("effort")
            ):
                continue
            end = a.get("finished") or state.get("finished")
            if not end:
                continue
            result.append(
                dict(
                    mode=n.get("delivery", "workspace"),
                    model=a["model"],
                    effort=a["effort"],
                    seconds=(end - a["started"]) / 1000,
                    kinds=signature(n["files"]),
                    tokens=[m["input"] + m.get("written", 0), m["cached"], m["output"]],
                    **cost_profile.observe(
                        m, a.get("requestCount"), a.get("contextBytes")
                    ),
                    ok=ok and a.get("status") == "done",
                )
            )
    return [r for r in result if valid(r)]


def persist(folder, state):
    # One replaceable, bounded record per run. A failure here never invalidates a verified delivery.
    from engine import save

    try:
        data = rows(state)
        if data:
            save(folder / "experience.json", data)
    except (ValueError, OSError, KeyError, TypeError):
        return


def load(runs=None):
    sources = [SEED]
    if runs:
        sources.extend(sorted(runs.glob("*/experience.json"), reverse=True)[:96])
    data = []
    for p in sources:
        try:
            if (
                p.is_symlink()
                or p.parent.is_symlink()
                or p.is_junction()
                or p.parent.is_junction()
                or p.stat().st_size > 128000
            ):
                continue
            values = json.loads(p.read_bytes())
            if not isinstance(values, list):
                continue
            data.extend(x for x in values[:96] if valid(x))
        except (ValueError, TypeError, OSError, KeyError):
            continue
    return data


def profile(records, files, model, effort, mode):
    sig = signature(files)
    exact = [
        r
        for r in records
        if r["model"] == model
        and r["mode"] == mode
        and r["kinds"] == sig
        and (mode == "pm" or r["effort"] == effort)
    ]
    success = [r for r in exact if r["ok"]]
    tokens = [r["tokens"] for r in success if r.get("tokens")]
    return dict(
        count=len(exact),
        passed=len(success),
        seconds=round(median(x["seconds"] for x in success), 3) if success else None,
        tokens=[median(x[j] for x in tokens) for j in range(3)] if tokens else None,
    )

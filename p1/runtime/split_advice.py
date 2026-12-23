"""Pure advice for choosing a solo or split Taskflow plan."""

from math import isfinite


def _number(value, default=0.0):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if isfinite(result) else default


def _groups(choice):
    roles = choice.get("roles", ()) if isinstance(choice, dict) else ()
    if not isinstance(roles, (list, tuple)) or len(roles) < 2:
        return None
    groups = []
    for role in roles:
        if not isinstance(role, dict):
            return None
        files = role.get("files", ())
        if not isinstance(files, (list, tuple)):
            return None
        groups.append(set(files))
    return roles, groups


def _dependency_path(roles, groups, facts):
    """Return (critical role seconds, cross-group edge count), or None on a cycle."""
    owner = {}
    for index, group in enumerate(groups):
        for name in group:
            owner[name] = index
    edges = [set() for _ in roles]
    cross = 0
    if isinstance(facts, dict):
        for name, row in facts.items():
            source = owner.get(name)
            if source is None or not isinstance(row, dict):
                continue
            uses = row.get("uses", ())
            if not isinstance(uses, (list, tuple, set)):
                continue
            for dependency in uses:
                target = owner.get(dependency)
                if (
                    target is not None
                    and target != source
                    and target not in edges[source]
                ):
                    edges[source].add(target)
                    cross += 1

    state = [0] * len(roles)
    memo = [0.0] * len(roles)
    durations = [_number(role.get("seconds")) for role in roles]

    def longest(node):
        if state[node] == 1:
            raise ValueError("cycle")
        if state[node] == 2:
            return memo[node]
        state[node] = 1
        tail = max((longest(dep) for dep in edges[node]), default=0.0)
        memo[node] = durations[node] + tail
        state[node] = 2
        return memo[node]

    try:
        critical = max((longest(i) for i in range(len(roles))), default=0.0)
    except ValueError:
        return None
    return critical, cross


def recommend(decision, choices, facts, *, needs_workspace=False, remaining=None):
    """Compare end-to-end duration and observed quality, never projected spend."""
    solo = decision["managerOnly"]["seconds"]
    best = dict(
        strategy="solo",
        workers=0,
        criticalSeconds=solo,
        soloSeconds=solo,
        reason="没有可确认的并行节时收益",
    )
    if remaining is not None and remaining <= 0:
        best["reason"] = "已达到指定预算"
        return best
    scores = {r["goal"]: r for r in decision["alternatives"]}
    best_score = solo - 3
    for choice in choices:
        entry = scores.get(choice["goal"])
        split = _groups(choice)
        if not split:
            continue
        roles, groups = split
        if needs_workspace and any(
            r.get("delivery", r.get("mode")) != "workspace" for r in roles[1:]
        ):
            continue
        path = _dependency_path(roles, groups, facts)
        if not path:
            continue
        peak = max(_number(r.get("seconds")) for r in roles)
        extra = max(0, solo - (entry or {}).get("secondsSaved", solo - peak) - peak)
        critical = path[0] + extra
        risk = max(
            ((r.get("samples", 0) - r.get("passed", 0)) / (r.get("samples", 0) + 2))
            for r in roles
        )
        score = critical * (1 + risk)
        if score < best_score:
            best_score = score
            best = dict(
                strategy=choice["goal"],
                workers=len(roles) - 1,
                criticalSeconds=round(critical, 1),
                soloSeconds=solo,
                reason="已计角色依赖、协调时间和历史首检质量",
            )
    return best

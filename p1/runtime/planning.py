"""Advisory quotes and dependency-aware list scheduling. No implicit model changes."""

from functools import lru_cache
from itertools import product
from statistics import median
import experience
import pricing
import workload

EFFORT = dict(low=1, medium=1.18, high=1.45, xhigh=1.75, max=2, ultra=2.5)


def predict(files, model, effort, mode, book, records):
    from economy import estimate

    p = experience.profile(records, files, model, effort, mode)
    units = sum(map(workload.weight, files))
    factor = EFFORT.get(effort, 1)
    if mode == "pm":
        usage = (13444, 104920, units + 1100)
        seconds = 8 + units / 57
    elif mode == "source":
        usage = (14000, 0, round((units + 160) * factor))
        seconds = 8 + usage[-1] / 39
    else:
        usage = (17570, 61165, round((units + 300) * factor))
        seconds = 24 + usage[-1] / 36
    return dict(
        seconds=round(p["seconds"] or seconds, 1),
        samples=p["count"],
        passed=p["passed"],
        credits=estimate(p["tokens"] or usage, pricing.rate(model, book)),
        measured=bool(p["tokens"]),
    )


def partitions(ranked, workers):
    count = workers + 1
    if len(ranked) <= 6:
        for assignment in product(range(count), repeat=len(ranked)):
            if len(set(assignment)) != count:
                continue
            yield [
                [f for f, j in zip(ranked, assignment) if i == j] for i in range(count)
            ]
        return
    # Bound the search for large manifests.
    for offset in range(len(ranked)):
        ordered = ranked[offset:] + ranked[:offset]
        groups = [[f] for f in ordered[:count]]
        for f in ordered[count:]:
            i = min(
                range(count),
                key=lambda i: sum(map(workload.weight, groups[i]))
                / (57 if i == 0 else 39),
            )
            groups[i].append(f)
        yield groups


def success_cost(total, roles):
    """Stress estimate for reaching first clean integration, never an external pass rate.
    Use the weakest observed role rather than multiplying correlated run-level outcomes.
    Shrink a small sample with two clean observations. Unknown remains unpriced.
    """
    observed = [r for r in roles if r.get("samples", 0)]
    if not observed:
        return dict(credits=None, samples=0, extra=0)
    risk = max(observed, key=lambda r: (r["samples"] - r["passed"]) / (r["passed"] + 2))
    extra = total * (risk["samples"] - risk["passed"]) / (risk["passed"] + 2)
    return dict(
        credits=round(total + extra, 4),
        extra=round(extra, 4),
        samples=risk["samples"],
        passed=risk["passed"],
    )


def compare(files, models, book, primary, records):
    """Try independent file partitions only. Dependencies are decided by the PM."""
    from contribution import validate_files

    if not isinstance(files, list) or len(files) > 24:
        raise ValueError("请提供 1 至 24 个文件名")
    validate_files([dict(path=f, content="_") for f in files])
    if len(files) < 2 or not models or not pricing.rate(primary, book).get("credits"):
        return []
    options = []
    for m, row in models.items():
        if not row["efforts"]:
            continue
        e = min(row["efforts"], key=EFFORT.get)
        history = [
            x
            for x in records
            if x["mode"] != "pm" and x["model"] == m and x["effort"] == e
        ]
        options.append(
            (m, e, sum(r["ok"] for r in history), pricing.rate(m, book)["credits"][2])
        )
    if not options:
        return []
    # For untried configurations avoid claiming a speed advantage based on price.
    tried = min(options, key=lambda v: (-v[2], v[3]))
    cheapest = min(options, key=lambda v: v[3])
    ranked = sorted(files, key=workload.weight, reverse=True)

    @lru_cache(None)
    def part(group, m, e, mode):
        prediction = predict(group, m, e, mode, book, records)
        return dict(
            files=list(group),
            model=m,
            effort=e,
            delivery=mode,
            seconds=prediction["seconds"],
            credits=round(prediction["credits"], 3),
            samples=prediction["samples"],
            passed=prediction["passed"],
        )

    result = []
    for goal, option, workers, mode in [
        ("均衡", tried, 1, "source"),
        ("低价", cheapest, 1, "source"),
        ("缩短最长分支", tried, 2, "source"),
        ("独立自测", tried, 1, "workspace"),
    ]:
        if len(files) <= workers:
            continue
        m, e, _, _ = option
        candidates = []
        for groups in partitions(ranked, workers):
            roles = [part(tuple(groups[0]), primary, "host", "pm")] + [
                part(tuple(g), m, e, mode) for g in groups[1:]
            ]
            peak = max(x["seconds"] for x in roles)
            credits = round(sum(x["credits"] for x in roles), 3)
            gap = round(peak - min(x["seconds"] for x in roles), 1)
            candidates.append(
                dict(
                    goal=goal,
                    credits=credits,
                    peak=peak,
                    gap=gap,
                    roles=roles,
                    successCost=success_cost(credits, roles),
                )
            )

        def score(c):
            risk = sum(
                5 if not x["samples"] else 12 * (1 - x["passed"] / x["samples"])
                for x in c["roles"]
            )
            adjusted = c["credits"] + c["successCost"]["extra"]
            if goal == "独立自测":
                return c["peak"] + adjusted * 5 + risk * 2
            if goal == "低价":
                return adjusted + c["peak"] * 0.014
            if goal == "缩短最长分支":
                return c["peak"]
            return c["peak"] + c["gap"] * 0.25 + adjusted * 5 + risk

        chosen = min(candidates, key=score)
        if not any(x["roles"] == chosen["roles"] for x in result):
            result.append(chosen)
    return result


def order(nodes, seconds, listed=False):
    children = {k: [] for k in nodes}
    for k, n in nodes.items():
        for dep in n["needs"]:
            if dep in children:
                children[dep].append(k)

    @lru_cache(None)
    def tail(k):
        return seconds[k] + max((tail(c) for c in children[k]), default=0)

    return list(nodes) if listed else sorted(nodes, key=tail, reverse=True)


def schedule(plan, rows):
    workers = {n["id"]: n for n in plan["nodes"] if n["mode"] != "pm"}
    pm = next(n["id"] for n in plan["nodes"] if n["mode"] == "pm")
    durations = {k: r["seconds"] for k, r in rows.items()}
    queue = order(workers, durations, plan.get("dispatch") == "listed")
    clock = 0
    ends = {}
    active = {}
    while queue or active:
        for k in list(queue):
            if len(active) >= plan["limit"]:
                break
            if all(x in ends for x in workers[k]["needs"]):
                active[k] = clock + durations[k]
                queue.remove(k)
        if not active:
            raise ValueError("依赖不可调度")
        clock = min(active.values())
        for k in list(active):
            if active[k] <= clock:
                ends[k] = active.pop(k)
    return dict(
        pmSeconds=durations[pm],
        workerSeconds=round(clock, 1),
        pmWait=round(max(0, clock - durations[pm]), 1),
        peak=round(max(clock, durations[pm]), 1),
        order=list(ends),
        dispatch=plan.get("dispatch", "adaptive"),
    )


def dispatch(state, now):
    tasks = state["tasks"]
    ready = [k for k, t in tasks.items() if t["status"] == "ready"]
    rows = (state.get("estimate") or {}).get("perNode")
    if not rows or not all(rows.get(k, {}).get("seconds") for k in tasks):
        return ready
    nodes = {n["id"]: n for n in state["plan"]["nodes"] if n["mode"] != "pm"}
    shifts = {}

    def family(k):
        n = nodes[k]
        return n["model"], n["effort"], n.get("delivery", "workspace")

    for k in nodes:
        t = tasks[k]
        if (
            t["status"] not in ("running", "done")
            or t.get("reused")
            or not t.get("started")
            or t.get("escalated")
        ):
            continue
        ratio = ((t.get("finished") or now) - t["started"]) / 1000 / rows[k]["seconds"]
        if t["status"] == "running":
            if ratio < 1.25:
                continue
            t.setdefault("slowAt", now)
        shifts.setdefault(family(k), []).append(min(3, max(0.5, ratio)))
    if state["plan"].get("dispatch") == "listed" or len(ready) < 2:
        return ready
    seconds = {
        k: rows[k]["seconds"] * median(shifts.get(family(k), [1])) for k in nodes
    }
    ranked = order(nodes, seconds)
    return sorted(ready, key=lambda k: ranked.index(k) if k in nodes else len(nodes))


def overhead(roles, records, book, primary, edges=0):
    """Advisory estimate. Smooth sparse observations, never change the PM's choice."""
    from economy import estimate

    count = len(roles) - 1
    if count < 1:
        return dict(seconds=0, credits=0, samples=0, repair=0)
    seen = [
        r
        for r in records
        if r["mode"] == "pm"
        and r.get("branches") == count
        and "repairSeconds" in r
        and "integrationSeconds" in r
    ]
    # Bounded category-level observations, including unsuccessful first integrations.
    prior = 4 * count + 5 * edges
    n = len(seen)
    repair = (2 * prior + sum(min(180, r["repairSeconds"]) for r in seen)) / (2 + n)
    testing = (2 * 6 + sum(min(60, r["integrationSeconds"]) for r in seen)) / (2 + n)
    # PM revisits the cached brief, reads diagnostics, and emits scoped edits.
    credits = estimate(
        (
            round(220 * count + 30 * repair),
            round(6800 + 260 * repair),
            round(80 * count + 14 * repair),
        ),
        pricing.rate(primary, book),
    )
    return dict(
        seconds=round(6 + count * 3 + testing + repair + 4 * edges, 1),
        credits=credits,
        samples=n,
        repair=round(repair, 1),
    )

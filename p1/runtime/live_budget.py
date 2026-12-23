"""Pure, live budget accounting from recorded attempt meters."""

from math import isfinite


def _amount(value):
    """Return a finite nonnegative numeric amount, or None when unavailable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not isfinite(value) or value < 0:
        return None
    return float(value)


def _measured(entry):
    """Price one persisted meter using the meter's explicit token partitions."""
    if not isinstance(entry, dict):
        return None
    meter, price = entry.get("meter"), entry.get("price")
    if not isinstance(meter, dict) or not isinstance(price, dict):
        return None
    rates = price.get("credits")
    if not isinstance(rates, (list, tuple)) or len(rates) != 3:
        return None
    input_tokens = _amount(meter.get("input"))
    written = _amount(meter.get("written", 0))
    cached = _amount(meter.get("cached"))
    output = _amount(meter.get("output"))
    checked_rates = [_amount(rate) for rate in rates]
    if (
        input_tokens is None
        or written is None
        or cached is None
        or output is None
        or any(rate is None for rate in checked_rates)
    ):
        return None
    return round(
        (
            (input_tokens + written) * checked_rates[0]
            + cached * checked_rates[1]
            + output * checked_rates[2]
        )
        / 1_000_000,
        10,
    )


def snapshot(state, manager=None):
    """Cumulative meters, once per attempt. Legacy implicit targets are not budgets."""
    plan = state.get("plan", {})
    target = _amount(plan.get("targetCredits"))
    dsh = bool(state.get("estimate", {}).get("dsh"))
    pm = None if dsh else _amount((manager or {}).get("credits"))
    previous_pm = _amount((state.get("budgetLive") or {}).get("manager"))
    stale = not dsh and previous_pm is not None and (pm is None or pm < previous_pm)
    if stale:
        pm = previous_pm
    partial = stale or pm is None or not (manager or {}).get("closed", False)
    tasks = state.get("tasks", {})
    previous = state.get("previous", {})
    nodes = 0.0
    for key in set(tasks) | set(previous):
        if key == state.get("final"):
            continue
        for entry in [*previous.get(key, []), tasks.get(key, {})]:
            if entry.get("local") or entry.get("reused"):
                continue
            charge = _measured(entry)
            if charge is None:
                partial = True
            else:
                nodes += charge
            if entry.get("status") in ("running", "waiting", "ready"):
                partial = True
    stage = state.get("stageBudget") or {}
    stages = _amount(stage.get("credits"))
    partial = partial or bool(stage.get("partial")) or bool(stage and stages is None)
    # A freshly enriched ledger can also include trace-backed attempts.
    reported = state.get("budget") or {}
    if reported.get("credits") is not None:
        nodes = max(nodes, reported["credits"])
        partial = partial or bool(reported.get("partial"))
    known = round(nodes + (pm or 0) + (stages or 0), 10)
    result = dict(
        known=known,
        manager=pm,
        nodes=round(nodes, 10),
        stages=stages,
        partial=partial,
        scope="codex-only" if dsh else "turn-plus-run",
    )
    if target:
        result.update(
            target=target,
            remaining=round(target - known, 10),
            over=known > target,
            exhausted=known >= target,
        )
    return result

"""Context-aware calibration from successful Taskflow experience records."""

from math import isfinite
from statistics import median


def _integer(value, minimum=0):
    return type(value) is int and value >= minimum


def _context_bucket(value):
    """Group context by powers of four, with zero in its own bucket."""
    if value == 0:
        return 0
    return ((value - 1).bit_length() - 1) // 2 + 1


def _request_bucket(value):
    """Group nearby request counts while keeping single requests distinct."""
    if value == 1:
        return 0
    return ((value - 1).bit_length() - 1) // 2 + 1


def _valid_meter(meter):
    if not isinstance(meter, dict):
        return False
    return all(
        type(meter.get(key)) in (int, float)
        and isfinite(meter[key])
        and meter[key] >= 0
        for key in ("input", "cached", "output")
    )


def observe(meter, requests, context_bytes):
    """Return valid historical dimensions, or an empty mapping when unavailable."""
    if (
        not _valid_meter(meter)
        or not _integer(requests, 1)
        or not _integer(context_bytes)
    ):
        return {}
    return {"contextBytes": context_bytes, "requestCount": requests}


def _kinds(value):
    if not isinstance(value, (list, tuple)) or not value:
        return None
    if not all(isinstance(item, str) and item for item in value):
        return None
    return tuple(sorted(value))


def _record_dimensions(record):
    """Read new dimensions; legacy rows belong to the smallest bucket."""
    context = record.get("contextBytes", 0)
    requests = record.get("requestCount", 1)
    if not _integer(context) or not _integer(requests, 1):
        return None
    tokens = record.get("tokens")
    if (
        not isinstance(tokens, (list, tuple))
        or len(tokens) != 3
        or not all(_integer(value) for value in tokens)
    ):
        return None
    seconds = record.get("seconds")
    if (
        type(seconds) not in (int, float)
        or not isfinite(seconds)
        or not 0 < seconds < 7200
    ):
        return None
    return context, requests, tokens, seconds


def calibrate(records, kinds, model, effort, mode, context_bytes, requests=None):
    """Return medians for matching successful observations, or ``None``.

    Context sizes and request counts use powers-of-four buckets, with zero
    context and one request kept separate. When requests is omitted, the
    median request count of context-matching history selects the request bucket.
    Legacy experience rows have no dimensions and are assigned to the zero-byte,
    single-request buckets.
    """
    signature = _kinds(kinds)
    if (
        signature is None
        or not isinstance(model, str)
        or not isinstance(effort, str)
        or mode not in ("workspace", "source", "pm")
        or not _integer(context_bytes)
        or (requests is not None and not _integer(requests, 1))
        or not isinstance(records, (list, tuple))
    ):
        return None

    candidates = []
    for row in records:
        if not isinstance(row, dict):
            continue
        if (
            row.get("model") != model
            or row.get("effort") != effort
            or row.get("mode") != mode
            or _kinds(row.get("kinds")) != signature
            or row.get("ok") is not True
        ):
            continue
        dimensions = _record_dimensions(row)
        if dimensions is None:
            continue
        row_context, row_requests, tokens, seconds = dimensions
        if _context_bucket(row_context) != _context_bucket(context_bytes):
            continue
        candidates.append((row_requests, tokens, seconds))

    if not candidates:
        return None

    target_requests = requests
    if target_requests is None:
        target_requests = int(round(median(row[0] for row in candidates)))
    request_bucket = _request_bucket(target_requests)
    selected = [row for row in candidates if _request_bucket(row[0]) == request_bucket]
    if not selected:
        return None

    return {
        "tokens": [median(row[1][index] for row in selected) for index in range(3)],
        "seconds": median(row[2] for row in selected),
        "requestCount": target_requests,
        "samples": len(selected),
    }

"""Build a small, allow-listed view of gateway delivery receipts."""

import re


_TOP_LEVEL = (
    "run",
    "version",
    "status",
    "revision",
    "task",
    "node",
    "ticket",
    "final",
    "file",
    "after",
    "files",
    "next",
    "preflight",
    "validation",
    "budgetLive",
    "concerns",
)
_DIAGNOSTIC_FIELDS = ("ok", "code", "tests", "filesOnly")
_SUMMARY_LIMIT = 240


def _pick(source, names):
    if not isinstance(source, dict):
        return None
    return {key: source[key] for key in names if key in source}


def safe_detail(text):
    """Accept only short plain messages; never try redacting a structured payload in place."""
    if (
        not isinstance(text, str)
        or len(text) > 100
        or not re.fullmatch(r"[\w ,.!?，。！？、-]*", text)
        or re.search(
            r"(?i)authorization|bearer|token|secret|password|passwd|api.?key|cookie|credential|private|sk-|\b(?:import|class|def|return|raise|function|const|select|print)\b|[a-z0-9_]{24,}",
            text,
        )
    ):
        return "[redacted]"
    return text


def _safe_summary(summary):
    """Return the last exception line as short, non-source diagnostic text."""
    if not isinstance(summary, str) or not summary:
        return None

    for raw_line in reversed(summary.splitlines()):
        line = raw_line.strip()
        # Traceback frames, source excerpts, and continuation lines are not summaries.
        if not line or line.startswith(("File ", "Traceback ", "During handling")):
            continue
        match = re.search(
            r"\b([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Failure|Fault))\b(?:\s*:\s*(.*))?",
            line,
        )
        if not match:
            continue
        kind = match.group(1).rsplit(".", 1)[-1]
        detail = (match.group(2) or "").strip()
        detail = safe_detail(detail)
        return kind, detail
    return None


def _diagnostic(source):
    if not isinstance(source, dict):
        return None
    result = _pick(source, _DIAGNOSTIC_FIELDS)
    if source.get("ok") is False:
        compact = _safe_summary(source.get("summary"))
        if compact:
            result["exceptionType"], result["summary"] = compact
    return result


def compact_result(data):
    """Return only approved receipt fields, discarding source text and log payloads."""
    if not isinstance(data, dict):
        return {}

    result = _pick(data, _TOP_LEVEL)
    for key, fields in (
        ("candidate", ("folder", "digest", "hostHelper")),
        ("workspace", ("folder", "files")),
        ("progress", ("elapsedSeconds", "targetCredits", "charges")),
        (
            "managerPhase",
            ("status", "model", "effort", "cost", "seconds", "tokens", "stopReason"),
        ),
    ):
        if key in data and isinstance(data[key], dict):
            result[key] = _pick(data[key], fields)

    for key in ("integration", "diagnostic"):
        if key in data and isinstance(data[key], dict):
            result[key] = _diagnostic(data[key])
    return result

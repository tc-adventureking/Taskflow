"""Apply exact, non-overlapping source edits."""


def expand(value, original) -> str:
    """Return a full source value or apply a validated list of exact edits."""
    if isinstance(value, str):
        return value

    if not isinstance(original, str) or not original:
        raise ValueError("original must be a non-empty string")
    if not isinstance(value, list) or not 1 <= len(value) <= 16:
        raise ValueError("edits must be a list of 1 to 16 items")

    edits = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"find", "replace"}:
            raise ValueError("each edit must contain exactly find and replace")
        find = item["find"]
        replace = item["replace"]
        if not isinstance(find, str) or not find or not isinstance(replace, str):
            raise ValueError("find must be non-empty and replace must be a string")
        if find == replace:
            raise ValueError("no-op edits are not allowed")

        first = original.find(find)
        if first < 0 or original.find(find, first + 1) >= 0:
            raise ValueError("each find must occur exactly once")
        edits.append((first, first + len(find), replace))

    edits.sort(key=lambda edit: edit[0])
    for previous, current in zip(edits, edits[1:]):
        if previous[1] > current[0]:
            raise ValueError("edit ranges must not overlap")

    # Count the final spans, not intermediate rewrites. A deletion can offset
    # an insertion. Bound temporary allocations before joining the result.
    parts = []
    remaining = 256000
    cursor = 0
    for start, end, replacement in edits + [(len(original), len(original), "")]:
        if start - cursor + len(replacement) > remaining:
            raise ValueError("edited source exceeds UTF-8 byte limit")
        chunk = original[cursor:start]
        remaining -= len(chunk.encode("utf8")) + len(replacement.encode("utf8"))
        if remaining < 0:
            raise ValueError("edited source exceeds UTF-8 byte limit")
        parts.extend((chunk, replacement))
        cursor = end
    result = "".join(parts)
    if result == original or not result.strip() or "\0" in result:
        raise ValueError("edited source must change, be non-blank and contain no NUL")
    return result

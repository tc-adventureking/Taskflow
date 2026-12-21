"""Verify and reconcile a plain, top-level static homepage title at integration."""

import html
from html.parser import HTMLParser
import re


class Headings(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.values = {"title": [], "h1": []}
        self.source = source
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag not in self.values:
            return
        line, col = self.getpos()
        index = self.starts[line - 1] + col + len(self.get_starttag_text())
        found = re.match(
            r"([^<]{1,320})</" + tag + r"\s*>", self.source[index : index + 420], re.I
        )
        self.values[tag].append(
            (index, index + found.end(1), html.unescape(found.group(1)).strip())
            if found
            else None
        )


def reconcile(plan, folder, files):
    """Only auto-expand a shared short name when plan + README agree. No scripts/markup edits."""
    explicit = plan.get("pageTitle")
    if not explicit and not any(n.get("mode") == "pm" for n in plan.get("nodes", [])):
        return None
    if "index.html" not in files:
        return "首页缺少 index.html" if explicit else None
    expected = explicit or plan["name"]
    if not explicit:
        if "README.md" not in files:
            return None
        first = (
            (folder / "README.md")
            .read_bytes()
            .decode("utf-8-sig", errors="replace")
            .strip()
            .splitlines()
        )
        if not first or first[0].strip() != "# " + expected.strip():
            return None
    path = folder / "index.html"
    diagnostic = (
        "请按项目约定核对 index.html 的 title 和可见 h1，完整名称为 " + expected
    )
    try:
        source = path.read_bytes().decode("utf8")
        parsed = Headings(source)
    except (UnicodeError, ValueError, AssertionError):
        return diagnostic if explicit else None
    if any(len(tags) != 1 or tags[0] is None for tags in parsed.values.values()):
        return diagnostic if explicit else None
    ranges = [tags[0] for tags in parsed.values.values()]
    if all(expected in v for _, _, v in ranges):
        return None
    short = ranges[0][2]
    if (
        not short
        or not all(v == short for _, _, v in ranges)
        or not expected.endswith(short)
        or not re.search(r"[\s·—–|:：/-]$", expected[: -len(short)])
    ):
        return diagnostic if explicit else None
    for a, b, _ in sorted(ranges, reverse=True):
        source = source[:a] + html.escape(expected) + source[b:]
    path.write_bytes(source.encode("utf8"))
    return True

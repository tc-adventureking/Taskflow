"""Standard text-token rates. Only fixed public pages are fetched, never user data."""

import json
import re
import os
import sys
import time
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
# Keep market-installed sessions outside the package across pnpm upgrades.
DATA_ROOT = ROOT
if ROOT.parent.name == "node_modules" and ROOT.name == "dsh-taskflow-local":
    DATA_ROOT = Path(os.environ["LOCALAPPDATA"]) / "Taskflow-DSH"
DEFAULT = DATA_ROOT / "work/p1/shared"
SOURCE = Path(__file__).with_name("standard.json")
API = "https://developers.openai.com/api/docs/pricing.md"
CODEX = "https://learn.chatgpt.com/docs/pricing.md"
LIMIT = 272000
DAY = 86400


def values(cells, pattern):
    result = []
    for cell in cells:
        match = re.fullmatch(pattern, cell)
        if not match:
            raise ValueError("Unexpected rate format")
        amount = float(match[1].replace(",", ""))
        if not 0 < amount < 1_000_000:
            raise ValueError("Out of range")
        result.append(amount)
    return result


def parse(api, codex):
    if (
        "272,000 input tokens" not in api
        or "Prices per 1M tokens" not in api
        or "Standard speed" not in codex
    ):
        raise ValueError("Units changed")
    block = api.split("### Standard pricing data", 1)[1].strip().split("\n\n", 1)[0]
    head, _, *lines = block.splitlines()
    expected = [
        f"{ctx} context {k}"
        for ctx in ("Short", "Long")
        for k in ("input", "output", "cached input", "30m write", "12h write")
    ]
    if [v.strip() for v in head.strip("|").split("|")] != ["Model", *expected]:
        raise ValueError("API columns changed")
    table = codex.split("Credits per 1M tokens", 1)[1].split("</table>", 1)[0]
    headings = re.findall(r"<th\b[^>]*>\s*([^<]+?)\s*</th>", table)
    if [t.lower() for t in headings] != [
        "input tokens",
        "cached input tokens",
        "output tokens",
    ]:
        raise ValueError("Credit columns changed")
    credits = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.S):
        cells = re.findall(r"<td\b[^>]*>\s*([^<]+?)\s*</td>", row)
        if not cells or not re.fullmatch(r"GPT-[0-9.]+(?: [\w-]+)?", cells[0]):
            continue
        key = cells[0].lower().replace(" ", "-")
        if len(cells) != 4 or key in credits:
            raise ValueError("Credit row changed")
        credits[key] = values(cells[1:], r"([0-9,]+(?:\.\d+)?) credits")
    rates = {}
    for line in lines:
        name, *cols = [x.strip() for x in line.strip("|").split("|")]
        if name not in credits:
            continue
        if name in rates or len(cols) != 10:
            raise ValueError("Unexpected API row")
        usd = values(cols, r"\$(\d+(?:\.\d+)?)")
        # Same order everywhere: fresh input, cache hits, output, 30m cache writes.
        rates[name] = dict(
            credits=credits[name],
            short=[usd[i] for i in (0, 2, 1, 3)],
            long=[usd[i] for i in (5, 7, 6, 8)],
        )
    if "gpt-6.3-astra" not in rates:
        raise ValueError("Model missing")
    return rates


def fetch(url):
    with urlopen(
        Request(
            url,
            headers={
                "User-Agent": "Taskflow/0.3 price-check",
                "Accept": "text/markdown",
            },
        ),
        timeout=10,
    ) as response:
        if response.geturl() != url or response.status != 200:
            raise ValueError("Unexpected response")
        text = response.read(512001)
        if len(text) > 512000:
            raise ValueError("Oversize response")
        return text.decode("utf8")


def bundled():
    return json.loads(SOURCE.read_bytes())


def load(store):
    try:
        db = json.loads((store / "pricing.json").read_bytes())
        if (
            isinstance(db.get("checked"), int)
            and isinstance(db.get("models"), dict)
            and "gpt-6.3-astra" in db["models"]
        ):
            return db
    except (OSError, ValueError, AttributeError):
        pass
    return bundled()


def store_book(store, db):
    path = store / f"pricing-{os.getpid()}.part"
    path.write_text(json.dumps(db, indent=2), encoding="utf8")
    path.replace(store / "pricing.json")


def refresh(store):
    db = load(store)
    try:
        rates = parse(fetch(API), fetch(CODEX))
        if not rates.keys() >= db["models"].keys():
            raise ValueError("Incomplete table")
        db = dict(checked=int(time.time()), models=rates)
    except Exception:
        db.update(error=True)
    db.update(attempted=int(time.time()), pending=False)
    store_book(store, db)
    return db


def due(db, mode, now):
    elapsed = now - db.get("attempted", db["checked"])
    if db.get("pending"):
        return elapsed >= 120
    if mode == "refresh":
        return elapsed >= 15
    return mode == "auto" and elapsed >= (3600 if db.get("error") else DAY)


def status(store, mode, lock):
    db = load(store)
    now = int(time.time())
    if (
        store == DEFAULT
        and due(db, mode, now)
        and os.environ.get("TASKFLOW_NO_PRICING_SYNC") != "1"
    ):
        try:
            with lock(store / "pricing.lock"):
                db = load(store)
                if due(db, mode, now):
                    db.update(pending=True, attempted=now)
                    store_book(store, db)
                    try:
                        subprocess.Popen(
                            [
                                sys.executable,
                                "-I",
                                "-B",
                                str(Path(__file__).resolve()),
                                "--refresh",
                            ],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            cwd=ROOT,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            close_fds=True,
                        )
                    except OSError:
                        db.update(pending=False, error=True)
                        store_book(store, db)
        except (ValueError, OSError):
            db = load(store)
    return dict(
        checked=db["checked"],
        pending=bool(db.get("pending")),
        error=bool(db.get("error")),
        stale=now - db["checked"] >= DAY,
        attempted=db.get("attempted"),
    )


def rate(model, book):
    key = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model or "")
    return dict(checked=book["checked"], **book["models"].get(key, {}))


if __name__ == "__main__" and sys.argv[1:] == ["--refresh"]:
    DEFAULT.mkdir(exist_ok=True, parents=True)
    result = refresh(DEFAULT)
    print("models", len(result["models"]), "checked", result["checked"])
    sys.exit(int(bool(result.get("error"))))

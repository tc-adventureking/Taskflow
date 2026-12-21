"""Host-side staging only. Run under the current user's normal host permissions.
Never executed via MCP. No shell, network, recursive repository discovery or symlinks.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff


def require(condition, message):
    if not condition:
        raise ValueError(message)


# Project filenames such as design-tokens.css and test_password.py are normal.
# Reserve credential stores, then inspect actual literals rather than identifiers.
_PRIVATE = re.compile(
    r"(?i)^(?:\.git|\.ssh|\.aws|\.codex|\.npmrc|\.netrc|\.pypirc|\.env(?:\..*)?|.+\.env|"
    r"id_(?:rsa|ed25519|ecdsa)|secrets\.py|(?:auth|credentials?|secrets?|tokens?|private[_-]?key|service[_-]?account|client[_-]?secret)"
    r"(?:\.(?:json|ya?ml|ini|toml|xml|txt|env|properties))?|.*\.(?:pem|key|pfx|p12))$"
)
_KEYS = rb"""(?i)(?<![\w-])(?:password|api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|auth[_-]?token|token|secret)["']?\s*[:=]\s*"""
_LITERAL = re.compile(_KEYS + rb"""(["'])(?!\$\{)[^"'\r\n]{6,}\1""")
_PLAIN = re.compile(_KEYS + rb"""(?!\$\{|["'])[^\s,;#]{6,}""")
_KNOWN = re.compile(
    rb"(?i)BEGIN [\w ]*PRIVATE KEY|sk-[A-Za-z0-9_-]{24,}|Bearer\s+[A-Za-z0-9._~+/-]{18,}|gh[pousr]_[a-z0-9]{30,}|AKIA[A-Z0-9]{16}"
)


def sensitive_path(name):
    return any(_PRIVATE.fullmatch(part) for part in name.split("/"))


def sensitive_value(name, data):
    if b"\x00" in data:
        data = data.replace(b"\x00", b"")
    if _KNOWN.search(data) or _LITERAL.search(data):
        return True
    # Bare assignments in source are often expressions such as form.value.
    return Path(name).suffix.lower() in {
        ".ini",
        ".toml",
        ".yaml",
        ".yml",
        ".conf",
        ".cfg",
        ".properties",
        ".txt",
        ".json",
    } and bool(_PLAIN.search(data))


def file_at(root, name):
    require(
        isinstance(name, str) and name and "\\" not in name and ":" not in name,
        "请指定相对文件名",
    )
    base = root
    for part in name.split("/"):
        require(
            part
            and part == part.rstrip(" .")
            and not os.path.isreserved(part)
            and not sensitive_path(part),
            "路径不合法或含敏感文件",
        )
        handoff.regular(base, True)
        base = base / part
    handoff.regular(base)
    require(base.resolve(strict=True).is_relative_to(root), "文件不在授权目录")
    return base


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def stage(source, target, selection, candidate=None, expected=None):
    """Overlay just the named deliverables. The immutable inputs are never exported."""
    source = source.resolve(strict=True)
    require(
        source not in (Path(source.anchor), Path.home().resolve()), "请指定项目目录"
    )
    require(
        isinstance(selection, dict) and selection.keys() <= {"files", "readOnly"},
        "只接受明确授权的输入文件",
    )
    files, locked = selection.get("files", []), selection.get("readOnly", [])
    require(isinstance(files, list) and isinstance(locked, list), "文件清单格式无效")
    selected = {}
    for name in files + locked:
        path = file_at(source, name)
        require(name.casefold() not in selected, "重复文件")
        selected[name.casefold()] = (name, path)
    require((candidate is None) == (expected is None), "同时提供候选和摘要")
    overlay = {}
    if candidate is not None:
        overlay = handoff.collect(candidate)
        require(overlay and digest(overlay) == expected, "候选摘要不一致")
        for name in overlay:
            key = name.casefold()
            if key in selected:
                prior = selected[key][0]
                require(
                    prior == name and prior not in locked,
                    "候选覆盖只读输入或文件名大小写冲突",
                )
            selected[key] = (name, file_at(candidate.resolve(), name))
    require(selected, "未选择任何文件")
    # Verify input hashes while streaming. Do not copy VCS state or discovered neighbours.
    target.mkdir(parents=True, exist_ok=False)
    inventory = {}
    for name, path in selected.values():
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        with path.open("rb") as src, dst.open("xb") as out:
            tail = b""
            while data := src.read(1024 * 1024):
                require(
                    not sensitive_value(name, tail + data),
                    "发现疑似凭证，请先脱敏",
                )
                tail = data[-128:]
                h.update(data)
                out.write(data)
        inventory[name] = h.hexdigest()
        if name in locked:
            dst.chmod(stat.S_IREAD)
        if name in overlay:
            require(inventory[name] == overlay[name], "复制过程中候选变更")
    return dict(
        candidate=expected,
        outputs=overlay,
        readOnly={n: inventory[n] for n in locked},
        inputs=inventory,
    )


def verify(target, receipt, artifact=None):
    """Tests may generate files, but cannot silently replace the inputs being attested."""
    target = target.resolve(strict=True)
    inputs = receipt["inputs"]
    for name, h in inputs.items():
        require(sha(file_at(target, name)) == h, "验证副本的输入已变化 " + name)
    outputs = receipt["outputs"]
    require(
        all(inputs.get(f) == h for f, h in (outputs | receipt["readOnly"]).items()),
        "清单已变化",
    )
    require(not outputs or digest(outputs) == receipt["candidate"], "交付摘要已变化")
    result = dict(
        candidate=receipt["candidate"],
        checked=len(inputs),
        protected=len(receipt["readOnly"]),
    )
    if artifact is not None:
        handoff.regular(artifact)
        result["artifactSha256"] = sha(artifact)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    prepare = subs.add_parser("stage")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("selection", type=Path)
    prepare.add_argument("--candidate", type=Path)
    prepare.add_argument("--digest")
    check = subs.add_parser("verify")
    check.add_argument("--artifact", type=Path)
    for p in (prepare, check):
        p.add_argument("target", type=Path)
        p.add_argument("receipt", type=Path)
    a = parser.parse_args()
    require(
        not a.receipt.resolve().is_relative_to(a.target.resolve()),
        "回执应保存在验证目录外",
    )
    if a.action == "stage":
        require(not a.receipt.exists(), "回执已存在")
        info = stage(
            a.source,
            a.target,
            json.loads(a.selection.read_bytes()),
            a.candidate,
            a.digest,
        )
        with a.receipt.open("x", encoding="utf8") as out:
            json.dump(info, out)
        print(json.dumps(dict(candidate=info["candidate"], files=len(info["inputs"]))))
    else:
        print(
            json.dumps(verify(a.target, json.loads(a.receipt.read_bytes()), a.artifact))
        )


if __name__ == "__main__":
    main()

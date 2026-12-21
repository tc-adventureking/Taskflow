"""Read-only checks and copy-on-handoff for isolated task workspaces."""

from pathlib import Path
import hashlib
import stat


def regular(path, directory=False):
    s = path.lstat()
    if getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or (
        not stat.S_ISDIR(s.st_mode)
        if directory
        else (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1)
    ):
        raise ValueError("无法交接链接或特殊文件 " + path.name)
    return s


def collect(root: Path):
    # Node, attempt and workspace must all be ordinary directories.
    for p in (root.parent.parent, root.parent, root):
        regular(p, True)
    result = {}
    size = 0

    def scan(folder):
        nonlocal size
        for p in folder.iterdir():
            if p.name in {
                ".git",
                "__pycache__",
                ".pytest_cache",
                ".venv",
                "node_modules",
            }:
                continue
            if p.is_dir():
                regular(p, True)
                scan(p)
                continue
            if p == root / "inputs.json":
                continue
            f = regular(p)
            if (
                f.st_size > 8 * 1024**2
                or size + f.st_size > 32 * 1024**2
                or len(result) >= 500
            ):
                raise ValueError("交接超出限制，单文件 8 MiB、总计 32 MiB、500 文件")
            size += f.st_size
            result[p.relative_to(root).as_posix()] = hashlib.sha256(
                p.read_bytes()
            ).hexdigest()

    scan(root)
    return result


def verify(root, manifest):
    if collect(root) != manifest:
        raise ValueError("交付代码文件校验失败")


def stage(sources, destination):
    """Only enumerate actual files. Never trust filenames from a stored manifest."""
    destination.mkdir(exist_ok=False)
    written = {}
    status_docs = []
    total = 0
    for root, manifest in sources:
        actual = collect(root)
        if actual != manifest:
            raise ValueError("上游代码文件校验失败")
        for name, digest in actual.items():
            key = name.casefold()
            if key == "project.md":
                data = (root / name).read_bytes()
                total += len(data)
                if total > 32 * 1024**2 or hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("项目状态文件容量或校验异常")
                status_docs.append((root.parent.parent.name, name, data))
                continue
            if key in written:
                if written[key] != digest:
                    raise ValueError("上游文件冲突，禁止覆盖 " + name)
                continue
            data = (root / name).read_bytes()
            total += len(data)
            if (
                total > 32 * 1024**2
                or len(written) >= 500
                or hashlib.sha256(data).hexdigest() != digest
            ):
                raise ValueError("交接文件容量或校验异常")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:
                f.write(data)
            written[key] = digest
    if status_docs:
        _, name, data = status_docs[0]
        if len({blob for _, _, blob in status_docs}) > 1:
            # Project status belongs to the workspace. Preserve both verified
            # handoffs until the integrator writes the new project-level status.
            parts = ["# Project Status"]
            for node, _, blob in status_docs:
                parts.append(f"## {node} 交接状态\n\n" + blob.decode("utf-8-sig"))
            data = ("\n\n".join(parts) + "\n").encode("utf8")
        if (
            len(data) > 8 * 1024**2
            or len(written) >= 500
            or total + len(data) - sum(len(v) for _, _, v in status_docs) > 32 * 1024**2
        ):
            raise ValueError("项目状态交接超过容量限制")
        with (destination / name).open("xb") as f:
            f.write(data)
        written[name.casefold()] = hashlib.sha256(data).hexdigest()
    return written

"""Private attempt copy and declared UTF-8 output boundary."""
import hashlib
import re
import shutil
from pathlib import Path

from planner import need, Refusal

LIMIT = 4_000_000
MAX_FILES = 2000
MAX_TOTAL_BYTES = 64 * 1024 * 1024
SENSITIVE_SKIP = {'.git', '.codex', '.ssh', '.env', '.npmrc', '.netrc', '.pypirc', 'auth.json',
                  'credentials', 'credentials.json', 'id_rsa', 'id_ed25519'}
CACHE_SKIP = {'node_modules', '__pycache__', '.venv', 'venv', 'dist', 'build', 'target',
              '.next', '.nuxt', '.svelte-kit', '.astro', '.cache', '.tox', '.mypy_cache',
              '.pytest_cache', '.ruff_cache', 'coverage', 'htmlcov', '.parcel-cache',
              '.turbo', '.gradle', 'obj', 'bin', 'outputs', 'work'}
SENSITIVE_PART = re.compile(r'(?i)^(?:secrets?|credentials?|id_rsa|id_ed25519|private[_-]?key)(?:\..*)?$')
SENSITIVE_FILE = re.compile(r'(?i)^(?:auth\.json|.*\.env(?:\..+)?|\.npmrc|\.netrc|\.pypirc|.*\.(?:pem|key|pfx|p12))$')


def _sensitive(name):
    return (name.casefold() in SENSITIVE_SKIP or bool(SENSITIVE_PART.fullmatch(name))
            or bool(SENSITIVE_FILE.fullmatch(name)))


def _excluded(name):
    return _sensitive(name) or name.casefold() in CACHE_SKIP


def _link(p):
    return p.is_symlink() or p.is_junction()


def _scan(directory, copying=False):
    for path in directory.iterdir():
        if _link(path) or (copying and _excluded(path.name)):
            continue
        if path.is_dir():
            yield from _scan(path, copying)
        elif path.is_file():
            yield path


def _safe(directory):
    return not any(_link(p) for p in (directory, *directory.parents))


def prepare_sandbox(root: Path, sandbox_dir: Path, upstream_files: dict[str, str],
                    ref_files: dict[str, str] | None = None):
    from core import clean
    need(_safe(sandbox_dir) and not sandbox_dir.resolve().is_relative_to(root.resolve()), 'path')
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    need(not any(sandbox_dir.iterdir()), 'sandbox_not_empty')
    baseline = {}
    total_bytes = 0

    def put(key, data, dest):
        nonlocal total_bytes
        need(len(data) <= LIMIT, 'size')
        if key not in baseline:
            need(len(baseline) < MAX_FILES, 'sandbox_limit')
        total_bytes += len(data)
        need(total_bytes <= MAX_TOTAL_BYTES, 'sandbox_limit')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        baseline[key] = hashlib.sha256(data).hexdigest()

    for src in _scan(root, True):
        stat = src.stat()
        if stat.st_nlink == 1 and stat.st_size <= LIMIT:
            key = src.relative_to(root).as_posix()
            put(key, src.read_bytes(), sandbox_dir / key)
    for key, value in {**(ref_files or {}), **upstream_files}.items():
        put(key, value.encode('utf8'), clean(sandbox_dir, key))
    return baseline


def collect_outputs(sandbox_dir: Path, declared_files: list[str], baseline: dict[str, str]):
    from core import clean
    need(_safe(sandbox_dir), 'link')
    files, ignored = {}, []
    for key in declared_files:
        path = clean(sandbox_dir, key)
        need(path.is_file(), 'missing_outputs')
        need(path.stat().st_nlink == 1, 'link')
        need(path.stat().st_size <= LIMIT, 'size')
        try:
            files[key] = path.read_bytes().decode('utf8')
        except UnicodeDecodeError:
            raise Refusal('encoding') from None
    declared = {k.casefold() for k in files}
    for path in _scan(sandbox_dir):
        key = path.relative_to(sandbox_dir).as_posix()
        if key.casefold() in declared:
            continue
        stat = path.stat()
        if (key not in baseline or stat.st_nlink != 1 or stat.st_size > LIMIT
                or hashlib.sha256(path.read_bytes()).hexdigest() != baseline[key]):
            ignored.append(key)
            if len(ignored) == 64:
                break
    return files, ignored


def cleanup_sandbox(sandbox_dir: Path):
    if _safe(sandbox_dir):
        shutil.rmtree(sandbox_dir, ignore_errors=True)

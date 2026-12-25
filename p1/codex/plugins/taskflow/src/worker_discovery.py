"""Local deployment only. Never resolve a command supplied by a plan."""
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


def _candidates():
    if 'TF_CODEX_BIN' in os.environ:
        yield 'env', Path(os.environ['TF_CODEX_BIN'])
        return  # Invalid explicit configuration fails closed.
    if os.name == 'nt' and os.getenv('SYSTEMROOT'):
        yield from (('windowsapps', p) for p in sorted(Path(r'C:\Program Files\WindowsApps').glob(
            'OpenAI.Codex_*/app/resources/codex.exe'), reverse=True))
    if os.getenv('USERPROFILE'):
        extensions = Path(os.environ['USERPROFILE']) / '.vscode/extensions'
        yield from (('vscode', p) for p in sorted(extensions.glob(
            'openai.chatgpt-*/bin/windows-x86_64/codex.exe'), reverse=True))
    for name in ('codex.exe', 'codex'):
        found = shutil.which(name)
        if found:
            yield 'path', Path(found)


@lru_cache(maxsize=16)
def _version(exe, mtime, flag):
    try:
        probe = subprocess.run([str(exe), '--version'], capture_output=True, timeout=5,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if probe.returncode == 0:
            return probe.stdout.decode('utf8', 'replace').strip().split()[-1][:128]
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return None


def _discover():
    flag = os.getenv('TF_ENABLE_CODEX_WORKER', '1')
    info = dict(available=False, source=None, version=None, maxConcurrency=4, supportsEffort=True)
    if flag == '0':
        return None, dict(info, reason='disabled')
    reason = 'not_found'
    for source, exe in _candidates():
        info['source'] = source
        reason = 'invalid_binary'
        try:
            if (not exe.is_absolute() or '..' in exe.parts or exe.name.lower() != 'codex.exe'
                    or any(p.is_symlink() or p.is_junction() for p in (exe, *exe.parents))
                    or not exe.is_file()):
                continue
            version = _version(exe, exe.stat().st_mtime_ns, flag)
            if version:
                return exe, dict(info, available=True, version=version)
            reason = 'version_failed'
        except (OSError, ValueError):
            continue
    return None, dict(info, reason=reason)


def resolve_codex():
    return _discover()[0]


def codex_info():
    return _discover()[1]


def discover():
    return dict(codex=codex_info(), agent=dict(available=False, reason='not_implemented',
                                              models=[], maxTurns=24, maxConcurrency=4))

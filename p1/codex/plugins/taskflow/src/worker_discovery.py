"""Local deployment only. Never resolve a command supplied by a plan."""
import json
import os
import re
import tomllib
from urllib.parse import urlparse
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


def _codex_defaults():
    base = Path(os.environ['CODEX_HOME']) if os.getenv('CODEX_HOME') else (
        Path(os.environ['USERPROFILE']) / '.codex' if os.getenv('USERPROFILE') else None)
    if not base:
        return None, None
    cfg = base / 'config.toml'
    try:
        if any(p.is_symlink() or p.is_junction() for p in (cfg, *cfg.parents)):
            return None, None
        if not cfg.is_file() or cfg.stat().st_size > 131072:
            return None, None
        data = tomllib.loads(cfg.read_bytes().decode('utf8'))
        model = data.get('model')
        effort = data.get('model_reasoning_effort')
        ok = lambda v: isinstance(v, str) and 0 < len(v) <= 128 and bool(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_./:+-]*', v))
        return (model if ok(model) else None), (effort if ok(effort) else None)
    except (OSError, UnicodeDecodeError, ValueError):
        return None, None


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
                model, effort = _codex_defaults()
                extra = {}
                if model:
                    extra['defaultModel'] = model
                if effort:
                    extra['defaultEffort'] = effort
                return exe, dict(info, available=True, version=version, **extra)
            reason = 'version_failed'
        except (OSError, ValueError):
            continue
    return None, dict(info, reason=reason)


def resolve_codex():
    return _discover()[0]


def codex_info():
    return _discover()[1]


def _agent():
    import routing
    info = dict(available=False, source=None, models=[], resources=[], maxTurns=24, maxConcurrency=4)
    flag = os.getenv('TF_ENABLE_AGENT_WORKER')
    if flag == '0':
        return None, dict(info, reason='disabled')
    if flag == '1' and 'TF_AGENT_ENDPOINT' in os.environ:
        source = 'endpoint'
        url = os.environ['TF_AGENT_ENDPOINT']
        try:
            parsed = urlparse(url)
            if (not url.isprintable() or any(c.isspace() for c in url)
                    or parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.port == 0):
                raise ValueError
        except ValueError:
            return None, dict(info, reason='invalid_endpoint')
        try:
            if 'TF_AGENT_MODELS' in os.environ or 'TF_AGENT_MODEL' in os.environ:
                rows = (json.loads(os.environ['TF_AGENT_MODELS']) if 'TF_AGENT_MODELS' in os.environ
                        else [dict(model=os.environ['TF_AGENT_MODEL'])])
                resources = list(routing.resources(rows, optional=True).values())
            else:
                resources = routing.catalog()['resources']
        except (KeyError, ValueError, TypeError, RecursionError):
            return None, dict(info, reason='invalid_or_missing_deployment')
    else:
        catalog = routing.catalog()
        if not catalog['enabled'] or not catalog['models']:
            return None, dict(info, reason='not_configured')
        source = 'chat_loopback'
        url = f"http://127.0.0.1:{int(os.environ['TF_CHAT_PORT'])}/v1/chat/completions"
        resources = catalog['resources']
    models = [r['model'] for r in resources if r['available']]
    if not models:
        return None, dict(info, reason='not_configured')
    return url, dict(info, available=True, source=source, resources=resources, models=models)


def resolve_agent_endpoint():
    return _agent()[0]


def agent_info():
    return _agent()[1]


def discover():
    return dict(codex=codex_info(), agent=agent_info())

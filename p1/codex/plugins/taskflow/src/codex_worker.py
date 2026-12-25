"""One ephemeral CLI session per approved lease."""
import ctypes
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import attempt_sandbox as sandbox
import leases
import worker_discovery
from planner import Refusal, need, dump


class _Limits(ctypes.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, including the six IO counters.
    _fields_ = [('user', ctypes.c_int64), ('job', ctypes.c_int64), ('flags', w.DWORD),
                ('minimum', ctypes.c_size_t), ('maximum', ctypes.c_size_t),
                ('active', w.DWORD), ('affinity', ctypes.c_size_t),
                ('priority', w.DWORD), ('scheduling', w.DWORD),
                ('io', ctypes.c_uint64 * 6), ('memory', ctypes.c_size_t * 4)]


class _Accounting(ctypes.Structure):
    _fields_ = [('times', ctypes.c_int64 * 4), ('faults', w.DWORD),
                ('total', w.DWORD), ('active', w.DWORD), ('terminated', w.DWORD)]


def _drain(kernel, handle):
    # Closing a job initiates asynchronous termination. Keep the handle until
    # descendants have exited so the engine cannot release a slot too early.
    counts = _Accounting()
    deadline = time.monotonic() + 5
    while kernel.QueryInformationJobObject(handle, 1, ctypes.byref(counts), ctypes.sizeof(counts), None):
        if not counts.active:
            return
        kernel.TerminateJobObject(handle, 1)
        if time.monotonic() >= deadline:
            raise OSError('job drain timeout')
        time.sleep(.01)
    raise ctypes.WinError(ctypes.get_last_error())


def _build_command(exe, directory, node):
    args = [str(exe), 'exec', '--ephemeral', '--approve-for-me', '-C', str(directory)]
    if node.get('model'):
        args.extend(['-m', node['model']])
    if node.get('effort'):
        args.extend(['--effort', node['effort']])
    return args + ['-']


def _prepare_codex_home(codex_home):
    # Isolate child Codex CLI from global ~/.codex/config.toml, MCP servers,
    # and plugins so workers cannot escape the attempt sandbox or call TaskFlow
    # recursively. Copy only credential files and write a minimal locked config.
    codex_home.mkdir(parents=True, exist_ok=True)
    src = Path(os.environ['CODEX_HOME']) if os.getenv('CODEX_HOME') else (
        Path(os.environ['USERPROFILE']) / '.codex' if os.getenv('USERPROFILE') else None)
    if src and src.is_dir() and not any(p.is_symlink() or p.is_junction() for p in (src, *src.parents)):
        for name in ('auth.json', '.credentials.json'):
            item = src / name
            try:
                if item.is_file() and not item.is_symlink() and not item.is_junction() and item.stat().st_size <= 1_048_576:
                    (codex_home / name).write_bytes(item.read_bytes())
            except OSError:
                pass
    lines = ['# Isolated TaskFlow worker config: zero MCP servers, zero plugins, zero cloud apps.']
    default_model, default_effort = worker_discovery._codex_defaults()
    if default_model:
        lines.append('model = ' + json.dumps(default_model))
    if default_effort:
        lines.append('model_reasoning_effort = ' + json.dumps(default_effort))
    lines.extend(['', '[features]', 'apps = false', 'browser_use = false', 'computer_use = false'])
    (codex_home / 'config.toml').write_bytes(('\n'.join(lines) + '\n').encode('utf8'))


def _parse_banner(text):
    out = {}
    m = re.search(r'(?im)^model:\s*([a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,127})\s*$', text)
    if m:
        out['observedModel'] = m.group(1)
    e = re.search(r'(?im)^reasoning effort:\s*([a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,63})\s*$', text)
    if e:
        out['observedEffort'] = e.group(1)
    return out


def _execute(args, directory, env, streams, cancel, timeout, result, err_path=None, on_update=None):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    handle = w.HANDLE(kernel.CreateJobObjectW(None, None))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    proc = None
    assigned = False
    try:
        limits = _Limits(flags=0x2000)
        if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        need(not cancel.is_set(), 'cancelled')
        # CREATE_SUSPENDED closes the spawn-to-assignment escape window.
        proc = subprocess.Popen(args, cwd=directory, env=env, stdin=streams[0],
                                stdout=streams[1], stderr=streams[2],
                                creationflags=subprocess.CREATE_NO_WINDOW | 0x4)
        result['pid'] = proc.pid
        process = w.HANDLE(int(proc._handle))
        if not kernel.AssignProcessToJobObject(handle, process):
            raise ctypes.WinError(ctypes.get_last_error())
        assigned = True
        if ctypes.WinDLL('ntdll').NtResumeProcess(process) != 0:
            raise OSError('resume')
        result.pop('notSent')
        reported = dict(pid=proc.pid, workerBirth=leases.birth(proc.pid))
        if on_update:
            try:
                on_update(dict(reported))
            except Exception:
                pass
        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            if on_update and err_path is not None and ('observedModel' not in reported or 'observedEffort' not in reported):
                try:
                    # Open an independent read-only handle so polling never moves
                    # the child process's shared stderr write offset.
                    with err_path.open('rb') as reader:
                        head = reader.read(4096).decode('utf8', 'replace')
                    parsed = _parse_banner(head)
                    delta = {k: v for k, v in parsed.items() if reported.get(k) != v}
                    if delta:
                        reported.update(delta)
                        result.update(delta)
                        try:
                            on_update(dict(reported))
                        except Exception:
                            pass
                except OSError:
                    pass
            remaining = deadline - time.monotonic()
            need(remaining > 0, 'timeout')
            need(not cancel.wait(min(.1, remaining)), 'cancelled')
        return proc.returncode
    finally:
        try:
            if assigned:
                _drain(kernel, handle)
        finally:
            kernel.CloseHandle(handle)
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()


def run_codex_task(root, store, run_id, attempt_id, node, job, upstream_files, cancel_event, on_update=None):
    exe = worker_discovery.resolve_codex()
    if not exe:
        return dict(error='codex_unavailable', notSent=True)
    attempt = store / run_id / attempt_id
    directory = attempt / 'sandbox'
    temp = attempt / 'tmp'
    codex_home = attempt / 'codex-home'
    meta = dict(ignoredChanges=[])
    result = dict(workerMeta=meta, notSent=True)
    try:
        need(not cancel_event.is_set(), 'cancelled')
        skipped = []
        unreadable = []
        baseline = sandbox.prepare_sandbox(root, directory, upstream_files, job.get('refFiles'),
                                           skipped_sensitive=skipped, skipped_unreadable=unreadable)
        if skipped:
            meta['skippedSensitive'] = skipped
        if unreadable:
            meta['skippedUnreadable'] = unreadable
        temp.mkdir()
        _prepare_codex_home(codex_home)
        allowed = ('SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PATHEXT PROGRAMFILES PROGRAMFILES(X86) '
                   'PROGRAMDATA USERPROFILE HOMEDRIVE HOMEPATH LOCALAPPDATA APPDATA PATH '
                   'HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY SSL_CERT_FILE')
        env = {k: os.environ[k] for k in allowed.split() if k in os.environ}
        env.update(TEMP=str(temp), TMP=str(temp), CODEX_HOME=str(codex_home))
        paths = node.get('files', [])
        prompt = ('Work only inside the current working directory. ' +
                  ('Edit only these declared files: ' + dump(paths) if paths else
                   'Read only. Do not edit any files. Return your answer on stdout.') +
                  '\nTask: ' + node['task'] + '\nContract: ' + dump(job.get('contract', {})) +
                  '\nUpstream and references: ' + dump(job.get('data', {}))[:16000] +
                  '\nUpstream files: ' + dump(list(upstream_files)) +
                  '\nMessages: ' + dump(job.get('mail', [])))
        args = _build_command(exe, directory, node)
        err_path = temp / 'stderr.log'
        with (tempfile.TemporaryFile(dir=temp) as inp, tempfile.TemporaryFile(dir=temp) as out,
              err_path.open('wb') as err):
            inp.write(prompt.encode())
            inp.seek(0)
            code = _execute(args, directory, env, (inp, out, err), cancel_event,
                            node.get('timeoutSeconds', 300), result, err_path=err_path, on_update=on_update)
            meta['exitCode'] = code
            out.seek(0)
            summary = out.read(4_000_001)
        with err_path.open('rb') as reader:
            head = reader.read(4096).decode('utf8', 'replace')
            result.update(_parse_banner(head))
            reader.seek(max(0, reader.seek(0, 2) - 4096))
            diagnostic = reader.read().decode('utf8', 'replace').strip()
        tokens = re.search(r'tokens used\s+([\d,]+)', diagnostic)
        if tokens:
            meta['tokensUsed'] = int(tokens[1].replace(',', ''))
        if 'notSent' not in result:
            usage = dict(requests=1)
            if 'tokensUsed' in meta:
                usage['total'] = meta['tokensUsed']
            result['usage'] = usage
        if code:
            meta['diagnostic'] = diagnostic[-512:]
            return dict(result, error='codex_exit')
        need(len(summary) <= 4_000_000, 'size')
        summary = summary.decode('utf8', 'replace').strip()
        files, meta['ignoredChanges'] = sandbox.collect_outputs(directory, paths, baseline)
        value = files
        if not paths:
            try:
                value = json.loads(summary)
                dump(value).encode()
            except (ValueError, RecursionError):
                value = summary
        return dict(result, value=value, message=summary[:4096])
    except Refusal as exc:
        return dict(result, error=str(exc))
    except OSError as exc:
        meta['errno'] = exc.errno
        return dict(result, error='codex_exit')
    finally:
        sandbox.cleanup_sandbox(directory)
        sandbox.cleanup_sandbox(temp)
        sandbox.cleanup_sandbox(codex_home)

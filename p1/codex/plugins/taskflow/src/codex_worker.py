"""One ephemeral CLI session per approved lease."""
import ctypes
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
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
    args = [str(exe), 'exec', '--ephemeral', '--approve-for-me', '--json', '-C', str(directory)]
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


def _consume_event(ev, state, reported, emit):
    etype = ev.get('type')
    if not isinstance(etype, str):
        return False
    state['jsonl'] = True
    delta = {}
    if etype == 'thread.started' and isinstance(ev.get('thread_id'), str) and ev['thread_id']:
        tid = ev['thread_id'][:128]
        state['threadId'] = tid
        delta['threadId'] = tid
    elif etype == 'turn.started':
        state['turns'] += 1
        tid = ev.get('turn_id')
        turn_id = tid[:128] if isinstance(tid, str) and tid else f"turn-{state['turns']}"
        state['turnId'] = turn_id
        delta['turnId'] = turn_id
    elif etype == 'item.completed':
        item = ev.get('item')
        if isinstance(item, dict):
            itype = item.get('type')
            if itype == 'agent_message' and isinstance(item.get('text'), str):
                state['lastMessage'] = item['text']
            elif itype in ('command_execution', 'file_change', 'tool_call', 'mcp_tool_call', 'web_search'):
                state['toolCalls'] += 1
    elif etype == 'turn.completed':
        tid = ev.get('turn_id')
        if isinstance(tid, str) and tid:
            state['turnId'] = tid[:128]
            delta['turnId'] = state['turnId']
        u = ev.get('usage')
        if isinstance(u, dict):
            inp = u.get('input_tokens')
            cached = u.get('cached_input_tokens')
            out = u.get('output_tokens')
            if type(inp) is int and 0 <= inp < 10**14:
                state['usage']['input'] = state['usage'].get('input', 0) + inp
            if type(cached) is int and 0 <= cached < 10**14:
                state['usage']['cached'] = state['usage'].get('cached', 0) + cached
            if type(out) is int and 0 <= out < 10**14:
                state['usage']['output'] = state['usage'].get('output', 0) + out
    elif etype in ('error', 'turn.failed'):
        msg = ev.get('message') or (ev.get('error', {}) if isinstance(ev.get('error'), dict) else {}).get('message')
        if isinstance(msg, str) and msg:
            state['eventError'] = msg[:512]
    for field, key in (('model', 'observedModel'), ('effort', 'observedEffort')):
        val = ev.get(field)
        if isinstance(val, str) and 0 < len(val) <= 128 and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_./:+-]*', val):
            if reported.get(key) != val:
                delta[key] = val
    if delta:
        reported.update(delta)
        emit(dict(reported))
    return True


def _execute(args, directory, env, inp, err, cancel, timeout, result, initial_meta=None, on_update=None):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    handle = w.HANDLE(kernel.CreateJobObjectW(None, None))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    proc = None
    assigned = False
    reader = None
    state = dict(jsonl=False, turns=0, toolCalls=0, usage={}, raw=[], rawBytes=0, overflow=False, lastMessage='')

    def emit(payload):
        if on_update:
            try:
                on_update(payload)
            except Exception:
                pass

    try:
        limits = _Limits(flags=0x2000)
        if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        need(not cancel.is_set(), 'cancelled')
        # CREATE_SUSPENDED closes the spawn-to-assignment escape window.
        proc = subprocess.Popen(args, cwd=directory, env=env, stdin=inp,
                                stdout=subprocess.PIPE, stderr=err,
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
        if initial_meta:
            reported.update({k: v for k, v in initial_meta.items() if v})
        emit(dict(reported))

        def read_stdout():
            try:
                for raw_line in proc.stdout:
                    text = raw_line.decode('utf8', 'replace').strip()
                    if not text:
                        continue
                    consumed = False
                    if text.startswith('{'):
                        try:
                            ev = json.loads(text)
                            if isinstance(ev, dict) and isinstance(ev.get('type'), str):
                                consumed = _consume_event(ev, state, reported, emit)
                        except ValueError:
                            consumed = False
                    if not consumed:
                        state['rawBytes'] += len(raw_line)
                        if state['rawBytes'] > 4_000_000:
                            state['overflow'] = True
                        else:
                            state['raw'].append(text)
            except OSError:
                pass

        reader = threading.Thread(target=read_stdout, daemon=True)
        reader.start()
        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            remaining = deadline - time.monotonic()
            need(remaining > 0, 'timeout')
            need(not cancel.wait(min(.05, remaining)), 'cancelled')
        reader.join(2)
        for k in ('observedModel', 'observedEffort', 'threadId', 'turnId'):
            if k in reported:
                result[k] = reported[k]
        return proc.returncode, state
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
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
            if reader is not None:
                reader.join(1)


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
        default_model, default_effort = worker_discovery._codex_defaults()
        initial_meta = dict(
            observedModel=node.get('model') or default_model,
            observedEffort=node.get('effort') or default_effort,
        )
        args = _build_command(exe, directory, node)
        err_path = temp / 'stderr.log'
        with tempfile.TemporaryFile(dir=temp) as inp, err_path.open('wb') as err:
            inp.write(prompt.encode())
            inp.seek(0)
            code, state = _execute(args, directory, env, inp, err, cancel_event,
                                   node.get('timeoutSeconds', 300), result,
                                   initial_meta=initial_meta, on_update=on_update)
        meta['exitCode'] = code
        with err_path.open('rb') as reader:
            head = reader.read(4096).decode('utf8', 'replace')
            banner = _parse_banner(head)
            for k, v in banner.items():
                result[k] = v
            reader.seek(max(0, reader.seek(0, 2) - 4096))
            diagnostic = reader.read().decode('utf8', 'replace').strip()
        if state['jsonl']:
            if state.get('threadId'):
                meta['threadId'] = state['threadId']
            if state.get('turnId'):
                meta['turnId'] = state['turnId']
            if state['turns']:
                meta['turns'] = state['turns']
            if state['toolCalls']:
                meta['toolCalls'] = state['toolCalls']
        u = state['usage']
        if 'input' in u or 'output' in u:
            usage = dict(requests=max(1, state['turns']))
            if 'input' in u:
                usage['input'] = u['input']
            if 'cached' in u and ('input' not in u or u['cached'] <= u['input']):
                usage['cached'] = u['cached']
            if 'output' in u:
                usage['output'] = u['output']
            if 'input' in u and 'output' in u:
                usage['total'] = u['input'] + u['output']
                meta['tokensUsed'] = usage['total']
            if 'notSent' not in result:
                result['usage'] = usage
        else:
            tokens = re.search(r'tokens used\s+([\d,]+)', diagnostic)
            if tokens:
                meta['tokensUsed'] = int(tokens[1].replace(',', ''))
            if 'notSent' not in result:
                usage = dict(requests=max(1, state['turns']))
                if 'tokensUsed' in meta:
                    usage['total'] = meta['tokensUsed']
                result['usage'] = usage
        if code:
            meta['diagnostic'] = (state.get('eventError') or diagnostic)[-512:]
            return dict(result, error='codex_exit')
        if state['jsonl']:
            summary = state['lastMessage'].strip()
            need(len(summary.encode('utf8')) <= 4_000_000, 'size')
        else:
            need(not state['overflow'], 'size')
            summary = '\n'.join(state['raw']).strip()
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

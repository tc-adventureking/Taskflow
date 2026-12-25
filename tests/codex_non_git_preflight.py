"""Optional real Codex CLI smoke test; a loopback fixture rejects all requests.
No account credentials, paid models, host app state, or external API.
Run: py -3 -B tests/codex_non_git_preflight.py --codex-exe C:/path/codex.exe
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'p1/codex/plugins/taskflow/src'))
import codex_worker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--codex-exe', type=Path, required=True)
    exe = parser.parse_args().codex_exe.resolve(strict=True)
    requests = []

    class Fixture(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
            requests.append((self.path, data.get('model'),
                             self.headers.get('Authorization') == 'Bearer fixture-key'))
            body = json.dumps({'error': {'message': 'fixture intentionally rejects model generation',
                                          'type': 'invalid_request_error', 'code': 'fixture_stop'}}).encode()
            self.send_response(400)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.send_error(404)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # The fake home and child's TMP are siblings, and the sandbox is not
        # inside the source Git repository. Compare the same directory twice.
        with tempfile.TemporaryDirectory(prefix='taskflow-non-git-') as td:
            base = Path(td)
            work, home, temp = base/'sandbox', base/'fake-home', base/'tmp'
            for directory in (work, home, temp):
                directory.mkdir()
            config = [
                'model = "fixture-model"', 'model_provider = "fixture"',
                '[model_providers.fixture]', 'name = "Local fixture"',
                f'base_url = "http://127.0.0.1:{server.server_port}/v1"',
                'env_key = "TASKFLOW_TEST_API_KEY"', 'wire_api = "responses"',
                'request_max_retries = 0', 'stream_max_retries = 0',
                '[features]', 'apps = false', 'browser_use = false', 'computer_use = false',
            ]
            (home/'config.toml').write_text(chr(10).join(config)+chr(10), encoding='utf8')
            allowed = ('SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PATHEXT PROGRAMFILES PROGRAMFILES(X86) '
                       'PROGRAMDATA USERPROFILE HOMEDRIVE HOMEPATH LOCALAPPDATA APPDATA PATH').split()
            env = {k: os.environ[k] for k in allowed if k in os.environ}
            env.update(CODEX_HOME=str(home), TASKFLOW_TEST_API_KEY='fixture-key',
                       NO_PROXY='127.0.0.1,localhost', TEMP=str(temp), TMP=str(temp))
            args = codex_worker._build_command(exe, work, {'model': 'fixture-model'})

            def run(command):
                return subprocess.run(command, input='Return fixture, no tools.', encoding='utf8',
                                      errors='replace', capture_output=True, cwd=work, env=env,
                                      timeout=35, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

            old = run([a for a in args if a != '--skip-git-repo-check'])
            assert not requests and 'Not inside a trusted directory' in old.stderr+old.stdout, (old.stderr+old.stdout)[-1500:]
            fixed = run(args)
            assert requests and all(item == ('/v1/responses', 'fixture-model', True) for item in requests), (fixed.stderr+fixed.stdout)[-1500:]
            assert 'Not inside a trusted directory' not in fixed.stderr+fixed.stdout
            events = [json.loads(line) for line in fixed.stdout.splitlines() if line.startswith('{')]
            assert any(e.get('type') == 'thread.started' for e in events)
            assert any(e.get('type') == 'turn.started' for e in events)
            print('PASS: old command blocked before any request; new command starts a thread/turn and reaches local fixture.')
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()

"""On-disk engine regressions with isolated grants and loopback transport."""
import json, os, re, sqlite3, subprocess, sys, tempfile, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import manager24 as lab
import core, provider, workspace
from gates import detected

ROOT = Path(__file__).resolve().parents[1]
ENV = set('TF_ENABLE_MODEL TF_CHAT_PORT TF_CHAT_MODEL TF_CHAT_MODELS TF_CHAT_CATALOG TF_ENABLE_CODEX_WORKER TF_CODEX_BIN CODEX_HOME TF_ENABLE_AGENT_WORKER TF_AGENT_ENDPOINT TF_AGENT_MODEL TF_AGENT_MODELS TF_AGENT_API_KEY HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY SSL_CERT_FILE TF_TEST_ROOT'.split())


class BatchOne(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        for key in ENV:
            os.environ.pop(key, None)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root = self.tmp / 'work'
        root.mkdir()
        self.e = core.Engine(root, self.tmp / 'store', 'session')

    def propose(self, *nodes, **options):
        plan = dict(nodes=list(nodes) or [dict(id='x', who='manager', seconds=1, action=1)], **options)
        s = self.e.call('propose', dict(plan=plan))
        return dict(id=s['id'], v=s['v'])

    def test_view_zoom_bounds(self):
        ref = self.propose()
        position = dict(x=0, y=0, scroll=0, selected='x', expanded=[False]*4, xy={'x': [0, 0]})
        for sequence, z in enumerate((0.1, 0.15, 2.0)):
            with self.subTest(z=z):
                pos = dict(position, z=z)
                self.e.call('view_save', dict(ref, sequence=sequence, position=pos))
                self.assertEqual(self.e.call('view_load', ref), dict(sequence=sequence+1, position=pos))
        for z in (0.05, 2.1):
            with self.subTest(z=z), self.assertRaisesRegex(ValueError, 'view_invalid'):
                self.e.call('view_save', dict(ref, sequence=3, position=dict(position, z=z)))

    def test_hosts(self):
        config = json.loads((ROOT / 'p1/codex/plugins/taskflow/.mcp.json').read_bytes())
        js = (ROOT / 'windows/pack/dsh/index.js').read_text('utf8')
        allowed = re.search(r"const allowed=new Set\('([^']+)'\.split", js)[1].split()
        self.assertLessEqual(ENV, set(allowed))
        self.assertLessEqual(ENV, set(config['mcpServers']['taskflow']['env_vars']))
        self.assertFalse(core.routing.catalog()['enabled'])
        self.assertFalse(detected())

    def test_offline_codex_config(self):
        bundle = self.tmp / 'bundle'
        bundle.mkdir()
        installer = bundle / 'install.py'
        installer.write_bytes((ROOT / 'windows/install.py').read_bytes())
        (bundle / 'bundle.json').write_text(json.dumps({'version': 'fixture', 'sha256': {}}))
        dest = self.tmp / 'installed'
        subprocess.run([sys.executable, '-B', installer, 'install', dest,
                        '--workspace', self.tmp / 'work', '--data', self.tmp / 'data'],
                       check=True, stdout=subprocess.PIPE)
        active = json.loads((dest / 'install.json').read_bytes())['active']
        config = json.loads((dest / 'mcp.json').read_bytes())
        self.assertEqual(config, json.loads((dest / active / 'codex/.mcp.json').read_bytes()))
        server = config['mcpServers']['taskflow-rewrite']
        self.assertEqual(server['tool_timeout_sec'], 510)
        self.assertCountEqual(server['env_vars'], ENV)

    def grant(self, value, access='read'):
        store = self.e.store
        (store / '.taskflow-data').touch()
        script = self.tmp / 'tool.py'
        script.write_text(f'print({value})')
        opt = SimpleNamespace(tool='probe', script=script, action='grant-tool',
                              target=self.tmp / 'target', access=access, codex=None)

        def emit(path, data):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())

        return workspace.install(opt, dict(data=store, workspace=self.e.root), emit)

    def test_grant_change(self):
        before = self.grant(1)
        nodes = [dict(id=i, seconds=1, who='worker', tools=['workspace'],
                      workspace=dict(tool='probe', version=before['version'])) for i in ('a', 'b')]
        ref = self.propose(*nodes, authorizeWorkspace=True)
        after = self.grant(2)
        self.assertNotEqual(before['version'], after['version'])
        ctx = self.e.call('context', ref)
        self.assertEqual(ctx['workspaceTools'], [after])
        self.assertIn('decisionRequest', ctx)
        blocked = self.e.call('approve', ref)
        self.assertEqual(blocked['phase'], 'blocked')
        for result in (ctx, blocked):
            self.assertEqual(result['decision']['block'], 'tool_unavailable')
            self.assertEqual(result['decision']['affected'], ['a', 'b'])
        (self.e.store / 'trusted-tools' / (after['sha256'] + '.py')).write_text('pass')
        self.assertEqual(self.e.call('context', ref)['decision']['affected'], ['a', 'b'])

    def test_concurrent_reads(self):
        ref = self.propose()
        with self.e.ro() as db:
            self.assertEqual(db.execute('pragma journal_mode').fetchone()[0], 'wal')
            self.assertEqual(db.execute('pragma busy_timeout').fetchone()[0], 30000)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('delete from runs')
        ready = threading.Event()

        def writer():
            with self.e.tx() as db:
                self.assertEqual(db.execute('pragma busy_timeout').fetchone()[0], 30000)
                db.execute('delete from runs')
                ready.set()
                time.sleep(.5)

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(writer)
            try:
                self.assertTrue(ready.wait(3))
                for op in ('status', 'history', 'context', 'delivery', 'view_load'):
                    self.assertTrue(self.e.call(op, ref), op)
                self.assertEqual(self.e.call('history', {})[0]['id'], ref['id'])
                self.assertFalse(future.done())
            finally:
                future.result()

    def test_plan_gates(self):
        suite = dict(id='t', suite='smoke', case='Test.run')
        deep = 1
        for _ in range(41):
            deep = dict(op='add', args=[deep, 1])
        for reason, options in [
            ('test_capability', dict(tests=[suite])),
            ('scope', lab.check('unknown', 1)),
            ('scope', lab.check('file:other', 1)),
            ('duplicate', dict(required=['t', 't'])),
            ('missing_test', dict(required=['absent'])),
            ('missing_test', dict(required=['t'], tests=[suite, suite])),
            ('missing_test', dict(tests=[{}])),
            ('required', dict(required=[1])),
            ('tests', dict(tests=[1])),
            ('tests', dict(tests={})),
            ('depth', dict(tests=[dict(id='t', checks=[dict(expr=deep)])]))
        ]:
            with self.subTest(options=options), self.assertRaisesRegex(core.Refusal, '^'+reason+'$'):
                self.propose(**options)
        os.environ['TF_TEST_ROOT'] = str(self.tmp / 'suites')
        for invalid in [dict(suite, suite='../x'), dict(suite, case='run')]:
            with self.assertRaisesRegex(core.Refusal, 'test_identity'):
                self.propose(tests=[invalid])
        self.assertEqual(self.e.call('history', {}), [])
        self.propose(**lab.check('x', 1))

    def test_budget_recovery(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(dict(lab.answer()[1], model=request['model'])).encode())

        server = self.enterContext(HTTPServer(('127.0.0.1', 0), Handler, bind_and_activate=False))
        server.server_bind()  # Reserve the port without listening.
        os.environ.update(TF_ENABLE_MODEL='1', TF_CHAT_PORT=str(server.server_port), TF_CHAT_MODEL='jade')
        node = lab.worker()
        self.assertEqual(provider.request({}, node), dict(error='model_transport', notSent=True))
        with patch.object(provider.http.client.HTTPConnection, 'request', side_effect=ConnectionResetError):
            self.assertEqual(provider.request({}, node), dict(error='model_transport', usage=dict(requests=1)))
        ref = self.propose(node, authorizeModels=True, budget=1)
        queue = []

        def deferred(target, args, daemon):
            return SimpleNamespace(start=lambda: queue.append((target, args)))

        def dispatch(op):
            with patch.object(core, 'threading', SimpleNamespace(Thread=deferred)):
                self.e.call(op, ref)
                target, args = queue.pop()
                target(*args)
            return self.e.call('status', ref)

        failed = dispatch('approve')
        self.assertEqual(failed['phase'], 'repair')
        self.assertTrue(failed['attempts'][0]['notSent'])
        self.assertEqual(failed['usage'], [])
        server.server_activate()
        server.timeout = 5
        with ThreadPoolExecutor(1) as pool:
            response = pool.submit(server.handle_request)
            recovered = dispatch('retry')
            response.result()
        self.assertEqual(recovered['phase'], 'review')
        self.assertEqual(recovered['meter']['reported']['credits'], 1)
        self.assertEqual(len(recovered['usage']), 1)


if __name__ == '__main__':
    unittest.main()

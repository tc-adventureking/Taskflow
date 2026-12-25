"""Threaded loopback OpenAI fixture. No live model or CLI."""
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'p1/codex/plugins/taskflow/src'))
import agent_worker
import core
import server
import worker_discovery as discovery
import test_v1_1_codex_worker as cli


def node(key='a', model='one', **kw):
    return dict(dict(id=key, task=key, model=model, provider='agent', who='worker',
                     files=[key], seconds=10), **kw)


def calls(*items):
    tools = [dict(id=str(i), type='function', function=dict(name=name, arguments=json.dumps(args)))
             for i, (name, args) in enumerate(items)]
    return dict(finish_reason='tool_calls', message=dict(role='assistant', tool_calls=tools))


def stop(text='{"ok":true}'):
    return dict(finish_reason='stop', message=dict(role='assistant', content=text))


LIST = calls(('list_files', {}))
FINISH = calls(('finish', dict(summary='done')))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        test = self.server.test
        start = time.monotonic()
        task = json.loads(body['messages'][1]['content'])['task']
        turn = sum(m['role'] == 'assistant' for m in body['messages'])
        test.requests.append((task, turn, body, self.headers.get('Authorization'), self.path))
        choice = test.reply(task, turn)
        usage = dict(prompt_tokens=3, completion_tokens=2, prompt_tokens_details=dict(cached_tokens=1),
                     total_tokens=5, credits=1)
        data = dict(model=body['model'], choices=[choice], usage=usage)
        test.modify(data, turn)
        payload = json.dumps(data).encode()
        test.times.append((task, start, time.monotonic()))
        self.send_response(test.status)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class Test(unittest.TestCase):
    start, call, wait = cli.Test.start, cli.Test.call, cli.Test.wait
    status = 200

    def setUp(self):
        cli.Test.setUp(self)
        self.requests, self.times = [], []
        http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        http.test = self
        self.addCleanup(http.server_close)
        threading.Thread(target=http.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(http.shutdown)
        self.url = f'http://127.0.0.1:{http.server_port}/v1/chat/completions'
        env = self.enterContext(patch.dict(os.environ, TF_ENABLE_CODEX_WORKER='0', TF_ENABLE_MODEL='1',
                                          TF_CHAT_PORT=str(http.server_port), TF_CHAT_MODEL='one',
                                          TF_ENABLE_AGENT_WORKER='1', TF_AGENT_API_KEY='private'))
        for k in ('TF_CHAT_CATALOG', 'TF_CHAT_MODELS', 'TF_AGENT_MODELS', 'TF_AGENT_MODEL', 'TF_AGENT_ENDPOINT'):
            env.pop(k, None)

    def endpoint(self):
        os.environ.update(TF_AGENT_ENDPOINT=self.url, TF_AGENT_MODELS=json.dumps(
            [dict(model='one'), dict(model='two', efforts=['high']), dict(model='off', available=False)]))

    def reply(self, task, turn):
        return LIST

    def modify(self, data, turn):
        pass

    def test_discovery(self):
        self.assertEqual(discovery.agent_info()['source'], 'chat_loopback')
        self.assertEqual(discovery.resolve_agent_endpoint(), self.url)
        self.endpoint()
        os.environ['TF_AGENT_ENDPOINT'] = 'https://user:password@localhost/path?token=secret'
        info = discovery.discover()['agent']
        self.assertEqual(info['source'], 'endpoint')
        self.assertEqual(info['models'], ['one', 'two'])
        self.assertNotRegex(str(info), 'private|password|secret|localhost')
        for url in ('', 'ftp://localhost', 'http:///x', 'https://a:99999', 'http://a b', 'http://a\nb'):
            os.environ['TF_AGENT_ENDPOINT'] = url
            self.assertEqual(discovery.agent_info()['reason'], 'invalid_endpoint')
            self.assertIsNone(discovery.resolve_agent_endpoint())
        self.endpoint()
        os.environ['TF_AGENT_MODELS'] = '[{"model":" bad"}]'
        self.assertFalse(discovery.agent_info()['available'])
        del os.environ['TF_AGENT_MODELS']
        os.environ['TF_AGENT_MODEL'] = 'single'
        self.assertEqual(discovery.agent_info()['models'], ['single'])
        os.environ['TF_ENABLE_AGENT_WORKER'] = '0'
        self.assertEqual(discovery.agent_info()['reason'], 'disabled')
        self.start(node())
        self.assertEqual(self.wait('blocked')['error'], 'agent_unavailable')
        self.assertFalse(self.requests)

    def test_concurrency(self):
        self.endpoint()
        for name in 'ab':
            (self.root/name).write_text('old')
        def reply(task, turn):
            time.sleep(.2)
            write = ('write_file', dict(path='a', content='A')) if task == 'a' else (
                'patch_file', dict(path='b', find='old', replace='B'))
            return [LIST, calls(('read_file', dict(path=task))), calls(write), FINISH][turn]
        self.reply = reply
        start = time.monotonic()
        self.start(node(), node('b', 'two', effort='high'), explicit='multi')
        s = self.wait()
        elapsed = time.monotonic() - start
        serial = sum(end-begin for _, begin, end in self.times)
        print(f'parallel {elapsed:.3f}s, serial HTTP time {serial:.3f}s')
        self.assertLess(elapsed, serial)
        self.assertTrue(any(x != y and max(a,c) < min(b,d) for x,a,b in self.times for y,c,d in self.times))
        for task, turn, body, auth, path in self.requests:
            self.assertEqual(auth, 'Bearer private')
            self.assertEqual(path, '/v1/chat/completions')
            self.assertEqual(len(body['tools']), 5)
            if turn == 2:
                self.assertEqual(json.loads(body['messages'][-1]['content'])['content'], 'old')
            if task == 'b':
                self.assertEqual(body['reasoning_effort'], 'high')
        for name in 'ab':
            self.assertEqual(s['done'][name]['files'][name], name.upper())
            self.assertEqual((self.root/name).read_text(), 'old')
        self.assertEqual(s['meter']['reported']['requests'], 8)

    def test_boundary(self):
        (self.root/'.env.dev').write_text('sensitive value')
        (self.root/'a').write_text('old')
        self.reply = lambda task, turn: [calls(
            ('write_file', dict(path='unowned.txt', content='bad')),
            ('patch_file', dict(path='../escape.py', find='x', replace='y')),
            ('read_file', dict(path='.env.dev')),
            ('write_file', dict(path='a', content='new'))), FINISH][turn]
        self.start(node())
        s = self.wait()
        self.assertIsNone(self.requests[0][3])
        errors = [json.loads(m['content']).get('error') for m in self.requests[1][2]['messages'] if m['role']=='tool']
        self.assertEqual(errors, ['path_not_declared', 'path_not_declared', 'sensitive', None])
        self.assertNotIn('sensitive value', str(self.requests))
        self.assertEqual(s['attempts'][0]['workerMeta']['blockedWrites'], ['unowned.txt', '../escape.py'])
        self.assertFalse(list(self.store.rglob('sandbox')))
        self.assertEqual((self.root/'a').read_text(), 'old')
        self.call('merge', revision=s['revision'])
        self.assertEqual((self.root/'a').read_text(), 'new')
        self.assertEqual({p.name for p in self.root.iterdir()}, {'a', '.env.dev'})
        self.call('rollback')
        self.assertEqual((self.root/'a').read_text(), 'old')

    def test_unrelated_chat_file_not_visible(self):
        (self.root/'a').write_text('approved')
        (self.root/'unrelated.txt').write_text('private chat text')
        self.reply=lambda task,turn: [calls(
            ('read_file',dict(path='unrelated.txt')),
            ('write_file',dict(path='a',content='new'))),FINISH][turn]
        self.start(node())
        self.wait()
        responses=[json.loads(m['content']) for m in self.requests[1][2]['messages'] if m['role']=='tool']
        self.assertTrue(responses[0].get('error'))
        self.assertNotIn('private chat text',str(self.requests))

    def test_upstream(self):
        (self.root/'a').write_text('stale')
        def reply(task, turn):
            if task == 'c':
                return [calls(*[('read_file', dict(path=k)) for k in 'ab']), stop()][turn]
            return [calls(('write_file', dict(path=task, content=task.upper()))), FINISH][turn]
        self.reply = reply
        self.start(node(), node('b', needs=['a']), node('c', needs=['b'], files=[], kind='research'))
        self.assertEqual(self.wait()['done']['c']['value'], {'ok': True})
        self.assertEqual([json.loads(m['content'])['content'] for m in self.requests[-1][2]['messages']
                          if m['role']=='tool'], ['A', 'B'])
        self.assertEqual((self.root/'a').read_text(), 'stale')

    def test_turns_recovery(self):
        self.endpoint()
        self.start(node(maxTurns=2))
        for count, opts in [(2, dict(maxTurns=1)), (1, dict(model='two')), (1, dict(edits={'a':'fixed'}))]:
            s = self.wait('repair')
            failure = s['decisionRequest']['failures'][-1]
            self.assertEqual(failure['error'], 'agent_max_turns')
            u = s['usage'][-1]
            self.assertEqual([u[k] for k in ('requests','input','cached','output','total','credits')],
                             [count*x for x in (1,3,1,2,5,1)])
            self.assertTrue(u['final'])
            self.s = self.call('recover', node='a', ticket=failure['ticket'], reason='fix',
                               action='takeover' if 'edits' in opts else 'upgrade', **opts)
            self.assertEqual(self.s['phase'], 'approval')
            self.call('approve')
        s = self.wait()
        self.assertNotIn('maxTurns', s['plan']['nodes'][0])
        self.assertEqual(s['done']['a']['files']['a'], 'fixed')
        self.assertEqual(self.requests[-1][2]['model'], 'two')

    def test_budget(self):
        self.endpoint()
        self.start(node(credits=1, fallbacks=[dict(model='two', credits=1)]), budget=1.5)
        s = self.wait('budget')
        self.assertEqual(s['error'], 'budget_exceeded')
        self.assertEqual(len(s['attempts']), 1)
        self.assertEqual(s['meter']['reported']['credits'], 2)
        self.assertEqual(s['attempts'][0]['workerMeta'], dict(turns=2, toolCalls=1, blockedWrites=[], ignoredChanges=[], sandboxFiles=0))

    def test_missing_credits(self):
        self.modify = lambda data, turn: data['usage'].pop('credits') if turn == 1 else None
        self.start(node(maxTurns=3))
        u = self.wait('repair')['usage'][0]
        self.assertFalse(u.get('final'))
        self.assertEqual(u['requests'], 3)

    def cancel(self, op, phase):
        received, release = threading.Event(), threading.Event()
        def reply(task, turn):
            if turn:
                received.set()
                release.wait(3)
            return LIST
        self.reply = reply
        self.start(node('agent-1'))
        self.assertTrue(received.wait(3))
        host = self.e if op == 'stop' else core.Engine(self.root, self.store, 'test')
        host.call(op, dict(id=self.s['id'], v=1, node='agent-1', confirm=True))
        release.set()
        s = self.wait(phase)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(s['attempts'][0]['workerMeta']['toolCalls'], 1)
        self.assertFalse(self.e._cancels)
        self.assertFalse(list(self.store.rglob('sandbox')))

    def test_stop(self):
        self.cancel('stop', 'stopped')

    def test_peer_hold(self):
        self.cancel('hold', 'held')

    def test_validation(self):
        with self.assertRaisesRegex(core.Refusal, 'model_authorization'):
            self.e.call('start', dict(nodes=[node()]))
        for turns, provider in [(0,'agent'), (25,'agent'), (True,'agent'), (1,'chat'), (1,'codex')]:
            with self.assertRaisesRegex(core.Refusal, 'max_turns_bounds' if provider=='agent' else 'max_turns_scope'):
                self.e.call('start', dict(nodes=[node(provider=provider, maxTurns=turns)]))
        self.assertFalse(self.requests)

    def test_protocol(self):
        for status, change, error in [(429, {}, 'model_http_429'), (200, dict(model='other'), 'model_mismatch'),
                                      (200, dict(model='one-2025-03-24'), 'model_mismatch'),
                                      (200, dict(usage={'credits':True}), 'invalid_usage')]:
            self.status = status
            self.modify = lambda data, turn: data.update(change)
            result = agent_worker.run_agent_task(self.root, self.store, 'r', 'a', node(), {}, {}, threading.Event())
            self.assertEqual(result['error'], error)
        self.status = 200
        self.endpoint()
        for snap in ('one-2025-03-24', 'one-20250324', 'one-v2', 'one-latest', 'openai/one-2025-03-24'):
            self.modify = lambda data, turn, m=snap: data.update(model=m)
            self.reply = lambda task, turn: stop('ok')
            result = agent_worker.run_agent_task(self.root, self.store, 'r', 'ok-'+snap.replace('/','_'),
                                                 node(files=[]), {}, {}, threading.Event())
            self.assertNotIn('error', result, snap)
        for bad in ('one-mini', 'one-nano', 'two'):
            self.modify = lambda data, turn, m=bad: data.update(model=m)
            self.reply = lambda task, turn: stop('ok')
            result = agent_worker.run_agent_task(self.root, self.store, 'r', 'bad-'+bad,
                                                 node(files=[]), {}, {}, threading.Event())
            self.assertEqual(result['error'], 'model_mismatch', bad)

    def test_unsent(self):
        event = threading.Event()
        args = (self.root, self.store, 'run', 'attempt', node(), {}, {}, event)
        result = agent_worker.run_agent_task(*args, budget_limit=0)
        self.assertEqual(result['error'], 'budget_exceeded')
        self.assertEqual(result['usage']['requests'], 0)
        with patch('http.client.HTTPConnection.connect', side_effect=ConnectionRefusedError):
            result = agent_worker.run_agent_task(*args)
        self.assertEqual(result['error'], 'model_transport')
        self.assertTrue(result['notSent'])
        event.set()
        result = agent_worker.run_agent_task(*args)
        self.assertEqual(result['error'], 'cancelled')
        self.assertTrue(result['notSent'])
        self.assertFalse(self.requests)

    def test_fallback(self):
        self.endpoint()
        self.reply = lambda task, turn: LIST if len(self.requests) == 1 else stop('plain text')
        self.start(node(files=[], kind='research', maxTurns=1, fallbacks=[dict(model='two')]))
        s = self.wait()
        self.assertEqual(s['done']['a']['value'], 'plain text')
        self.assertEqual([a['model'] for a in s['attempts']], ['one', 'two'])

    def test_tool_bounds(self):
        directory = self.base/'private'
        directory.mkdir()
        meta = dict(blockedWrites=[])
        def tool(name, **args):
            return agent_worker._tool(directory, ['a'], meta, name, dict(path='a', **args))
        self.assertTrue(tool('write_file', content='aa\nsecond\n'+'界'*24000)['ok'])
        self.assertEqual(tool('read_file', start=2, count=1)['content'], 'second\n')
        self.assertLessEqual(len(tool('read_file')['content'].encode()), 65536)
        for find, error in [('a','find_not_unique'), ('absent','find_not_found')]:
            self.assertEqual(tool('patch_file', find=find, replace='x')['error'], error)
        self.assertEqual(tool('write_file', content='x'*4_000_001)['error'], 'size')
        denied = agent_worker._tool(directory, [], meta, 'write_file', dict(path='a', content='bad'))
        self.assertEqual(denied['error'], 'path_not_declared')
        self.assertEqual(meta['blockedWrites'], ['a'])
        self.assertEqual(tool('read_file', count=1)['content'], 'aa\n')
        self.assertTrue(agent_worker._tool(directory, ['outputs/report.txt'], meta, 'write_file',
                                           dict(path='outputs/report.txt', content='ok'))['ok'])

    def test_manifest(self):
        self.assertEqual(json.loads((ROOT/'windows/pack/dsh/tools.json').read_bytes()),
                         [server.tool(k) for k in server.ops])

    def test_nonaligned_and_reasoning_usage(self):
        def modify(data, turn):
            if turn == 0:
                data['usage'] = dict(prompt_tokens=10, completion_tokens=5, total_tokens=25, credits=1)
            else:
                data['usage'] = dict(prompt_tokens=8, total_tokens=12, credits=1)
        self.modify = modify
        self.reply = lambda task, turn: [LIST, calls(('write_file', dict(path='a', content='A'))), FINISH][turn]
        self.start(node())
        s = self.wait('review')
        self.assertEqual(s['done']['a']['files']['a'], 'A')
        u = s['usage'][-1]
        self.assertEqual(u['requests'], 3)
        self.assertEqual(u['input'], 26)
        self.assertNotIn('total', u)

    def test_blocking_http_cancel_fast(self):
        entered, unblock = threading.Event(), threading.Event()
        def reply(task, turn):
            entered.set()
            unblock.wait(30)
            return FINISH
        self.reply = reply
        self.start(node('agent-slow'))
        self.assertTrue(entered.wait(3))
        t0 = time.monotonic()
        self.call('stop', confirm=True)
        s = self.wait('stopped')
        elapsed = time.monotonic() - t0
        unblock.set()
        self.assertLess(elapsed, 1.5, f'stop took {elapsed:.2f}s while HTTP blocked')
        self.assertEqual(s['phase'], 'stopped')
        self.assertFalse(s['draining'])

    def test_observer_guard_and_context_compaction(self):
        self.reply = lambda task, turn: stop('{"ok":true}')
        plan = dict(
            authorizeModels=True,
            nodes=[node('obs', files=[], kind='verify', maxTurns=6, timeoutSeconds=90,
                        tests=[dict(id='t1', checks=[dict(expr=dict(op='read', key='self'), expected={'ok': True})])],
                        required=['t1'])],
        )
        s = self.e.call('propose', dict(plan=plan))
        for field, val in [('maxTurns', 2), ('timeoutSeconds', 30)]:
            weak = json.loads(json.dumps(plan))
            weak['nodes'][0][field] = val
            with self.assertRaisesRegex(core.Refusal, 'weakened'):
                self.e.call('revise', dict(id=s['id'], v=s['v'], plan=weak))
        msgs = [dict(role='system', content='s'), dict(role='user', content='u')]
        for i in range(6):
            msgs.append(dict(role='tool', tool_call_id=str(i), content='x' * 60_000))
            agent_worker._compact_messages(msgs, max_bytes=120_000)
        self.assertLessEqual(len(core.dump(msgs).encode()), 120_000)
        self.assertTrue(any('earlier_tool_output_omitted' in m['content'] for m in msgs if m['role'] == 'tool'))

    def test_cancel_during_connect_sends_no_post(self):
        in_connect, release_connect = threading.Event(), threading.Event()
        cancel = threading.Event()
        orig_connect = agent_worker.http.client.HTTPConnection.connect
        def slow_connect(conn):
            in_connect.set()
            release_connect.wait(5)
            return orig_connect(conn)
        result = {}
        with patch.object(agent_worker.http.client.HTTPConnection, 'connect', slow_connect):
            t = threading.Thread(target=lambda: result.update(agent_worker.run_agent_task(
                self.root, self.store, 'rc', 'ac', node(), {}, {}, cancel)))
            t.start()
            self.assertTrue(in_connect.wait(3))
            cancel.set()
            time.sleep(0.15)
            release_connect.set()
            t.join(5)
        self.assertEqual(result.get('error'), 'cancelled')
        self.assertTrue(result.get('notSent'))
        self.assertEqual(self.requests, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)

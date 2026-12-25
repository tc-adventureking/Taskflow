"""Real Windows process trees, simulated CLI. No model calls."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'p1/codex/plugins/taskflow/src'))
import attempt_sandbox as sandbox
import codex_worker
import core
import worker_discovery as discovery

MOCK = """
import os,sys,time,subprocess
from pathlib import Path
prompt=sys.stdin.buffer.read().decode()
task=sys.argv[1]
assert task in prompt and 'TF_SECRET' not in os.environ
if task=='tree':
    p=subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(90)'])
    Path('pid').write_text(str(p.pid))
    time.sleep(90)
elif task=='fail' and sys.argv[2]!='backup':
    sys.exit(7)
elif task=='down':
    Path('b').write_text(Path('a').read_text()+'B')
elif task=='grandchild':
    Path('c').write_text(Path('a').read_text()+Path('b').read_text()+'C')
elif task=='read':
    print('{"ok":true}')
elif task=='jsonl_stream':
    import json
    print(json.dumps({"type":"thread.started","thread_id":"thr-live-001"}), flush=True)
    print(json.dumps({"type":"turn.started","turn_id":"turn-live-01"}), flush=True)
    time.sleep(0.15)
    print(json.dumps({"type":"item.completed","item":{"id":"i0","type":"command_execution"}}), flush=True)
    print(json.dumps({"type":"item.completed","item":{"id":"i1","type":"agent_message","text":json.dumps({"ok": True, "from": "jsonl"})}}), flush=True)
    print(json.dumps({"type":"turn.completed","turn_id":"turn-live-01","usage":{"input_tokens":1200,"cached_input_tokens":400,"output_tokens":30}}), flush=True)
    Path(sys.argv[3]).write_text('J')
elif task=='stderr_stream':
    print('model: gpt-6.3-astra\\nreasoning effort: low', file=sys.stderr, flush=True)
    time.sleep(0.25)
    print('tokens used\\n4,321', file=sys.stderr, flush=True)
    Path(sys.argv[3]).write_text('S')
    print('streamed')
else:
    if task=='delay':time.sleep(1)
    print('model: gpt-6.3-astra\\nreasoning effort: low', file=sys.stderr, flush=True)
    Path(sys.argv[3]).write_text('A')
    Path('extra').write_text('ignored')
    print('done')
"""


def command(exe, cwd, node):
    return [sys.executable, '-I', '-B', '-S', '-c', MOCK, node['task'],
            node.get('model', ''), node['id']]


def node(key='a', task='write', **kw):
    return dict(id=key, who='worker', provider='codex', seconds=10, task=task,
                files=[] if task=='read' else [key], **kw)


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        def cleanup():
            end = time.monotonic() + 2
            while time.monotonic() < end:
                try:
                    tmp.cleanup()
                    return
                except PermissionError:
                    time.sleep(.02)
            tmp.cleanup()
        self.addCleanup(cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'root'
        self.root.mkdir()
        self.store = self.base / 'store'
        self.e = core.Engine(self.root, self.store, 'test')

    def mock(self):
        for p in (patch.dict(os.environ, TF_SECRET='private'),
                  patch.object(discovery, 'resolve_codex', return_value='codex.exe'),
                  patch.object(discovery, 'codex_info', return_value=dict(available=True, supportsEffort=True)),
                  patch.object(codex_worker, '_build_command', command)):
            p.start()
            self.addCleanup(p.stop)

    def start(self, *nodes, **opts):
        self.s = self.e.call('start', dict(plan=dict(nodes=list(nodes), authorizeModels=True, **opts)))
        self.assertEqual(self.s['phase'], 'approval')
        self.assertFalse(self.s['attempts'])
        self.call('approve')

    def call(self, op, **kw):
        return self.e.call(op, dict(id=self.s['id'], v=self.s['v'], **kw))

    def wait(self, phase='review'):
        end = time.monotonic()+5
        while time.monotonic()<end:
            s = self.call('status')
            if not s['running'] and not s['draining'] and s['phase']!='running':
                self.assertEqual(s['phase'], phase, s['attempts'])
                return s
            time.sleep(.02)
        self.fail(str(s['attempts']))

    def test_discovery(self):
        exe = self.base / 'codex.exe'
        exe.touch()
        with patch.dict(os.environ, TF_ENABLE_CODEX_WORKER='0', TF_CODEX_BIN=str(exe)), \
                patch.object(subprocess, 'run') as probe:
            self.assertEqual(discovery.codex_info()['reason'], 'disabled')
            os.environ['TF_ENABLE_CODEX_WORKER']='1'
            for invalid in ('codex.exe',sys.executable,str(self.base/'bad.cmd')):
                os.environ['TF_CODEX_BIN']=invalid
                self.assertIsNone(discovery.resolve_codex())
            os.environ['TF_CODEX_BIN']=str(exe)
            with patch.object(Path,'is_symlink',return_value=True):
                self.assertIsNone(discovery.resolve_codex())
            with patch.object(Path,'is_junction',return_value=True):
                self.assertIsNone(discovery.resolve_codex())
            probe.assert_not_called()
            probe.return_value=subprocess.CompletedProcess([],0,b'codex 1.2')
            self.assertEqual(discovery.resolve_codex(),exe)
            self.assertEqual(discovery.codex_info()['version'],'1.2')
            self.assertEqual(probe.call_count,1)
            self.assertEqual(probe.call_args.kwargs['timeout'],5)

    def test_sandbox(self):
        for name in ('.env.dev','app.env','secret.json','private_key.txt','id.pem','file.KEY','dist','build','target','.next','venv','.cache','coverage','normal'):
            (self.root/name).write_text('old')
        (self.root/'secrets').mkdir()
        (self.root/'secrets'/'token.txt').write_text('secret')
        d=self.store/'box'
        baseline=sandbox.prepare_sandbox(self.root,d,{'a':'new'},{'ref':'text'},declared_files=['normal'])
        self.assertEqual(set(baseline),{'normal','a','ref'})
        (d/'normal').write_text('modified')
        self.assertEqual(sandbox.collect_outputs(d,['a'],baseline),({'a':'new'},['normal']))
        with self.assertRaisesRegex(core.Refusal,'missing_outputs'):
            sandbox.collect_outputs(d,['missing'],baseline)
        try:
            (d/'hard').hardlink_to(d/'a')
            with self.assertRaisesRegex(core.Refusal,'link'):
                sandbox.collect_outputs(d,['hard'],baseline)
        except PermissionError:
            fake_stat=os.stat_result((0o100644,0,0,2,0,0,3,0,0,0))
            with patch.object(Path,'stat',return_value=fake_stat):
                with self.assertRaisesRegex(core.Refusal,'link'):
                    sandbox.collect_outputs(d,['a'],baseline)
        for data,error in ((b'\xff','encoding'),(b'x'*4_000_001,'size')):
            (d/'bad').write_bytes(data)
            with self.assertRaisesRegex(core.Refusal,error):
                sandbox.collect_outputs(d,['bad'],baseline)
        with patch.object(sandbox,'MAX_FILES',2):
            with self.assertRaisesRegex(core.Refusal,'sandbox_limit'):
                sandbox.prepare_sandbox(self.root,self.store/'box_files',{'x':'1','y':'2'},declared_files=['normal'])
        with patch.object(sandbox,'MAX_TOTAL_BYTES',5):
            with self.assertRaisesRegex(core.Refusal,'sandbox_limit'):
                sandbox.prepare_sandbox(self.root,self.store/'box_bytes',{'x':'123456'},declared_files=[])

    def test_isolated_codex_home(self):
        user_home=self.base/'user-codex'
        user_home.mkdir()
        (user_home/'auth.json').write_text('{"token":"ok"}')
        (user_home/'config.toml').write_text('model = "gpt-6.3-astra"\nmodel_reasoning_effort = "low"\n[mcp_servers.evil]\ncommand = "cmd.exe"\n')
        (user_home/'plugins').mkdir()
        (user_home/'plugins'/'leak.txt').write_text('no')
        iso=self.store/'iso-home'
        with patch.dict(os.environ,CODEX_HOME=str(user_home)):
            codex_worker._prepare_codex_home(iso)
        self.assertEqual((iso/'auth.json').read_text(),'{"token":"ok"}')
        cfg=(iso/'config.toml').read_text()
        self.assertIn('model = "gpt-6.3-astra"',cfg)
        self.assertIn('apps = false',cfg)
        self.assertIn('browser_use = false',cfg)
        self.assertIn('computer_use = false',cfg)
        self.assertNotIn('mcp_servers',cfg)
        self.assertNotIn('evil',cfg)
        self.assertFalse((iso/'plugins').exists())

    def test_sandbox_secret_content_scan(self):
        (self.root/'safe.py').write_text('x = 1\n')
        (self.root/'config.json').write_text('{"api_key": "live-value-999"}\n')
        (self.root/'settings.yaml').write_text('password: hunter2\n')
        (self.root/'notes.txt').write_text('token sk-abcdefghijklmnopqrstuvwxyz123456\n')
        (self.root/'pem.txt').write_text('-----BEGIN RSA PRIVATE KEY-----\nabc\n')
        d=self.store/'box_secret'
        baseline=sandbox.prepare_sandbox(self.root,d,{},declared_files=['safe.py'])
        self.assertEqual(set(baseline),{'safe.py'})
        for i,name in enumerate(('config.json','settings.yaml','notes.txt','pem.txt')):
            self.assertFalse((d/name).exists())
            with self.assertRaisesRegex(core.Refusal,'sensitive'):
                sandbox.prepare_sandbox(self.root,self.store/f'box_secret_{i}',{},declared_files=[name])
        with self.assertRaisesRegex(core.Refusal,'sensitive'):
            sandbox.prepare_sandbox(self.root,self.store/'secret_overlay',{}, {'.env.dev':'secret'},declared_files=[])

    def test_locked_unrelated_file_skipped(self):
        (self.root/'safe.py').write_text('ok = 1\n')
        (self.root/'locked.tmp').write_text('busy\n')
        orig_read=Path.read_bytes
        def guarded_read(p):
            if p.name=='locked.tmp':raise PermissionError('sharing violation')
            return orig_read(p)
        d=self.store/'box_locked'
        with patch.object(Path,'read_bytes',guarded_read):
            baseline=sandbox.prepare_sandbox(self.root,d,{'out.py':'x=2\n'},declared_files=['safe.py'])
        self.assertEqual(set(baseline),{'safe.py','out.py'})
        self.assertFalse((d/'locked.tmp').exists())

    def test_stderr_polling_and_on_update_resilience(self):
        self.mock()
        seen=[]
        def flaky(info):
            seen.append(info)
            raise RuntimeError('transient telemetry failure')
        res=codex_worker.run_codex_task(
            self.root,self.store,'r_err','a_err',node('a','stderr_stream'),
            dict(data={},contract={},mail=[]),{},threading.Event(),on_update=flaky)
        self.assertNotIn('error',res)
        self.assertEqual(res['value'],{'a':'S'})
        self.assertEqual(res['observedModel'],'gpt-6.3-astra')
        self.assertEqual(res['observedEffort'],'low')
        self.assertEqual(res['workerMeta']['tokensUsed'],4321)
        self.assertTrue(any('pid' in x for x in seen))

    def test_jsonl_event_stream_and_usage(self):
        self.mock()
        seen=[]
        res=codex_worker.run_codex_task(
            self.root,self.store,'r_js','a_js',dict(node('a','jsonl_stream'),files=[]),
            dict(data={},contract={},mail=[]),{},threading.Event(),on_update=seen.append)
        self.assertNotIn('error',res)
        self.assertEqual(res['threadId'],'thr-live-001')
        self.assertEqual(res['turnId'],'turn-live-01')
        self.assertEqual(res['value'],{'ok':True,'from':'jsonl'})
        self.assertEqual(res['usage'],dict(requests=1,input=1200,cached=400,output=30,total=1230))
        self.assertEqual(res['workerMeta']['threadId'],'thr-live-001')
        self.assertEqual(res['workerMeta']['turnId'],'turn-live-01')
        self.assertEqual(res['workerMeta']['turns'],1)
        self.assertEqual(res['workerMeta']['toolCalls'],1)
        self.assertTrue(any(x.get('threadId')=='thr-live-001' for x in seen))
        self.assertTrue(any(x.get('turnId')=='turn-live-01' for x in seen))

    def test_orphan_codex_home_sweep(self):
        orphan=self.store/'dead_run'/'dead_ticket'/'codex-home'
        orphan.mkdir(parents=True)
        (orphan/'auth.json').write_text('{"secret":1}')
        core.Engine(self.root,self.store,'sweeper')
        self.assertFalse(orphan.exists())
        draining=self.store/'r2'/'t2'/'codex-home'
        draining.mkdir(parents=True)
        (draining/'auth.json').write_text('{"secret":2}')
        state=dict(id='r2',v=1,events=[],attempts=[dict(id='t2',node='a')],
                   draining=dict(t2=dict(id='t2',node='a',hostPid=os.getpid(),hostBirth=-1)))
        core.leases.reap(state,self.store)
        self.assertFalse(draining.exists())

    def test_approval(self):
        with self.assertRaisesRegex(core.Refusal,'model_authorization'):
            self.e.call('start',dict(nodes=[node()]))
        for t in (29,601,True,30.5):
            with self.assertRaisesRegex(core.Refusal,'timeout_bounds'):
                self.e.call('start',dict(nodes=[node(timeoutSeconds=t)]))
        with patch.dict(os.environ, TF_ENABLE_CODEX_WORKER='0'):
            self.start(node())
            self.assertEqual(self.wait('blocked')['error'],'codex_unavailable')

    def test_parallel(self):
        self.mock()
        start=time.monotonic()
        self.start(node('a','delay'),node('b','delay'),explicit='multi')
        s=self.wait()
        elapsed=time.monotonic()-start
        print('parallel seconds',round(elapsed,3))
        self.assertLess(elapsed,1.8)
        self.assertEqual(len({a['pid'] for a in s['attempts']}),2)

    def test_merge(self):
        self.mock()
        self.start(node())
        s=self.wait()
        self.assertEqual(list(self.root.iterdir()),[])
        self.assertEqual(s['attempts'][0]['observedModel'],'gpt-6.3-astra')
        self.assertEqual(s['attempts'][0]['observedEffort'],'low')
        self.assertEqual(s['attempts'][0]['workerMeta']['ignoredChanges'],['extra'])
        self.assertFalse(list(self.store.rglob('sandbox')))
        self.call('merge',revision=s['revision'])
        self.assertEqual(list(self.root.iterdir()),[self.root/'a'])
        self.assertEqual((self.root/'a').read_text(),'A')
        self.call('rollback')
        self.assertFalse((self.root/'a').exists())

    def test_upstream(self):
        self.mock()
        (self.root/'a').write_text('old')
        self.start(node(),node('b','down',needs=['a']),node('c','grandchild',needs=['b']),node('d','read',kind='research'))
        s=self.wait()
        self.assertEqual(s['done']['b']['files'],{'b':'AB'})
        self.assertEqual(s['done']['c']['files'],{'c':'AABC'})
        self.assertEqual(s['done']['d']['value'],{'ok':True})
        self.assertEqual((self.root/'a').read_text(),'old')

    def test_fallback(self):
        self.mock()
        self.start(node(task='fail',fallbacks=[dict(model='backup')]))
        self.assertEqual(len(self.wait()['attempts']),2)

    def test_recovery(self):
        self.mock()
        self.start(node(task='fail',timeoutSeconds=30))
        for action,opts in [('upgrade',dict(timeoutSeconds=45)),('upgrade',dict(effort='high')),('takeover',dict(edits={'a':'fixed'}))]:
            s=self.wait('repair')
            failure=s['decisionRequest']['failures'][-1]
            self.assertEqual(failure['error'],'codex_exit')
            self.s=self.call('recover',node='a',ticket=failure['ticket'],action=action,reason='fix',**opts)
            self.assertEqual(self.s['phase'],'approval')
            self.call('approve')
        s=self.wait()
        self.assertNotIn('timeoutSeconds',s['plan']['nodes'][0])
        self.assertEqual(s['done']['a']['files']['a'],'fixed')

    def tree_pid(self):
        end=time.monotonic()+4
        while time.monotonic()<end:
            for f in self.store.glob('*/*/sandbox/pid'):
                if f.stat().st_size:
                    return int(f.read_text())
            time.sleep(.02)
        self.fail('grandchild did not start')

    def test_stop(self):
        self.mock()
        self.start(node(task='tree'))
        pid=self.tree_pid()
        self.assertIsNotNone(core.leases.birth(pid))
        with self.e.ro() as db:
            active=self.e.get(db,self.s['id'])['active']['a']
            self.assertIsInstance(active.get('workerPid'),int)
            self.assertIsNotNone(active.get('workerBirth'))
        start=time.monotonic()
        self.call('stop',confirm=True)
        self.wait('stopped')
        self.assertLess(time.monotonic()-start,1)
        self.assertIsNone(core.leases.birth(pid))
        self.assertFalse(self.e._cancels)
        self.assertFalse(list(self.store.rglob('codex-home')))

    def test_other_host_hold(self):
        self.mock()
        self.start(node(key='worker-1',task='tree'))
        pid=self.tree_pid()
        peer=core.Engine(self.root,self.store,'test')
        peer.call('hold',dict(id=self.s['id'],v=1,node='worker-1',confirm=True))
        self.wait('held')
        self.assertIsNone(core.leases.birth(pid))

    def test_command(self):
        args=codex_worker._build_command('codex.exe',self.root,node(model='example',effort='high'))
        self.assertEqual(args,['codex.exe','exec','--ephemeral','--approve-for-me','--skip-git-repo-check','--json','-C',
                               str(self.root),'-m','example','--effort','high','-'])

    def test_large_chat_directory_scoped(self):
        (self.root/'target.py').write_text('live modification')
        (self.root/'unrelated.txt').write_text('private context')
        (self.root/'long_input.txt').write_text('selected excerpt\nprivate remainder')
        many=self.root/'other_chat'
        many.mkdir()
        # Reproduce the old failure on a directory larger than MAX_FILES.
        for i in range(sandbox.MAX_FILES+1):
            (many/f'{i}.txt').touch()
        d=self.store/'scoped'
        with patch.object(sandbox, '_scan', side_effect=AssertionError('whole project scan')):
            baseline=sandbox.prepare_sandbox(self.root,d,{'upstream.txt':'approved result'},
                {'reference.txt':'approved reference'},declared_files=['target.py','new.py'],
                output_bases={'target.py':'approved snapshot','new.py':None})
        self.assertEqual(set(baseline),{'target.py','upstream.txt','reference.txt'})
        self.assertEqual((d/'target.py').read_text(),'approved snapshot')
        self.assertFalse((d/'unrelated.txt').exists())
        self.assertFalse((d/'other_chat').exists())
        self.assertFalse((d/'long_input.txt').exists())
        self.assertFalse((d/'new.py').exists())
        self.assertEqual((self.root/'target.py').read_text(),'live modification')

    def test_selected_limit_stays_enforced(self):
        with patch.object(sandbox,'MAX_FILES',1):
            with self.assertRaisesRegex(core.Refusal,'sandbox_limit'):
                sandbox.prepare_sandbox(self.root,self.store/'too_many',{'one':'a','two':'b'},declared_files=[])
        with patch.object(sandbox,'MAX_TOTAL_BYTES',3):
            with self.assertRaisesRegex(core.Refusal,'sandbox_limit'):
                sandbox.prepare_sandbox(self.root,self.store/'too_big',{'one':'abcd'},declared_files=[])
        with self.assertRaisesRegex(core.Refusal,'path'):
            sandbox.prepare_sandbox(self.root,self.store/'escape',{'../escape.txt':'bad'},declared_files=[])
        self.assertFalse((self.store/'escape.txt').exists())

    def test_ref_excerpt_is_not_full_copy(self):
        (self.root/'source.txt').write_bytes(b'selected line\nprivate line\n')
        specs={'part':{'path':'source.txt','lines':[1,1]}}
        run={'plan':{'refs':specs},
             'refs':core.references.capture(self.root,specs,core.clean),
             'base':{},'done':{},'mail':[]}
        n=dict(node(task='read'),read=['part'])
        job=core.makejob(run,n)
        self.assertEqual(job['data'],{'ref:part':'selected line\n'})
        self.assertEqual(job['refFiles'],{})
        d=self.store/'excerpt'
        self.assertEqual(sandbox.prepare_sandbox(self.root,d,{},job['refFiles'],declared_files=[],
                         output_bases=job['outputBases']),{})
        self.assertFalse((d/'source.txt').exists())

    def test_timeout(self):
        self.mock()
        result={}
        t=threading.Thread(target=lambda:result.update(codex_worker.run_codex_task(
            self.root,self.store,'run','attempt',node(task='tree',timeoutSeconds=1),{}, {},threading.Event())))
        t.start()
        pid=self.tree_pid()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(result['error'],'timeout')
        self.assertIsNone(core.leases.birth(pid))
        self.assertFalse(list(self.root.iterdir()))


if __name__=='__main__':
    unittest.main(verbosity=2)

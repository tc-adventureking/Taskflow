import json, os, subprocess, sys, tempfile, unittest, time
from pathlib import Path

SERVER=Path(__file__).resolve().parents[1]/'p1/codex/plugins/taskflow/src/server.py'
class Binding(unittest.TestCase):
    def test_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,b,store=[Path(tmp,p) for p in ('实验 A','B','data')]
            a.mkdir(); b.mkdir(); a=a.resolve(); b=b.resolve()
            def start(*opts):
                return subprocess.Popen([sys.executable,'-I','-B',str(SERVER),'--codex','--store',str(store),*map(str,opts)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8',
                                        env={k:v for k,v in os.environ.items() if k!='TASKFLOW_WORKSPACE' and not k.startswith('TF_')})
            def stop():
                p.stdin.close();p.wait(timeout=10);p.stdout.close()
            def call(t,operation,err=None,meta=None,**kw):
                q=dict(id=1,jsonrpc='2.0',method='tools/call',params=dict(name='taskflow_'+operation,arguments=kw,_meta={'threadId':t,**(meta or {})}))
                p.stdin.write(json.dumps(q)+'\n');p.stdin.flush()
                r=json.loads(p.stdout.readline())['result'];s=r['content'][0]['text']
                if err:
                    self.assertTrue(r.get('isError'),r)
                    self.assertIn(err,s)
                else:
                    self.assertFalse(r.get('isError'),s)
                    return json.loads(s)
            def check_tools():
                p.stdin.write(json.dumps(dict(id=2,method='tools/list'))+'\n');p.stdin.flush()
                tools=json.loads(p.stdout.readline())['result']['tools']
                self.assertEqual([t['name'] for t in tools].count('taskflow_bind_workspace'),1)
            p=start('--root',a)
            plan=dict(nodes=[dict(id='x',who='manager',seconds=1,files=['proof.txt'])],
                      required=['proof'],tests=[dict(id='proof',checks=[dict(expr=dict(op='read',key='file:proof.txt'),expected='ok')])])
            try:
                check_tools()
                s=call('old','pm_start',plan=plan)
                old=dict(id=s['id'],v=s['v'])
                self.assertEqual(s['phase'],'running')
            finally:stop()
            # Simulate an 1.1.4 ledger which had no binding records yet.
            import sqlite3
            db=sqlite3.connect(store/'ledger.db')
            db.execute('delete from thread_roots');db.commit();db.close()
            p=start('--legacy-root',a)
            try:
                call(None,'bind_workspace','session_unavailable',root=str(b))
                self.assertTrue(call('new','pm_context')['needsBinding'])
                call('new','pm_start','workspace_unbound',plan=plan)
                self.assertEqual(call('old','history')[0]['id'],old['id'])
                call('old','bind_workspace','workspace_busy',root=str(b))
                self.assertEqual(call('old','bind_workspace',root=str(a))['root'],str(a))
                for path,why in [('.','absolute'),(a.anchor,'directory'),(str(store),'overlap'),(str(SERVER.parent),'overlap')]:
                    call('new','bind_workspace',why,root=path)
                call('new','bind_workspace',root=str(b))
                call('new','status','session',**old)
                self.assertEqual(call('meta','panel',op='history',includeWorkspace=True,meta={'cwd':str(a)})['root'],str(a))
                self.assertEqual(call('new','panel',op='history',includeWorkspace=True,meta={'cwd':str(a)})['root'],str(b))
                s=call('new','pm_start',plan=plan)
                ref=dict(id=s['id'],v=s['v'])
                for _ in range(60):
                    s=call('new','status',**ref)
                    if s['awaiting']:break
                    time.sleep(.05)
                call('new','pm_commit',node='x',attempt=s['awaiting']['x'],edits={'proof.txt':'ok'},**ref)
                for _ in range(60):
                    s=call('new','status',**ref)
                    if s['phase']=='review':break
                    time.sleep(.05)
                self.assertEqual(s['phase'],'review')
                call('new','bind_workspace','workspace_busy',root=str(a))
                call('new','merge',revision=s['revision'],**ref)
                self.assertEqual((b/'proof.txt').read_text(),'ok')
                self.assertTrue((b/'output.md').is_file())
                self.assertEqual(list(a.iterdir()),[])
            finally:stop()
            p=start('--root',a)
            try:
                self.assertEqual(call('new','pm_context')['root'],str(b))
                call('old','bind_workspace','workspace_busy',root=str(b))
                call('new','bind_workspace',root=str(a))
                self.assertEqual(call('new','history'),[])
                call('new','bind_workspace',root=str(b))
                self.assertEqual(call('new','history')[0]['id'],ref['id'])
            finally:stop()

if __name__=='__main__': unittest.main()

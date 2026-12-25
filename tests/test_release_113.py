"""Exercise both installed MCP entry points without a model or external files."""
import hashlib, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

SRC=Path(__file__).resolve().parents[1]/'p1/codex/plugins/taskflow/src'
sys.path.insert(0,str(SRC))
from server import codex_review

class Release(unittest.TestCase):
    def test_policy(self):
        class Fake:
            def call(self,op,args):
                assert op=='approve' and args==dict(id='x',v=1)
                return dict(phase='running')
        for kind in ('codex','agent','chat'):
            plan=dict(nodes=[dict(provider=kind)],authorizeModels=True)
            state=dict(phase='approval',plan=plan,id='x',v=1)
            for arg in ({'preview':True},{'confirm':True},{'execution':'preview'}):
                self.assertEqual(codex_review(Fake(),'propose',arg,state)['phase'],'approval')
            self.assertEqual(codex_review(Fake(),'start',{},state)['phase'],'running')
            plan['authorizeModels']=False
            self.assertEqual(codex_review(Fake(),'start',{},state)['phase'],'approval')

    def test_codex(self):self.exercise('codex')
    def test_dsh(self):self.exercise('dsh')

    def exercise(self,host):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        root=tmp/'root'
        root.mkdir()
        suites=tmp/'trusted'
        suites.mkdir()
        suite=suites/'combined.py'
        suite.write_text("import unittest\nclass Joint(unittest.TestCase):\n def test_pair(self):self.assertEqual(INPUT['file:a.txt']+INPUT['file:b.txt'],'AB')\n")
        mode=['--codex'] if host=='codex' else ['--session','dsh/test']
        src=Path(os.getenv('TF_FIXTURE_SRC',SRC))
        proc=self.enterContext(subprocess.Popen([sys.executable,'-I','-B','-X','utf8',str(src/'server.py'),
            '--root',str(root),'--store',str(tmp/'store'),*mode],env=dict(os.environ,TF_TEST_ROOT=str(suites)),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8'))
        self.addCleanup(proc.kill)
        def call(name,fail=False,**args):
            msg=dict(id=1,method='tools/call',params=dict(name='taskflow_'+name,arguments=args,_meta=dict(threadId='release')))
            proc.stdin.write(json.dumps(msg)+'\n')
            proc.stdin.flush()
            reply=json.loads(proc.stdout.readline())
            self.assertIn('result',reply)
            result=reply['result']
            self.assertEqual(bool(result.get('isError')),fail,reply)
            body=result['content'][0]['text']
            return body if fail else json.loads(body)
        def finish(row):
            for _ in range(100):
                state=call('status',id=row['id'])
                if state['phase']!='running':return state
                time.sleep(.03)
            self.fail('timeout')
        def plan(expr=None,expected='AB'):
            p=dict(nodes=[dict(id=k,who='manager',seconds=1,files=[k+'.txt'],action=k.upper()) for k in ['a','b']])
            if expr is not None:p.update(required=['joint'],tests=[dict(id='joint',checks=[dict(expr=expr,expected=expected)])])
            return p
        reads=[dict(op='read',key='file:'+k+'.txt') for k in ['a','b']]
        joint=dict(op='concat',args=reads)
        for p in [plan(),plan('AB'),plan(reads[0],'A'),plan(joint,'wrong')]:
            row=finish(call('pm_start',plan=p))
            self.assertEqual(row['phase'],'conflict',row)
            self.assertEqual(row['reviewNode']['status'],'failed')
            self.assertNotIn('report',row)
            call('merge',fail=True,id=row['id'],v=row['v'],revision=row['revision'])
            self.assertEqual(list(root.iterdir()),[])
        pinned=plan()
        pinned.update(required=['pair'],tests=[dict(id='pair',suite='combined',case='Joint.test_pair',
                      sha256=hashlib.sha256(suite.read_bytes()).hexdigest())])
        checked=finish(call('pm_start',plan=pinned))
        self.assertEqual(checked['phase'],'review',checked)
        self.assertEqual(checked['checks'][0]['status'],'passed')
        suite.write_text('# suite replaced')
        call('merge',fail=True,id=checked['id'],v=checked['v'],revision=checked['revision'])
        self.assertEqual(list(root.iterdir()),[])
        pending=call('pm_propose',plan=plan(joint),confirm=True)
        self.assertEqual(pending['phase'],'approval')
        row=call('pm_propose',plan=plan(joint))
        if host=='dsh':
            self.assertEqual(row['phase'],'approval')
            row=call('approve',id=row['id'],v=row['v'])
        else:self.assertEqual(row['autoReview']['decision'],'approve')
        first=finish(row)
        self.assertEqual(first['phase'],'review',first)
        self.assertTrue(first['checks'][0]['ok'])
        self.assertEqual(first['reviewNode']['needs'],['a','b'])
        self.assertEqual(first['reviewNode']['status'],'done')
        self.assertFalse((root/'output.md').exists())
        ref=dict(id=first['id'],v=first['v'])
        newer=call('revise',**ref,plan=plan(joint))
        if host=='dsh':newer=call('approve',id=newer['id'],v=newer['v'])
        latest=finish(newer)
        self.assertNotEqual(first['revision'],latest['revision'])
        call('merge',fail=True,**ref,revision=first['revision'])
        self.assertEqual(call('merge',id=latest['id'],v=latest['v'],revision=latest['revision'])['phase'],'delivered')
        self.assertEqual(''.join((root/f).read_text() for f in ('a.txt','b.txt')),'AB')

        report=root/'output.md'
        self.assertEqual(report.read_text(encoding='utf8'),latest['report'])
        self.assertIn('a.txt',latest['report'])
        self.assertIn('b.txt',latest['report'])
        report.write_text('outside edit')
        self.assertEqual(call('status',id=latest['id'])['phase'],'drift')
        call('rollback',fail=True,id=latest['id'],v=latest['v'])
        report.write_bytes(latest['report'].encode())
        self.assertEqual(call('rollback',id=latest['id'],v=latest['v'])['phase'],'rolled_back')
        self.assertFalse(report.exists())
        custom='# Custom report'
        report.write_text('old')
        authored=dict(nodes=[dict(id='final_review',who='manager',seconds=1,files=['output.md'],action=custom)],
            required=['report'],tests=[dict(id='report',checks=[dict(expr=dict(op='read',key='file:output.md'),expected=custom)])])
        row=finish(call('pm_start',plan=authored))
        self.assertEqual(row['report'],custom)
        self.assertNotEqual(row['reviewNode']['id'],'final_review')
        self.assertEqual(row['reviewNode']['needs'],['final_review'])
        call('merge',id=row['id'],v=row['v'],revision=row['revision'])
        self.assertEqual(report.read_text(),custom)
        call('rollback',id=row['id'],v=row['v'])
        self.assertEqual(report.read_text(),'old')

if __name__=='__main__':unittest.main(verbosity=2)

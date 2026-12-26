"""Deterministic recovery and dispatch regressions using the manager lab."""
import json, os, subprocess, sys, unittest
from pathlib import Path
from unittest.mock import patch
import manager24 as lab
from manager24 import worker, graph, check, answer
import core, lifecycle, references, workspace
from planner import Refusal
import leases, server

real_birth=leases.birth


class Recovery(unittest.TestCase):
    setUp=lab.Test.setUp
    call=lab.Test.call
    begin=lab.Test.begin
    step=lab.Test.step
    finish=lab.Test.finish

    def recover(self,z,action,err=None,**args):
        ticket=z['decisionRequest']['failures'][0]['ticket']
        return self.call('recover',z,node='x',ticket=ticket,reason='repair',action=action,err=err,**args)

    def test_producers(self):
        a=dict(id='a',who='manager',action=1,seconds=1,files=['a.txt'])
        for kind,writer in [('implement',False),('implement',True),('integrate',True)]:
            for op in ('upgrade','takeover','revise'):
                with self.subTest(kind=kind,writer=writer,op=op):
                    n=worker(kind=kind)
                    if writer:
                        n.update(files=['b.txt'],needs=['a'])
                        p=graph(a,n,**check('file:b.txt','7'))
                    else:
                        n.update(check('self',7))
                        p=graph(n)
                    z=self.finish(self.begin(p,answer(status=503)),'repair')
                    if op=='revise':
                        if writer:
                            self.call('revise',z,plan=dict(p,nodes=[a,dict(n,needs=[])]),err='weakened')
                        n.update(task='fix',effort='swift')
                        q=self.call('revise',z,plan=p)
                    elif op=='upgrade':
                        q=self.recover(z,op,model='oak',effort='v4',credits=1)
                    else:
                        q=self.recover(z,op,**(dict(edits={'b.txt':'7'}) if writer else dict(value=7)))
                    self.assertEqual(q['phase'],'approval')
                    if op!='takeover':self.responses.append(answer(7))
                    self.call('approve',q)
                    self.finish(q)

    def test_observers(self):
        for attrs in [dict(kind='verify',files=['out']),dict(kind='implement',needs=['a']),
                      dict(kind='implement',read=['r']),
                      dict(action=dict(op='read',key='file:a.txt')),dict(kind='implement',workspace=dict(tool='reader'))]:
            with self.subTest(attrs=attrs):
                n=dict(id='x',**attrs)
                p=graph(n,**check('x',1))
                with self.assertRaisesRegex(Refusal,'weakened'):
                    lifecycle.guard_tests(p,graph(dict(n,action=1),**check('x',1)))

    def test_required_guard(self):
        n=worker(kind='implement',files=['b.txt'])
        p=graph(n,minTests=1,targetCredits=4,contract=dict(requirements=['output']),
                **check('file:b.txt','7'))
        for edit in [dict(required=[]),dict(minTests=0),dict(targetCredits=5),
                     dict(contract={}),check('file:b.txt','8'),dict(nodes=[dict(n,files=[])])]:
            with self.subTest(edit=edit),self.assertRaisesRegex(Refusal,'weakened'):
                lifecycle.guard_tests(p,dict(p,**edit))
        suite=dict(id='truth',suite='example',case='one',sha256='a'*64)
        with self.assertRaisesRegex(Refusal,'weakened'):
            lifecycle.guard_tests(dict(p,tests=[suite]),dict(p,tests=[dict(suite,case='two')]))

    def test_workspace(self):
        for writer,zero in [(True,False),(True,True),(False,False)]:
            with self.subTest(writer=writer,zero=zero):
                n=dict(id='x',who='worker',kind='implement',seconds=1,tools=['workspace'],
                       workspace=dict(tool='local',version='v'),checkout=True,read=['img'])
                if writer:n.update(files=['b.txt'])
                p=graph(n,authorizeWorkspace=True,managerZero=zero,refs=dict(img=dict(path='i.png',asset=True)),
                        **check('file:b.txt' if writer else 'x','ok'))
                grant=dict(version='v',access='write' if writer else 'read')
                with patch.object(workspace,'resolve',return_value=(grant,b'',None)), \
                     patch.object(references,'capture',return_value=dict(img=dict(base64='AA=='))):
                    s=self.begin(p)
                    _,args=self.queue.pop(0)
                    self.e.finish(*args,dict(error='tool_failed'))
                    z=self.finish(s,'repair')
                    if not writer:
                        self.recover(z,'takeover',value='ok',err='weakened')
                    elif zero:
                        self.recover(z,'takeover',edits={'b.txt':'ok'},err='manager_zero')
                    else:
                        self.recover(z,'takeover',edits={'other':'ok'},err='scope')
                        q=self.recover(z,'takeover',edits={'b.txt':'ok'})
                        with self.e.tx() as db:
                            target=self.e.get(db,q['id'])['plan']['nodes'][0]
                        self.assertFalse({'workspace','tools','checkout'} & target.keys())
                        self.call('approve',q)
                        self.finish(q)

    def test_takeover_suite(self):
        suite=dict(id='truth',suite='example',case='one',sha256='a'*64)
        n=dict(id='x',who='worker',kind='implement',action=1,seconds=1,
               tools=['unittest'],tests=[suite],required=['truth'])
        with patch.dict(os.environ,TF_TEST_ROOT='virtual'), \
             patch.object(core,'trusted_test',return_value=('failed:truth',{})):
            z=self.finish(self.begin(graph(n)),'repair')
            q=self.recover(z,'takeover',value=2)
            with self.e.tx() as db:
                target=self.e.get(db,q['id'])['plan']['nodes'][0]
            self.assertEqual(target['tools'],['unittest'])
            self.assertEqual(target['tests'],[suite])

    def test_rebase(self):
        def node(i,**kw):return dict(id=i,who='manager',seconds=1,action=7,**kw)
        p=graph(node('x',files=['out.txt']),node('y',needs=['x']),node('z',needs=['y']),
                node('independent'),**check('file:out.txt','7'))
        z=self.finish(self.begin(p))
        for phase in ('review','delivered'):
            self.assertEqual(z['phase'],phase)
            self.files['out.txt']='external '+phase
            for flag in (False,1):
                self.call('revise',z,plan=p,rebase=flag,err='conflict')
            q=self.call('revise',z,plan=p,rebase=True)
            self.assertEqual(q['phase'],'approval')
            self.assertFalse(self.queue)
            with self.e.tx() as db:
                state=self.e.get(db,q['id'])
            self.assertEqual(state['base'],self.files)
            self.assertEqual(set(state['done']),{'independent'})
            self.assertNotIn('rebase',state['plan'])
            event=next(e for e in reversed(state['events']) if e['event']=='plan')
            self.assertEqual(event['rebased'],['out.txt'])
            self.call('approve',q)
            z=self.finish(q)
            z=self.call('merge',z,revision=z['revision'])
            self.assertEqual(z['phase'],'delivered')
            self.assertEqual(self.files['out.txt'],'7')

    def test_unreadable_process_identity(self):
        # Access to the System process depends on the runner's privileges.
        for error in (5,87):
            with self.subTest(error=error), patch.object(leases.ctypes,'WinDLL') as dll, \
                    patch.object(leases.ctypes,'get_last_error',return_value=error):
                dll.return_value.OpenProcess.return_value=None
                self.assertIsNone(real_birth(4))
                dll.return_value.OpenProcess.assert_called_once_with(0x101000,False,4)

    def test_recycled_pid_pump(self):
        with patch.object(leases,'birth',real_birth):
            pid=os.getpid()
            started=leases.birth(pid)
            self.assertGreater(started,2)
            q=self.call('start',plan=graph(worker(),limit=1))
            with self.e.tx() as db:
                s=self.e.get(db,q['id'])
                s['attempts'].append(dict(id='old',node='x',v=0))
                s['draining']=dict(old=dict(hostPid=pid,hostBirth=started-1,workerPid=pid,workerBirth=started-2,
                                            owner='gone',node='x',role='worker'))
                self.e.save(db,s)
            self.responses.append(answer())
            self.call('approve',q)
            self.assertEqual(len(self.queue),1)
            z=self.finish(q)
            self.assertFalse(z['draining'])
            self.assertTrue(z['attempts'][0]['exitObservedAfterRestart'])

    def test_schema(self):
        path=Path(__file__).resolve().parents[1]/'windows/pack/dsh/tools.json'
        expected=list(map(server.tool,server.ops))
        self.assertEqual(json.loads(path.read_bytes()),expected)
        self.assertEqual(path.read_bytes(),(json.dumps(expected,ensure_ascii=False,indent=2)+'\n').encode())

    def test_held_before_launch(self):
        self.e.watch_release=lambda key:self.queue.append((self.e.pump,(key,)))
        s=self.begin(graph(worker(),budget=100),answer())
        self.call('hold',s,node='x',confirm=True)
        z=self.finish(s,'held')
        self.assertFalse(self.calls)
        self.assertTrue(z['attempts'][0]['notSent'])
        self.assertEqual(z['meter']['missing'],[])
        self.call('release',z,node='x',confirm=True)
        self.finish(z)
        self.assertEqual(len(self.calls),1)

    def test_held_after_dispatch(self):
        self.e.watch_release=lambda key:self.queue.append((self.e.pump,(key,)))
        s=self.begin(graph(worker(),budget=100))
        def sent(*args):
            self.call('hold',s,node='x',confirm=True)
            raise Refusal('revoked_before_start')
        with patch.object(core.provider,'request',side_effect=sent):
            z=self.finish(s,'held')
        row=z['attempts'][0]
        self.assertFalse(row.get('notSent'))
        self.assertEqual(z['meter']['missing'],[row['id']])


class LiveLease(unittest.TestCase):
    def test_live_processes(self):
        with subprocess.Popen([sys.executable,'-B','-c','import sys;sys.stdin.read()'],stdin=subprocess.PIPE) as child:
            host=os.getpid()
            a,b=leases.birth(host),leases.birth(child.pid)
            for stamp in (a,b):
                self.assertIsInstance(stamp,int)
                self.assertGreater(stamp,0)
            s=dict(draining=dict(host=dict(hostPid=host,hostBirth=a),
                                 child=dict(hostPid=4,hostBirth=1,workerPid=child.pid,workerBirth=b)))
            leases.reap(s)
            self.assertEqual(set(s['draining']),{'host','child'})


if __name__=='__main__':unittest.main(verbosity=2)

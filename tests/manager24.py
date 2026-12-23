"""Foreground only. In-memory SQLite, transport, target and deterministic executor queue."""
import contextlib, json, os, socket, sqlite3, subprocess, sys, threading, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'p1/codex/plugins/taskflow/src'))
import core, server, provider, routing
from planner import digest,dump

def deny(*a,**kw):raise AssertionError('live operation forbidden')
class Lab(core.Engine):
    def __init__(self):
        self.root=Path.cwd().resolve()
        self.store=self.root/'virtual-store'
        self.owner='test';self.birth=0;self.session=digest(['one',str(self.root)])
        self.mem=sqlite3.connect(':memory:')
        self.mem.execute('create table runs(id text primary key,owner text,body text)')
    @contextlib.contextmanager
    def tx(self):
        with self.mem:
            self.mem.execute('begin immediate')
            yield self.mem

def route(m,e=None,c=1):
    return dict(model=m,credits=c,**({'effort':e} if e else {}))
def worker(i='x',m='jade',e='deliberate',**opts):
    return dict(dict(id=i,provider='chat',who='worker',task='private task',seconds=1,**route(m,e)),**opts)
def graph(*nodes,**opts):return dict(authorizeModels=True,nodes=list(nodes),**opts)
def check(key,expected):
    return dict(required=['truth'],tests=[dict(id='truth',checks=[dict(expr=dict(op='read',key=key),expected=expected)])])
def answer(value=1,cost=1,status=200,**kw):
    body=dict(choices=[dict(finish_reason='stop',message=dict(content=dump(dict(value=value))))])
    if cost is not None:body.update(usage=dict(credits=cost,prompt_tokens=5,completion_tokens=1))
    return status,dict(body,**kw)
class Test(unittest.TestCase):
    def setUp(self):
        self.e=Lab();self.addCleanup(self.e.mem.close)
        self.menu=[dict(model='jade',efforts=['deliberate','swift']),dict(model='oak',efforts=['v4']),dict(model='ice',efforts=[])]
        self.calls=[];self.queue=[];self.responses=[];self.files={}
        me=self
        class Peer:
            def __init__(peer,host,port,timeout):
                me.assertEqual((host,port),('127.0.0.1',3210))
            def request(peer,method,path,body,headers):
                me.assertEqual((method,path),('POST','/v1/chat/completions'))
                me.calls.append(json.loads(body))
            def getresponse(peer):
                status,body=me.responses.pop(0)
                if callable(body):body=body()
                return SimpleNamespace(status=status,read=lambda n:dump(dict({'model':me.calls[-1]['model']},**body)).encode())
            def close(peer):pass
        def deferred(target,args,daemon):return SimpleNamespace(start=lambda:self.queue.append((target,args)))
        env=dict(TF_ENABLE_MODEL='1',TF_CHAT_PORT='3210',TF_CHAT_MODELS=dump(self.menu))
        for p in [patch.object(core.leases,'birth',return_value=0),patch.dict(os.environ,env,clear=True),patch.object(threading.Thread,'start',deny),
                  patch.object(subprocess,'Popen',deny),patch.object(socket,'socket',deny),
                  patch.object(core,'threading',SimpleNamespace(Thread=deferred,Timer=deny)),
                  patch.object(provider.http.client,'HTTPConnection',Peer),
                  patch.object(core,'current',lambda path:self.files.get(path.name)),
                  patch.object(core,'write',lambda path,v:self.files.update({path.name:v}))]:
            p.start();self.addCleanup(p.stop)
    def call(self,op,s=None,err=None,**kw):
        if s:kw.update(id=s['id'],v=s['v'])
        out=server.handle(self.e,'tools/call',dict(name=server.name(op),arguments=json.loads(dump(kw))))
        raw=out['content'][0]['text']
        if err:self.assertTrue(out.get('isError'));self.assertEqual(raw,err);return
        self.assertFalse(out.get('isError'),raw[:260]);return json.loads(raw)
    def step(self):
        target,args=self.queue.pop(0);target(*args)
    def finish(self,s,phase='review'):
        while self.queue:self.step()
        z=self.call('status',id=s['id'])
        self.assertEqual(z['phase'],phase,str((z.get('error'),z.get('events',[])[-2:])));return z
    def begin(self,p,*responses):
        self.responses.extend(responses)
        s=self.call('start',plan=p)
        self.assertEqual(s['phase'],'approval');self.assertFalse(self.queue)
        self.call('approve',s);return s
    def test_free_join_and_delivery(self):
        for count in (1,2,5):
            branches=[worker('p'+str(i),*([('jade','swift'),('oak','v4')][i%2])) for i in range(count)]
            keys=[x['id'] for x in branches]
            expr=0
            for key in keys:expr=dict(op='add',args=[expr,dict(op='read',key=key)])
            last=dict(id='sum',who='manager',needs=keys,action=expr,seconds=1,files=['out.txt'])
            p=graph(last,*branches,limit=2,**check('file:out.txt',str(count)))
            s=self.begin(p,*[answer() for i in keys])
            self.assertEqual(len(self.queue),min(count,2))
            z=self.finish(s);self.assertEqual(set(z['attempts'][-1]['upstream']),set(keys))
            self.assertEqual([(x['model'],x['reasoning_effort']) for x in self.calls[-count:]],[(n['model'],n['effort']) for n in branches])
            self.assertEqual(self.call('merge',z,revision=z['revision'])['phase'],'delivered')
            self.assertEqual(self.files['out.txt'],str(count))
    def test_cost_history_override_isolation(self):
        n=worker(fallbacks=[route('ice'),route('oak','v4',.5)],routing='cost')
        p=graph(n,budget=6)
        self.assertEqual(self.call('context',plan=p)['routes']['x']['selected']['model'],'oak')
        z=self.finish(self.begin(p,answer(status=503,cost=.5),answer()))
        self.assertEqual([x['model'] for x in z['attempts']],['oak','jade'])
        self.assertEqual(z['meter']['reported']['credits'],1.5)
        f=self.call('context');self.assertEqual(len(f['history']),2)
        self.assertNotIn('private task',dump(f));self.assertNotIn('3210',dump(f))
        self.assertEqual(f['models'],['jade','oak','ice']);self.assertFalse(f['probed'])
        q=graph(worker(m='oak',e='v4',fallbacks=[route('jade','deliberate')],routing='reliability'))
        self.assertEqual(self.call('context',plan=q)['routes']['x']['selected']['model'],'jade')
        q['nodes'][0]['routing']='primary'
        self.finish(self.begin(q,answer()));self.assertEqual(self.calls[-1]['model'],'oak')
        self.e.session='other';self.assertEqual(self.call('context')['history'],[])
        self.call('context',z,err='session')
    def test_approval_and_catalog(self):
        n=worker(e='made-up');p=graph(n)
        self.call('start',plan=dict(p,authorizeModels=False),err='model_authorization')
        self.call('start',plan=graph(worker(fallbacks=[route('jade','deliberate')])),err='duplicate_choice')
        self.call('start',plan=graph(worker(fallbacks=[dict(model='ice',port=9)])),err='model')
        self.call('start',plan=graph(worker(fallbacks=[route('ice',c=-1)])),err='cost')
        self.finish(self.begin(p),'blocked')
        os.environ['TF_ENABLE_MODEL']='0';self.finish(self.begin(graph(worker())),'blocked')
        self.assertEqual(self.call('context')['models'],[])
        self.assertFalse(self.calls)
    def test_dynamic_withdrawal(self):
        p=graph(worker(fallbacks=[route('oak','v4'),route('ice',c=4)]))
        def change():
            self.menu[1]['available']=False;os.environ['TF_CHAT_MODELS']=dump(self.menu)
            return answer()[1]
        z=self.finish(self.begin(p,(429,change),answer()))
        self.assertEqual([x['model'] for x in self.calls],['jade','ice'])
        self.assertNotIn('reasoning_effort',self.calls[1])
        self.assertEqual(z['plan']['nodes'][0]['model'],'jade')
        self.assertIn('unavailable',dump(z['events']))
    def test_cap_and_unsettled(self):
        p=graph(worker(fallbacks=[route('ice',c=2)]),budget=2)
        for cost in [1,None]:
            z=self.finish(self.begin(p,answer(status=503,cost=cost)),'budget')
            self.assertEqual(z['decisionRequest']['unsettled'],cost is None)
            self.assertEqual(len(z['attempts']),1)
        self.finish(self.begin(dict(p,budget=0)),'budget')
        self.assertEqual(len(self.calls),2)
    def test_mismatch_invalid_usage_and_denied(self):
        for msg,err in [(answer(model='alien'),'model_mismatch'),(answer(cost=-1),'invalid_usage'),(answer(status=403),'model_http_403')]:
            z=self.finish(self.begin(graph(worker(fallbacks=[route('ice')])),msg),'repair')
            self.assertEqual(z['error'],err);self.assertEqual(len(z['attempts']),1)
    def test_retry_and_reapproval(self):
        p=graph(worker(files=['out.txt'],**check('self',7)),budget=8)
        z=self.finish(self.begin(p,answer(2)),'repair')
        f=self.call('context',z);ticket=f['decisionRequest']['failures'][0]['ticket']
        self.assertEqual(self.call('recover',z,node='x',action='inspect',ticket=ticket)['files']['out.txt'],'2')
        a=dict(action='upgrade',node='x',ticket=ticket,reason='fix',model='oak',effort='v4',credits=2)
        self.call('recover',z,**dict(a,credits=9),err='budget')
        q=self.call('recover',z,**a);self.assertEqual(q['phase'],'approval')
        self.call('approve',z,err='stale');self.assertEqual(len(self.calls),1)
        self.responses.append(answer(7));self.call('approve',q)
        z=self.finish(q);self.assertEqual(z['done']['x']['value'],7)
        self.assertEqual(self.calls[-1]['reasoning_effort'],'v4')
    def test_check_retry_no_weaken(self):
        p=graph(worker(files=['data'],fallbacks=[route('jade','swift')],**check('self',False)),contract=dict(requirements=['boolean']))
        z=self.finish(self.begin(p,answer(0),answer(False)))
        self.assertEqual(z['attempts'][0]['error'],'failed:truth')
        self.assertEqual(self.calls[-1]['reasoning_effort'],'swift')
        p['nodes'][0].update(check('self',0));self.call('revise',z,plan=p,err='weakened')
    def test_revision_after_integration(self):
        before=dict(id='keep',who='manager',action=8,seconds=2)
        p=graph(before,worker(needs=['keep'],files=['a']),**check('file:a','19'))
        z=self.finish(self.begin(p,answer(18)),'conflict')
        self.assertEqual(z['decisionRequest']['reason'],'failed:truth')
        self.call('merge',z,revision=z['revision'],err='review')
        q=graph(before,worker(m='ice',e=None,needs=['keep'],files=['a']),dict(id='fresh',who='manager',action=5,seconds=3),**check('file:a','19'))
        self.assertEqual(self.call('context',z,plan=q)['retained'],['keep'])
        q=self.call('revise',z,plan=q);self.assertEqual(q['phase'],'approval')
        self.responses.append(answer(19));self.call('approve',q);v=self.finish(q)
        self.assertEqual(v['done']['keep'],z['done']['keep'])
        self.assertEqual(json.loads(self.calls[-1]['messages'][1]['content'])['context']['data'],dict(keep=8))
    def test_legacy_single_retry(self):
        os.environ.pop('TF_CHAT_MODELS');os.environ['TF_CHAT_MODEL']='jade'
        z=self.finish(self.begin(graph(worker()),answer(status=503)),'repair')
        self.responses.append(answer());self.call('retry',z);self.finish(z)
    def test_pause_no_dispatch(self):
        s=self.begin(graph(worker(fallbacks=[route('ice')])),answer(status=503))
        self.call('pause',s);z=self.finish(s,'paused')
        self.assertFalse(self.calls);self.assertFalse(z['meter']['missing'])
        self.responses.append(answer());self.call('resume',z);self.finish(z)
        self.assertEqual([x['model'] for x in self.calls],['jade','ice'])
    def test_retry_ceiling(self):
        n=worker(fallbacks=[route('ice'),route('oak','v4'),route('jade','swift')])
        z=self.finish(self.begin(graph(n),*[answer(status=503) for _ in range(3)]),'blocked')
        self.assertEqual(z['error'],'retry_limit');self.assertEqual(len(self.calls),3)

    def test_no_dispatch_when_budget_changes(self):
        s=self.begin(graph(worker(),budget=2))
        self.call('usage',s,row=dict(role='manager',key='late',credits=2))
        z=self.finish(s,'budget');self.assertFalse(self.calls)
        self.assertTrue(z['attempts'][0]['notSent']);self.assertFalse(z['meter']['missing'])
    def test_obsolete_callback(self):
        p=graph(worker(fallbacks=[route('ice')]),budget=5,limit=1)
        # The old request was sent, but the approval changes during its response.
        def supersede():
            q=graph(worker(m='oak',e='v4'),budget=5,limit=1)
            z=self.call('revise',s,plan=q)
            self.assertEqual(z['phase'],'approval')
            self.call('approve',z);self.assertFalse(self.queue)
            return answer()[1]
        s=self.begin(p,(503,supersede),answer(8))
        self.e.watch_release=lambda key:self.queue.append((self.e.pump,(key,)))
        z=self.finish(s)
        self.assertEqual(z['v'],2);self.assertEqual(z['meter']['reported']['credits'],2)
        self.assertEqual([r['model'] for r in self.calls],['jade','oak'])
        self.assertTrue(any(x['event']=='late' for x in z['events']))
        self.assertFalse(z['draining'])
    def test_local_manager_and_experience(self):
        p=dict(nodes=[dict(id='solo',task='private request',who='manager')],managerReason='local context')
        s=self.call('start',plan=p);s=self.call('status',id=s['id'])
        self.call('commit',s,node='solo',attempt=s['awaiting']['solo'],value=42)
        v=self.finish(s);self.call('merge',v,revision=v['revision'])
        f=self.call('context')
        self.assertEqual(f['experience'][0]['delivered'],1)
        self.assertNotIn('private request',dump(f));self.assertFalse(self.calls)
        self.assertEqual(v['events'][0]['managerReason'],'local context')
    def test_resource_mismatch_and_budget_forecast(self):
        p=graph(worker('left'),worker('right'),budget=1)
        f=self.call('context',plan=p);self.assertTrue(f['outlook']['overBudget'])
        self.assertEqual(f['outlook']['pendingCredits'],2)
        os.environ['TF_CHAT_MODELS']='not json'
        self.assertEqual(self.call('context')['models'],[])
        self.assertEqual(set(self.call('context',plan=p)['outlook']['unroutable']),{'left','right'})
        self.assertFalse(self.queue)
    def test_manifest_refresh(self):
        from unittest.mock import patch
        os.environ['TF_CHAT_CATALOG']=str(self.e.root/'virtual.json')
        manifest=SimpleNamespace(is_absolute=lambda:True,is_file=lambda:True,stat=lambda:SimpleNamespace(st_size=100),read_bytes=lambda:dump(self.menu).encode())
        with patch.object(routing,'Path',return_value=manifest):
            self.assertEqual(self.call('context')['source'],'manifest')
            self.menu[0]['available']=False
            self.assertNotIn('jade',self.call('context')['models'])
            self.finish(self.begin(graph(worker(fallbacks=[route('ice')])),answer()))
            self.assertEqual(self.calls[0]['model'],'ice')
    def test_dynamic_opaque_names(self):
        from uuid import uuid4
        names=[uuid4().hex for _ in range(4)]
        os.environ['TF_CHAT_MODELS']=dump([dict(model=m,efforts=[e]) for m,e in (names[:2],names[2:])])
        n=worker(m=names[0],e=names[1],fallbacks=[route(names[2],names[3])])
        z=self.finish(self.begin(graph(n),answer(status=502),answer()))
        self.assertEqual([x for r in self.calls for x in [r['model'],r['reasoning_effort']]],names)
        self.assertEqual(z['attempts'][-1]['model'],names[2])

    def test_revocation_before_transport(self):
        s=self.begin(graph(worker(fallbacks=[route('ice')]),budget=2),answer())
        self.menu[0]['available']=False
        os.environ['TF_CHAT_MODELS']=dump(self.menu)
        z=self.finish(s)
        self.assertEqual([x['model'] for x in self.calls],['ice'])
        self.assertTrue(z['attempts'][0]['notSent'])
        self.assertFalse(z['meter']['missing'])
        self.assertEqual(z['meter']['reported']['requests'],1)
    def test_controller_takeover(self):
        z=self.finish(self.begin(graph(worker()),answer(status=503)),'repair')
        ticket=z['decisionRequest']['failures'][0]['ticket']
        q=self.call('recover',z,node='x',ticket=ticket,reason='local resolution',action='takeover',value=55)
        self.assertEqual(q['phase'],'approval');self.call('approve',q)
        v=self.finish(q);self.assertEqual(v['done']['x']['value'],55);self.assertEqual(len(self.calls),1)
    def test_speed_and_late_budget_change(self):
        n=worker(fallbacks=[route('oak','v4')],routing='speed')
        with patch.object(core,'clock',side_effect=iter(range(10000))):
            self.finish(self.begin(graph(worker()),answer(status=503)),'repair')
        history=self.call('context')['history']
        self.assertIsNone(history[0]['meanSeconds'])
        p=graph(n,budget=2)
        def charge():
            self.call('usage',s,row=dict(role='manager',key='other',credits=1))
            return answer()[1]
        s=self.begin(p,(503,charge))
        v=self.finish(s,'budget');self.assertEqual(v['meter']['reported']['credits'],2)
        self.assertEqual(len(v['attempts']),1)
    def test_held_prevents_fallback(self):
        def hold():
            self.call('hold',s,node='x',confirm=True)
            return answer()[1]
        self.e.watch_release=lambda key:self.queue.append((self.e.pump,(key,)))
        s=self.begin(graph(worker(fallbacks=[route('ice')])),(503,hold))
        z=self.finish(s,'held')
        self.assertEqual(len(self.calls),1);self.assertEqual(z['held'],['x'])

    def test_resume_restores_only_unsent_choice(self):
        s=self.begin(graph(worker(fallbacks=[route('ice')]),budget=3),answer(status=503))
        self.step()
        self.menu[2]['available']=False
        os.environ['TF_CHAT_MODELS']=dump(self.menu)
        z=self.finish(s,'blocked')
        self.menu[2]['available']=True;os.environ['TF_CHAT_MODELS']=dump(self.menu)
        self.responses.append(answer());self.call('resume',z)
        self.finish(z)
        self.assertEqual([x['model'] for x in self.calls],['jade','ice'])
    def test_guard_observer(self):
        n=worker(kind='verify',**check('self',3))
        p=graph(n);z=self.finish(self.begin(p,answer(2)),'repair')
        for edit in (dict(fallbacks=[route('ice')]),dict(model='other'),dict(effort='swift')):
            self.call('revise',z,plan=graph(dict(n,**edit)),err='weakened')
        self.assertEqual(len(self.calls),1)

if __name__=='__main__':unittest.main(verbosity=2)


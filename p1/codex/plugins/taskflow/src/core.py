import os,sys,sqlite3,json,uuid,time,subprocess,threading,contextlib,base64
from pathlib import Path
from planner import need,Refusal,check,digest,dump,decide,available,amount,re
from unit import run,execute
from lifecycle import account,totals,route,can_afford,guard_tests,amend
import agent_worker,attempt_sandbox,codex_worker,routing,provider,visible,controls,leases,workspace,references
from gates import trusted_test,validate_node,validate_plan

HOME=Path(__file__).resolve().parent
def uid():return uuid.uuid4().hex
def clock():return time.time()
def note(s,event,**extra):s['events'].append(dict(at=clock(),v=s['v'],event=event,**extra))
def clean(root,key):
    need(isinstance(key,str) and len(key)<=220 and not os.path.isreserved(key),'path')
    f=root
    for part in key.split('/'):
        need(re.fullmatch(r'[\w .@()+-]+',part) and part.strip()==part and not part.endswith('.') and not re.match(r'(?i)^(con|aux|prn|nul|com\d|lpt\d)(\.|$)',part),'path')
        need(part.lower() not in ('.git','.codex','.ssh','.env','node_modules') and not part.lower().startswith('.env.') and not part.lower().endswith(('.pem','.key','.pfx')),'sensitive')
        f=f/part
        need(not f.is_symlink() and not f.is_junction(),'link')
        if f.is_file():
            need(f.stat().st_nlink==1,'link')
            need(f==root/key,'path_conflict')
    need(f.resolve().is_relative_to(root),'path')
    return f
def current(f):
    if not f.exists():return None
    need(f.is_file(),'path_conflict')
    need(f.stat().st_size<=4_000_000,'size')
    return f.read_bytes().decode('utf8')
def write(f,text):
    if text is None:
        if f.exists():f.unlink()
        return
    f.parent.mkdir(exist_ok=True,parents=True)
    tmp=f.with_name('.tf-'+uid())
    handle=tmp.open('xb')
    try:
        with handle as t:
            t.write(text.encode());t.flush();os.fsync(t.fileno())
        os.replace(tmp,f)
    finally:
        tmp.unlink(missing_ok=True)
def snapshot(root,p):
    from references import capture
    nodes=check(p);outputs={}
    refs=capture(root,p.get('refs',{}),clean)
    for n in nodes:
        need(set(n.get('read',[]))<=refs.keys(),'scope')
        validate_node(n)
        routing.validate(n)
        if 'maxTurns' in n:
            need(n.get('provider')=='agent','max_turns_scope')
            need(type(n['maxTurns']) is int and 1<=n['maxTurns']<=24,'max_turns_bounds')
        if 'timeoutSeconds' in n:
            t=n['timeoutSeconds']
            need(type(t) is int and 30<=t<=600,'timeout_bounds')
        if n.get('provider'):
            need(n['provider'] in ('chat','codex','agent') and n.get('task') and n.get('who')=='worker','provider')
            need(not n.get('tools'),'tool_scope')
        if 'checkout' in n:references.mounts(p,n)
        for key in n.get('read',[]):
            if n.get('provider') in ('codex','agent'):
                need(not any(attempt_sandbox._sensitive(part) for part in p['refs'][key]['path'].split('/')),'sensitive')
            if isinstance(refs[key],dict):need(n.get('checkout') is True,'asset_scope')
        if 'workspace' in n:workspace.validate(p,n)
        elif 'action' not in n and not n.get('provider'):need(n.get('who')=='manager','missing_action')
        for key in n.get('files',[]):
            need(key.casefold() not in {x.casefold() for x in outputs},'owner')
            if n.get('provider') in ('codex','agent'):
                path=attempt_sandbox.validate_scope_path(root,key)
                content=current(path)
                if content is not None:need(not attempt_sandbox._contains_secret(path,content.encode('utf8')),'sensitive')
                outputs[key]=content
            else:outputs[key]=current(clean(root,key))
    for x in outputs:
        need(not any(y.casefold().startswith(x.casefold()+'/') for y in outputs),'owner')
    validate_plan(p)
    visible.check(p,outputs)
    return refs,outputs
def assertions(spec,data):
    tests=spec.get('tests',[])
    required=spec.get('required',[])
    out=[]
    if len(set(required))!=len(required):return 'duplicate',out
    for name in required:
        targets=[x for x in tests if x.get('id')==name]
        if len(targets)!=1:return 'missing_test',out
        t=targets[0]
        if t.get('status','run')!='run':return 'not_run:'+str(t['status']),out
        if 'suite' in t:
            status,evidence=trusted_test(t,data)
            out.append(evidence)
            if status:return status,out
            continue
        if not t.get('checks'):return 'zero_tests',out
        for c in t['checks']:
            try:
                value=run(c['expr'],data)
                ok=dump(value)==dump(c['expected'])
            except Exception:return 'unexecutable',out
            out.append(dict(test=name,assertion=digest(c),observed=digest(value),ok=ok))
            if not ok:return 'failed:'+name,out
    return None,out
def collect(s):
    return {k:v for d in s['done'].values() for k,v in d['files'].items()}
def integration_gap(plan):
    # Check only required, executable assertions on the final output namespace.
    def inputs(x):
        if not isinstance(x,dict):return set()
        if x.get('op')=='read':return {x['key']}
        if x.get('op') in ('literal',None):return set()
        return set().union(*(inputs(v) for v in x.get('args',[])))
    required=plan.get('required',[])
    if not required:return 'integration_required'
    covered=set()
    for test in plan.get('tests',[]):
        if test['id'] not in required:continue
        if 'suite' in test:return None  # assertions() executes the pinned suite on all outputs
        for check in test.get('checks',[]):
            expr=check.get('expr')
            if isinstance(expr,dict):
                args=expr.get('args',[])
                if expr.get('op')=='equal' and len(args)==2 and args[0]==args[1]:continue
                if expr.get('op')=='contains' and len(args)==2 and args[1]=='':continue
            covered.update(inputs(expr))
    upstream={k for n in plan['nodes'] for k in n.get('needs',[])}
    outputs={'file:'+f for n in plan['nodes'] for f in n.get('files',[])}
    outputs.update(n['id'] for n in plan['nodes'] if not n.get('files') and n['id'] not in upstream)
    missing=sorted(outputs-covered)
    if missing:return 'integration_missing:'+','.join(missing)
    if not covered:return 'integration_required'

def review_node(plan):
    used={n['id'] for n in plan['nodes']}
    upstream={k for n in plan['nodes'] for k in n.get('needs',[])}
    key='final_review'
    while key in used:key+='_'
    return dict(id=key,title='最终审核',kind='verify',systemReview=True,
                needs=[n['id'] for n in plan['nodes'] if n['id'] not in upstream],
                task='汇合所有分支，检查必测项和交付范围。审核通过后生成 output.md。')

def readable(value,level=0):
    if level>8:return '…'
    if isinstance(value,dict):
        return '\n'.join('  '*level+'- **'+str(k)+'** '+readable(v,level+1) for k,v in value.items())
    if isinstance(value,list):
        return '\n'.join('  '*level+'- '+readable(v,level+1) for v in value)
    if isinstance(value,str) and value.strip().startswith(('{','[')):
        try:return readable(json.loads(value),level+1)
        except (ValueError,RecursionError):pass
    return str(value) if value is not None else '无'

def delivery_report(s,checks):
    files=collect(s)
    if 'output.md' in files:
        need(files['output.md'].strip(),'empty_report')
        return files['output.md']
    lines=['# '+str(s['plan'].get('name') or '任务交付报告'),'',
           '版本 '+str(s['v'])+' · '+str(len(s['done']))+' 个任务 · '+str(len(checks))+' 项集成检查通过','']
    for n in s['plan']['nodes']:
        row=s['done'][n['id']]
        lines+=['## '+str(n.get('title') or n['id']),'']
        if row['files']:
            lines+=['- `'+path+'`' for path in row['files']]
            summary=row.get('summary')
            if summary:lines+=['',readable(summary)]
            elif n.get('task'):lines+=['',n['task']]
        else:lines.append(readable(row['value']))
        lines.append('')
    lines+=['## 最终审核','']+['- 通过 · '+str(c.get('test') or c.get('case') or i+1) for i,c in enumerate(checks)]
    return '\n'.join(lines)+'\n'

def review_revision(s,checks):
    parts=[s['v'],s['done'],[{k:v for k,v in c.items() if k!='pid'} for c in checks]]
    if 'reviewNode' in s:parts.append(s.get('report'))
    return digest(parts)

def final(s,mandatory=False):
    started=clock()
    data={i:d['value'] for i,d in s['done'].items()}
    data.update({'file:'+k:v for k,v in collect(s).items()})
    try:
        error,checks=assertions(s['plan'],data)
        if mandatory and not error:
            error=integration_gap(s['plan'])
            if not checks and not error:error='integration_required'
        minimum=s['plan'].get('minTests',0)
        if not error and minimum:
            # Integrated, current checks only. Aliases of the same deployed case
            # do not add coverage. Previous attempts cannot satisfy this floor.
            measured={(x['sha'],x['case']) for x in checks if x.get('status')=='passed'}
            if len(measured)<minimum:error='minimum_tests'
        if s.get('concerns'):error='manager_decision'
    except Exception as e:error,checks='integration:'+str(e),[]
    if 'reviewNode' in s:
        stage=s['reviewNode']
        need(all(i in s['done'] for i in stage['needs']),'review_dependencies')
        s.pop('report',None)
        if not error:
            try:
                text=delivery_report(s,checks)
                need(len(text.encode())<=4_000_000,'report_size')
                s['report']=text
            except (ValueError,RecursionError) as exc:error='output.md: '+str(exc)
        stage.update(status='failed' if error else 'done',start=started,end=clock(),error=error,
                     checks=len(checks),attempts=stage.get('attempts',0)+1)
    s.update(phase='conflict' if error else 'review',checks=checks,error=error,revision=review_revision(s,checks))
    if not error and s['plan'].get('visible') and not visible.authorized(s):s['phase']='preview'
    note(s,'integration',error=error,revision=s['revision'])
def bindings(plan,refs,selected=None):
    # The binding includes authorized coordinates, not the content outside them.
    keys=refs.keys() if selected is None else selected
    return {k:digest([plan['refs'][k],refs[k]]) for k in keys}
def makejob(s,n):
    data={'ref:'+k:s['refs'][k] for k in n.get('read',[])}
    for k in n.get('needs',[]):data[k]=s['done'][k]['value']
    job=dict(data=data,action=n.get('action'),contract=s['plan'].get('contract',{}),
             mail=[m for m in s['mail'] if m['to']==n['id']])
    # Preserve the input wire format when there is no supplied reference.
    if n.get('read'):
        job['bindings']=bindings(s['plan'],s['refs'],n['read'])
    if n.get('provider') in ('codex','agent'):
        job['outputBases']={key:s['base'][key] for key in n.get('files',[])}
        job['refFiles']={s['plan']['refs'][k]['path']:s['refs'][k] for k in n.get('read',[])
                         if references.coordinates(s['plan']['refs'][k]) is None}
    if 'workspace' in n:
        job['artifacts']={k:s['done'][k]['files'] for k in n.get('needs',[])}
        job['workspace']=n['workspace']
        if n.get('checkout'):job['mounts']=references.mounts(s['plan'],n)
    return job
def integrate(s,n,job,result,a):
    if 'workspace' in result:a['workspace']=result['workspace']
    if 'error' in result:
        a['error']=result['error'];return
    v=result['value'];files={}
    paths=n.get('files',[])
    for k in paths:
        value=v if len(paths)==1 and not isinstance(v,dict) else v[k]
        files[k]=value if isinstance(value,str) else dump(value)
        need(len(files[k].encode())<=4_000_000,'size')
    data={**job['data'],'self':v}
    error,a['checks']=assertions(n,data)
    a['output']=digest([v,files])
    if error:
        s.setdefault('failed',{})[a['id']]=files
        a['error']=error;return
    s['done'][n['id']]=dict(value=v,files=files,sha=a['output'],input=a['input'],attempt=a['id'],v=s['v'])
    if result.get('message'):s['done'][n['id']]['summary']=result['message'][:4096]
def retain(s,p,refs,drifted=()):
    old={n['id']:n for n in s['plan']['nodes']}
    drifted_set=set(drifted)
    kept={}
    for _ in p['nodes']:
        for n in p['nodes']:
            i=n['id']
            if not drifted_set.isdisjoint(n.get('files',[])):continue
            if digest(n)!=digest(old.get(i)) or i not in s['done'] or not set(n.get('needs',[]))<=kept.keys():continue
            if digest(p.get('contract'))!=digest(s['plan'].get('contract')):continue
            if s['done'][i]['sha']!=digest([s['done'][i]['value'],s['done'][i]['files']]):continue
            selection=n.get('read',[])
            if bindings(p,refs,selection)!=bindings(s['plan'],s['refs'],selection):continue
            kept[i]=s['done'][i]
    return kept
def ancestors(plan,node_id):
    by={x['id']:x for x in plan['nodes']}
    seen,stack=set(),list(by[node_id].get('needs',[]))
    while stack:
        dep=stack.pop()
        if dep not in seen:
            seen.add(dep)
            stack.extend(by[dep].get('needs',[]))
    return seen
class LeaseCancel(threading.Event):
    # A second MCP host can revoke a lease through the shared ledger.
    def __init__(self,db,key,node,ticket):
        super().__init__()
        self.db,self.key,self.node,self.ticket=db,key,node,ticket
        self.version=None

    def is_set(self):
        if not super().is_set():
            version=self.db.execute('pragma data_version').fetchone()[0]
            if self.version!=version:
                row=self.db.execute('select json_extract(body,?) from runs where id=?',
                                    ('$.active.'+json.dumps(self.node)+'.id',self.key)).fetchone()
                if not row or row[0]!=self.ticket:self.set()
                self.version=version
        return super().is_set()

    def wait(self,timeout=None):
        return super().wait(timeout) or self.is_set()


class Engine:
    host=None  # Embedded simulations may omit the host constructor.
    def __init__(self,root,store,session,*,host=None):
        self.host=host
        self.root=Path(root).resolve(strict=True)
        self.store=Path(store).resolve()
        if os.environ.get('TF_TEST_ROOT'):
            need(not Path(os.environ['TF_TEST_ROOT']).resolve().is_relative_to(self.root),'test_scope')
        need(session and not self.store.is_relative_to(self.root),'session_or_store')
        need(not self.root.is_relative_to(self.store),'session_or_store')
        self.store.mkdir(parents=True,exist_ok=True)
        self.session=digest([session,str(self.root)])
        self.db=self.store/'ledger.db'
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL').fetchone()
        self._cancels: dict[str, threading.Event]={}
        self._cancel_lock=threading.Lock()
        self.owner=uid()
        self.birth=leases.birth(os.getpid())
        with self.tx() as db:
            db.execute('create table if not exists panel_positions(run text primary key,v integer,sequence integer,position text)')
            db.execute('create table if not exists runs(id text primary key,owner text,body text)')
            leases.sweep_orphans(self.store,db)
    @contextlib.contextmanager
    def connection(self):
        with contextlib.closing(sqlite3.connect(self.db,timeout=30)) as db:
            db.execute('PRAGMA busy_timeout=30000')
            yield db
    @contextlib.contextmanager
    def tx(self):
        with self.connection() as db:
            db.execute('begin immediate')
            yield db
            db.commit()
    @contextlib.contextmanager
    def ro(self):
        if not hasattr(self,'db'):
            with self.tx() as db:yield db
            return
        with self.connection() as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('begin deferred')
            yield db
    def get(self,db,key):
        row=db.execute('select body from runs where id=? and owner=?',(key,self.session)).fetchone()
        need(row,'session')
        return json.loads(row[0])
    def save(self,db,s):
        db.execute('insert or replace into runs values(?,?,?)',(s['id'],self.session,dump(s)))
    def public(self,s):
        v={k:x for k,x in s.items() if k not in ['refs','base','active','deliveries','pending','versions','challenge','failed','retryApproved','reportBase']}
        # Older attempts recorded the mount manifest as "consumed".
        v['attempts']=[dict(a,workspace=dict(a['workspace'],available=a['workspace']['consumed'],
                       reads=None,consumed=None,observation='legacy manifest only'))
                       if isinstance(a.get('workspace',{}).get('consumed'),dict) and 'available' not in a['workspace']
                       else a for a in s['attempts']]
        v['versions']=[dict(v=x['v'],revision=x['revision'],plan=digest(x['plan'])) for x in s['versions']]
        if self.host and s['phase'] not in ('delivered','rolled_back'):
            v['integrationRequired']=True
            v['integrationGap']=integration_gap(s['plan'])
        v['running']=list(s['active'])
        v['meter']=totals(s)
        v['decisionRequest']=routing.request(s)
        v['draining']=[dict(node=a['node'],attempt=k,pid=a.get('workerPid')) for k,a in s.get('draining',{}).items()]
        v['awaiting']={i:a['id'] for i,a in s['active'].items() if a.get('manual')}
        v['refresh']={}
        for n in s['plan']['nodes']:
            i=n['id']
            if i in v['awaiting'] and digest(makejob(s,n))!=s['active'][i]['input']:
                v['refresh'][i]=dict(action='refresh',node=i,ticket=v['awaiting'].pop(i),reason='stale_input')
        v['progress']=[len(s['done']),len(s['plan']['nodes'])]
        if 'reviewNode' in s:
            v['progress'][1]+=1
            if s['reviewNode'].get('status')=='done':v['progress'][0]+=1
        if any(n.get('provider')=='codex' for n in s['plan']['nodes']):
            import worker_discovery
            ci=worker_discovery.codex_info()
            if ci.get('defaultModel') or ci.get('defaultEffort'):
                v['workerDefaults']={'codex':{k:v for k,v in (('model',ci.get('defaultModel')),('effort',ci.get('defaultEffort'))) if v}}
        v['sourceVersion']=digest(bindings(s['plan'],s['refs']))
        if s['phase']=='delivered':
            try:
                if any(current(clean(self.root,k))!=t for k,t in (s['deliveries'][-1]['after'] if s.get('deliveries') else collect(s)).items()):v['phase']='drift'
            except (OSError,ValueError):v['phase']='drift'
        return v
    def propose(self,s,p,preview,*,rebase=False):
        drifted=[]
        refs,base=snapshot(self.root,p)
        if self.host:
            need(not any(k.lower()=='output.md' and k!='output.md' or k.lower().startswith('output.md/') for k in base),'report_path')
            s['reviewNode']=review_node(p)
            s['reportBase']=current(clean(self.root,'output.md'))
            s.pop('report',None)
        if s['v']:
            need(not s.get('pending'),'pending_delivery')
            guard_tests(s['plan'],p)
            delivered=collect(s) if s['phase']=='delivered' else {}
            drifted=[k for k in base if k in s['base'] and base[k]!=delivered.get(k,s['base'][k])]
            if drifted:
                need(rebase is True,'conflict')
                preview=True
            s['versions'].append(dict(v=s['v'],plan=s['plan'],revision=s['revision'],done=s['done']))
        if any(n.get('provider') for n in p['nodes']):
            need(p.get('authorizeModels') is True,'model_authorization')
        
        kept=retain(s,p,refs,drifted) if s['v'] else {}
        decision=workspace.check_plan(self.store,p,decide(p,kept))
        if s['v']:
            leases.revoke(s,list(s['active']),'superseded')
        s.update(v=s['v']+1,held=[],plan=p,decision=decision,refs=refs,base=base,done=kept,active={},checks=[],revision=None,error=None)
        s['retryApproved']={}
        s.pop('observation',None);s.pop('challenge',None)
        if p.get('visibleRequired') and not p.get('visible'):
            decision.update(block='visible_host_unavailable',recover='provide a visible panel test with file, button, watch, expected')
        s['phase']='blocked' if 'block' in decision else 'approval' if preview or p.get('confirm') or p.get('authorizeModels') or p.get('authorizeWorkspace') else 'running'
        note(s,'plan',decision=decision,managerReason=p.get('managerReason'),phase=s['phase'],retained=list(kept),rebased=drifted,inputs=bindings(p,refs))
    def prepare(self,s,rollback):
        need(not s.get('pending'),'pending_delivery')
        if rollback:
            need(s.get('deliveries'),'no_delivery')
            last=s['deliveries'][-1]
            before,after=last['after'],last['before']
        else:
            need(s['phase']=='review' and s['revision']==review_revision(s,s['checks']),'review')
            need(snapshot(self.root,s['plan'])[0]==s['refs'],'stale_input')
            before,after=s['base'],collect(s)
            need(set(before)==set(after),'incomplete')
            approved=s['revision'];final(s,mandatory=self.host is not None)
            need(s['phase']=='review' and s['revision']==approved,'integration')
            if 'reviewNode' in s:
                need(s.get('report') and s['reviewNode']['status']=='done','report')
                before={**before,'output.md':s['reportBase']}
                after={**after,'output.md':s['report']}
        for k in before:need(current(clean(self.root,k))==before[k],'conflict')
        s['pending']=dict(before=before,after=after,rollback=rollback,v=s['v'])
        s['phase']='applying'
    def apply(self,key):
        with self.tx() as db:
            s=self.get(db,key);p=s.get('pending')
            if not p:return self.public(s)
            try:
                for k,old in p['before'].items():
                    need(current(clean(self.root,k)) in (old,p['after'][k]),'conflict')
                for k,t in p['after'].items():
                    f=clean(self.root,k);prev=current(f)
                    need(prev in (t,p['before'][k]),'conflict')
                    if prev!=t:write(f,t)
                need(all(current(clean(self.root,k))==v for k,v in p['after'].items()),'delivery')
            except Exception as e:
                s.update(phase='interrupted',error=str(e))
            else:
                if p['rollback']:
                    if not p.get('partial'):s['deliveries'].pop()
                else:s['deliveries'].append(p)
                s.update(phase='rolled_back' if p['rollback'] else 'delivered',pending=None,error=None)
            note(s,s['phase']);self.save(db,s)
            return self.public(s)
    def checked(self,s):
        need(snapshot(self.root,s['plan'])[0]==s['refs'],'stale_input')
    def commit(self,s,arg):
        i=arg['node'];a=s['active'].get(i)
        need(a and a.get('manual') and a['id']==arg['attempt'] and s['phase']=='running','stale_attempt')
        n=next(n for n in s['plan']['nodes'] if n['id']==i)
        job=makejob(s,n)
        need(digest(job)==a['input'],'stale_input')
        val=arg.get('value')
        if n.get('files'):
            from worker import materialize
            import tempfile
            need(('edits' in arg)!=('editsJSON' in arg),'edit_source')
            raw=arg['editsJSON'] if 'editsJSON' in arg else dump(arg['edits'])
            with tempfile.TemporaryDirectory(dir=self.store,prefix='patch-') as folder:
                val=materialize(folder,n['files'],raw,s['base'])
        record=next(x for x in s['attempts'] if x['id']==a['id'])
        integrate(s,n,job,dict(value=val),record)
        record['end']=clock()
        del s['active'][i]
        if record.get('error'):s.update(phase='repair',error=record['error'])
    def call(self,op,arg):
        if op in ('recover','delivery') and 'run' in arg:
            arg=dict(arg,id=arg['run'])
            if 'version' in arg:arg['v']=arg['version']
        if op=='delivery':return controls.wait_for(self,arg)
        if op in ('start','propose','context') and 'plan' not in arg and 'nodes' in arg:
            arg={'plan':arg,'preview':arg.get('preview',False) or arg.get('execution')=='preview'}
        if op in ('context','start','propose','revise') and 'plan' in arg:
            plan=arg['plan']
            need(isinstance(plan,dict) and 'nodes' in plan,'plan_required')
            if arg.get('execution')=='preview':arg['preview']=True
            if arg.get('confirm'):plan['confirm']=True
            if 'files' in arg:
                need(not set(arg['files'])-{k for n in plan['nodes'] for k in n.get('files',[])},'file_scope')
        transaction=self.ro if op in ('history','status','context','view_load') else self.tx
        with transaction() as db:
            if getattr(self,'binding_key',None):
                row=db.execute('select root from thread_roots where thread=?',(self.binding_key,)).fetchone()
                need(row and row[0]==str(self.root),'workspace_changed')
            if op=='history' and 'id' not in arg:
                return [dict(id=x['id'],phase=self.public(x)['phase'],v=x['v'],name=x['plan'].get('name')) for b, in db.execute('select body from runs where owner=? order by rowid desc',(self.session,)) if (x:=json.loads(b))]
            if op=='context':
                if 'excerpts' in arg:
                    need(not {'plan','survey','inspect','read'}.intersection(arg),'context_conflict')
                    return dict(excerpts=references.excerpts(self.root,arg['excerpts'],clean))
                if 'survey' in arg:
                    from split_advice import recommend
                    q=arg['survey']
                    need(not {'plan','read'}.intersection(arg) and isinstance(q,dict),'context_conflict')
                    facts=q.get('facts',{})
                    if 'inspect' in arg:
                        need('facts' not in q,'context_conflict')
                        facts=references.inspect(self.root,arg,clean)['project']['facts']
                        need(all(f in facts for c in q['choices'] for role in c['roles'] for f in role['files']),'scope')
                    return dict(advice=recommend(q['decision'],q['choices'],facts,
                                remaining=q.get('remaining'),needs_workspace=q.get('needsWorkspace',False),
                                limit=q.get('limit',4)),advisoryOnly=True)
                if 'inspect' in arg or 'read' in arg:
                    need('plan' not in arg,'context_conflict')
                    return references.inspect(self.root,arg,clean)
                prior=self.get(db,arg['id']) if 'id' in arg else None
                if prior is not None:
                    need(type(arg.get('v')) is int and arg['v']==prior['v'],'stale')
                resources=routing.facts(db,self.session,prior)
                if 'plan' not in arg and prior is None:
                    return dict(root=str(self.root),workspaceTools=workspace.catalog(self.store),**resources,
                        limits=dict(nodes=24,limit=4,bytes=192000,fullFiles=16,nodeReferences=16,workspaceCheckout=True,ranges=48,excerptJSON=48000,scanBytes=2000000),visibleBrowser=False,embeddedPanel='requires visible host')
                if 'plan' in arg:
                    p=arg['plan'];refs,_=snapshot(self.root,p)
                    if prior:guard_tests(prior['plan'],p)
                    kept=retain(prior,p,refs) if prior else {}
                    trial=dict(prior or dict(v=0,attempts=[],usage=[],active={}))
                    trial.update(plan=p,done=kept,v=trial['v']+1,draining={**trial.get('draining',{}),**trial['active']},active={})
                else:
                    trial=prior;p=prior['plan'];refs=prior['refs']
                decision=workspace.check_plan(self.store,p,decide(p,trial['done']))
                options=routing.advice(trial,resources)
                return dict(decision=decision,outlook=routing.outlook(trial,decision,options),
                            inputs=bindings(p,refs),resources=resources,workspaceTools=workspace.catalog(self.store),
                            routes=options,retained=list(trial['done']),
                            decisionRequest=routing.request(prior) if prior else None)
            if op in ['start','propose']:
                s=dict(id=uid(),v=0,events=[],attempts=[],mail=[],usage=[],versions=[],deliveries=[],created=clock())
                self.propose(s,arg['plan'],op=='propose' or arg.get('preview',False),rebase=arg.get('rebase') is True)
            else:
                s=self.get(db,arg['id'])
                if op in ('status','history','delivery'):
                    result=self.public(s)
                    if arg.get('compact'):
                        return {k:result[k] for k in ('id','v','phase','error','progress','meter','awaiting','revision','running','refresh','draining','decisionRequest')}
                    return result
                need(type(arg.get('v')) is int and arg.get('v')==s['v'],'stale')
                if op in ('view_load','view_save'):
                    return visible.view(db,s,op,arg)
                if op in ('prepare_view','observe_view'):
                    result=visible.interact(s,op,arg,collect(s));note(s,op)
                    self.save(db,s);return result
                if op in ('hold','release','stop'):controls.control(s,op,arg)
                elif op=='recover' and arg.get('action')=='refresh':
                    self.checked(s)
                    i=arg['node'];a=s['active'].get(i)
                    need(s['phase']=='running' and a and a.get('manual') and a['id']==arg.get('ticket'),'ticket')
                    need(i in self.public(s)['refresh'],'not_stale')
                    controls.revoke(s,[i],'stale_input')
                    note(s,'refresh',node=i,old=arg['ticket'])
                elif op=='recover' and arg.get('action'):
                    answer=controls.recovery(self,s,arg)
                    if answer is not None:return answer
                    note(s,'recovery',action=arg['action'],reason=arg['reason'],node=arg['node'])
                elif op=='revise':self.propose(s,arg['plan'],True,rebase=arg.get('rebase') is True)
                elif op=='concern':
                    need(s['phase'] in ('running','review','conflict','repair') and arg.get('text'),'phase')
                    s.setdefault('concerns',[]).append(arg['text'])
                    if s['phase']=='review':final(s,mandatory=self.host is not None)
                elif op=='resolve':
                    need(s.get('concerns') and arg.get('reason'),'decision')
                    note(s,'ruling',reason=arg['reason'],concerns=s.pop('concerns'))
                    if s['phase']=='conflict':final(s,mandatory=self.host is not None)
                elif op=='commit':self.commit(s,arg)
                elif op=='rollback':
                    if s.get('pending'):
                        pen=s['pending'];need(not pen['rollback'],'pending_delivery')
                        pen.update(before=pen['after'],after=pen['before'],rollback=True,partial=True)
                        s['phase']='applying'
                    else:
                        need(s['phase']=='delivered','phase')
                        self.prepare(s,True)
                elif op=='recover' and s.get('pending'):s['phase']='applying'
                elif op in ('recover','resume','retry') and s['phase']=='blocked' and s['plan'].get('authorizeWorkspace'):
                    self.propose(s,s['plan'],True)
                elif op=='approve':
                    need(s['phase']=='approval','approval')
                    self.checked(s)
                    d=workspace.check_plan(self.store,s['plan'],s['decision'])
                    s['phase']='blocked' if d.get('block') else 'running'
                elif op=='merge':
                    need(s['phase']=='review' and arg.get('revision')==s['revision'],'review')
                    self.prepare(s,False)
                else:
                    if op in ('resume','recover','retry'):
                        need(not s['plan'].get('visibleRequired') or s['plan'].get('visible'),'visible_host_unavailable')
                        self.checked(s)
                    need(route(s,op,arg,note),'operation')
                    if op in ('retry','resume','recover'):
                        s['retryApproved']=routing.retry_nodes(s,op)
                note(s,op)
            if s['phase']=='running' and (not s['active'] or all(a['owner']==self.owner for a in s['active'].values())):s['scheduler']=self.owner
            self.save(db,s);result=self.public(s)
        # All revocations move launched leases into draining. Signal only after commit.
        if s.get('draining') and hasattr(self,'_cancel_lock'):
            with self._cancel_lock:
                for ticket in s['draining']:
                    if ticket in self._cancels:self._cancels[ticket].set()
        if s['phase']=='applying':return self.apply(s['id'])
        if s['phase']=='running':self.pump(s['id'])
        return result
    def pump(self,key):
        jobs=[]
        with self.tx() as db:
            s=self.get(db,key)
            if s['phase']!='running':return
            if s.get('active') and any(a.get('owner')!=self.owner for a in s['active'].values()):return
            if s.get('scheduler',self.owner)!=self.owner:return
            leases.reap(s,self.store)
            draining=list(s.get('draining',{}).values())
            foreign=any(a['owner']!=self.owner for a in draining)
            p=s['plan'];c=s['decision']['chosen']
            if len(s['done'])==len(p['nodes']):final(s,mandatory=self.host is not None)
            else:
                queue=available(p,c,set(s['done']),s['active'],s.get('held',[]),draining)
                if not queue and not s['active'] and s.get('held'):s['phase']='held'
                # Only admit this ready batch after all checks pass. Reservations
                # on the private map are visible to subsequent price checks, but
                # never to history, callbacks, retries or an unpaid worker.
                staged=[]
                trial=dict(s,active=s['active'].copy())
                facts=routing.facts(db,self.session,s,brief=True) if any(x.get('provider') for x in queue) else None
                for n in queue:
                    i=n['id'];job=makejob(s,n);role=c['roles'][i]
                    original=n
                    if n.get('provider'):
                        retry=s.get('retryApproved',{}).get(i)
                        tried=set() if retry=='retry' else routing.used(s,n,sent_only=bool(retry))
                        match=routing.compare(trial,n,facts,tried)
                        note(s,'route',node=i,**match)
                        if match['selected'] is None:
                            reasons={x['excluded'] for x in match['comparison']}
                            if 'budget' in reasons:
                                s.update(phase='budget',error='budget_or_usage_missing');note(s,'budget')
                            elif 'unavailable' in reasons:
                                s.update(phase='blocked',error='model_unavailable' if n['provider']=='chat' else n['provider']+'_unavailable')
                                note(s,'capability',recover='refresh context, restore model or revise')
                            else:
                                s.update(phase='repair',error='choices_exhausted')
                            break
                        n=routing.effective(n,match['selected'])
                    if not can_afford(trial,n):
                        s.update(phase='budget',error='budget_or_usage_missing');note(s,'budget');break
                    if 'workspace' in n:
                        try:allowed=workspace.permission(self.store,n)
                        except (ValueError,KeyError,OSError):allowed=None
                        if not allowed:
                            s.update(phase='blocked',error='tool_unavailable')
                            note(s,'capability',recover='restore same tool and reapprove');break
                    if sum(x['node']==i and x['v']==s['v'] and not x.get('notSent') and x.get('error')!='stale_input' for x in s['attempts'])>=3:
                        s.update(phase='blocked',error='retry_limit');break
                    a=dict(node=i,bindings=job.get('bindings',{}),upstream={k:{'attempt':s['done'][k]['attempt'],'digest':s['done'][k]['sha']} for k in n.get('needs',[])},definition=digest(original),manual='action' not in n and 'workspace' not in n and not n.get('provider'),provider=n.get('provider'),reserve=n.get('credits',0),id=uid(),v=s['v'],input=digest(job),role=role,start=clock(),owner=self.owner,hostPid=os.getpid(),hostBirth=self.birth)
                    if n.get('provider'):
                        a.update(model=n.get('model'),effort=n.get('effort'),kind=n.get('kind','implement'),effective=digest(n))
                        if n['provider']=='codex' and facts:
                            ci=facts.get('workers',{}).get('codex',{})
                            if ci.get('defaultModel') and not n.get('model'):a['observedModel']=ci['defaultModel']
                            if ci.get('defaultEffort') and not n.get('effort'):a['observedEffort']=ci['defaultEffort']
                    trial['active'][i]=a
                    staged.append((n,a,job))
                if s['phase']=='running':
                    for n,a,job in staged:
                        i=n['id']
                        s.get('retryApproved',{}).pop(i,None)
                        s['active'][i]=a;s['attempts'].append(a)
                        if not a['manual']:jobs.append((key,n,a,job))
                elif queue:
                    note(s,'batch_deferred',nodes=[n['id'] for n in queue],reason=s.get('error'),blockedAt=i)
            self.save(db,s)
        if foreign and s['phase']=='running':self.watch_release(key)
        for args in jobs:threading.Thread(target=self.launch,args=args,daemon=True).start()
    waking=set()
    wake_lock=threading.Lock()
    def watch_release(self,key):
        token=(self.owner,key)
        with self.wake_lock:
            if token in self.waking:return
            self.waking.add(token)
        def again():
            with self.wake_lock:self.waking.discard(token)
            self.pump(key)
        timer=threading.Timer(.12,again);timer.daemon=True;timer.start()
    def launch(self,key,n,a,job):
        revoked=False
        try:
            if n.get('provider') or a['role']=='manager':
                with self.tx() as db:
                    s=self.get(db,key)
                    revoked=s['active'].get(n['id'],{}).get('id')!=a['id']
                    need(not revoked,'revoked_before_start')
                    if n.get('provider'):
                        other={i:x for i,x in s['active'].items() if i!=n['id']}
                        trial=dict(s,active=other,attempts=[x for x in s['attempts'] if x['id']!=a['id']])
                        if s['phase']!='running' or not can_afford(trial,n):
                            del s['active'][n['id']]
                            next(x for x in s['attempts'] if x['id']==a['id']).update(notSent=True,revoked=clock(),end=clock())
                            if s['phase']=='running':s.update(phase='budget',error='budget_or_usage_missing')
                            note(s,'withdrawn_before_request',node=n['id'],ticket=a['id'],reason=s['phase'])
                            self.save(db,s);return
                    if n.get('provider') in ('codex','agent'):
                        remaining=None
                        if n['provider']=='agent' and s['plan'].get('budget') is not None:
                            spent=totals(s)['reported']['credits'] or 0
                            reserved=sum(x['reserve'] for x in [*other.values(),*s.get('draining',{}).values()])
                            remaining=max(0.0,s['plan']['budget']-spent-reserved)
                        upstream={path:text for dep in ancestors(s['plan'],n['id']) for path,text in s['done'][dep]['files'].items()}
                if n.get('provider') in ('codex','agent'):
                    with self.connection() as monitor:
                        cancel=LeaseCancel(monitor,key,n['id'],a['id'])
                        with self._cancel_lock:self._cancels[a['id']]=cancel
                        try:
                            args=(self.root,self.store,key,a['id'],n,job,upstream,cancel)
                            def report(info):
                                with self.tx() as udb:
                                    us=self.get(udb,key)
                                    if us['active'].get(n['id'],{}).get('id')!=a['id']:return
                                    row=next(x for x in us['attempts'] if x['id']==a['id'])
                                    for rk in ('pid','observedModel','observedEffort','threadId','turnId'):
                                        if rk in info:row[rk]=info[rk]
                                    if 'pid' in info:us['active'][n['id']]['workerPid']=info['pid']
                                    if info.get('workerBirth') is not None:us['active'][n['id']]['workerBirth']=info['workerBirth']
                                    self.save(udb,us)
                            if n['provider']=='agent':
                                result=agent_worker.run_agent_task(*args,budget_limit=remaining,on_update=report)
                            else:
                                result=codex_worker.run_codex_task(*args,on_update=report)
                        finally:
                            with self._cancel_lock:self._cancels.pop(a['id'],None)
                else:result=provider.request(job,n) if n.get('provider') else execute(job)
            else:
                cwd=self.store/key/a['id'];cwd.mkdir(parents=True)
                with self.tx() as db:
                    s=self.get(db,key)
                    active=s['active'].get(n['id'])
                    if not active or active['id']!=a['id']:raise Refusal('revoked_before_start')
                    ws='workspace' in n
                    payload=workspace.prepare(self.store,cwd,n,job) if ws else job
                    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','PATHEXT','PROGRAMFILES','PROGRAMDATA')}
                    if ws:
                        env.update(TEMP=str(cwd),TMP=str(cwd),PATH=str(Path(env['SystemRoot'])/'System32') if 'SystemRoot' in env else str(Path(os.environ['SYSTEMROOT'])/'System32'))
                        if payload['exe']:
                            env.update({k:v for k,v in os.environ.items() if k.upper() in ('USERPROFILE','LOCALAPPDATA','APPDATA','PATH')})
                    script='work_runner.py' if ws else 'unit.py'
                    proc=subprocess.Popen([sys.executable,'-I','-B','-S',str(HOME/script)],stdin=-1,stdout=-1,stderr=-1,cwd=cwd,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    try:
                        active.update(workerPid=proc.pid,workerBirth=leases.birth(proc.pid))
                        self.save(db,s)
                    except Exception:
                        proc.kill();proc.wait();raise
                try:raw,err=proc.communicate(dump(payload).encode(),timeout=45 if ws else 30)
                except subprocess.TimeoutExpired:proc.kill();proc.wait();raise Refusal('timeout')
                finally:
                    if proc.poll() is None:proc.kill();proc.wait()
                result=json.loads(raw)
                need(proc.returncode==0,'process')
        except Exception as e:
            result=dict(error=str(e)[:150])
            if revoked and n.get('provider'):result['notSent']=True
        self.finish(key,n,a,job,result)
    def finish(self,key,n,a,job,result):
        with self.tx() as db:
            s=self.get(db,key);i=n['id']
            if 'workerMeta' in result:
                next(x for x in s['attempts'] if x['id']==a['id'])['workerMeta']=result['workerMeta']
            if result.get('usage'):
                ident=dict(key=a['id'],role='node',attempt=a['id'])
                try:account(s,dict(**ident,**result['usage']))
                except (ValueError,TypeError,OverflowError):
                    # An invalid report must not strand a running or retiring slot.
                    note(s,'invalid_usage',attempt=a['id'])
                    if not any(x['key']==a['id'] for x in s['usage']):
                        account(s,dict(**ident,requests=1))
                    result={'error':'invalid_usage'}
            if s['active'].get(i,{}).get('id')!=a['id'] or s['v']!=a['v']:
                retired=s.get('draining',{}).pop(a['id'],{})
                row=next(x for x in s['attempts'] if x['id']==a['id'])
                row.update(end=clock(),pid=result.get('pid',retired.get('workerPid')))
                if n.get('provider') and result.get('notSent'):row['notSent']=True
                note(s,'late',attempt=a['id']);self.save(db,s)
                if s['phase']=='running':self.watch_release(key)
                return
            del s['active'][i]
            record=next(x for x in s['attempts'] if x['id']==a['id'])
            record.update(end=clock(),pid=result.get('pid',record.get('pid')))
            for rk in ('observedModel','observedEffort','threadId','turnId'):
                if result.get(rk):record[rk]=result[rk]
            if n.get('provider') and result.get('notSent'):record['notSent']=True
            if result.get('message'):s['mail'].append(dict(id=len(s['mail'])+1,sender=i,to='manager',text=result['message'],at=clock(),v=s['v']))
            try:
                need(digest(job)==record['input'],'stale_input')
                integrate(s,n,job,result,record)
            except Exception as e:record['error']=str(e)
            if 'error' in record:
                error=record['error']
                options=next(x for x in s['plan']['nodes'] if x['id']==i)
                retry=False
                if n.get('provider') and options.get('fallbacks') and routing.retryable(error):
                    used=routing.used(s,options)
                    choice=routing.compare(s,options,routing.facts(db,self.session,s,brief=True),used)
                    retry=s['phase']=='running' and any(r['excluded']!='attempted' for r in choice['comparison'])
                    note(s,'reconsider',node=i,ticket=a['id'],error=error,continueWithinApproval=retry,**choice)
                if not retry and s['phase']=='running':
                    phase='blocked' if error in ('model_unavailable','codex_unavailable','agent_unavailable') else 'repair'
                    s.update(phase='budget' if error=='budget_exceeded' else phase,error=error)
                elif s['phase']=='paused':s['error']=error
            self.save(db,s)
        self.pump(key)


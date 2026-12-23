"""Operations are invoked inside a single SQLite writer transaction."""
from planner import need,digest,dump,amount,decide
import time,os
from leases import revoke
def totals(s):
    fields=['requests','input','cached','output','credits']
    known={k:sum(x[k] for x in s['usage'] if x.get(k)!=None) for k in fields}
    seen={x['attempt'] for x in s['usage'] if x.get('final') and x.get('attempt')}
    missing=[a['id'] for a in s['attempts'] if a.get('provider') and not a.get('notSent') and a['id'] not in seen]
    absent={k:[x['key'] for x in s['usage'] if x.get(k) is None] for k in fields}
    parts={}
    for role in ['manager','node','route']:
        group=[x for x in s['usage'] if x['role']==role]
        parts[role]={}
        for k in fields:
            values=[x[k] for x in group if x.get(k) is not None]
            parts[role][k]=sum(values) if values else None
        valid=[x for x in group if x.get('input') is not None and x.get('cached') is not None]
        parts[role]['uncached']=sum(x['input']-x['cached'] for x in valid) if valid else None
    return dict(byRole=parts,unknownByField=absent,reported={k:known[k] if any(x.get(k)!=None for x in s['usage']) else None for k in fields},
        missing=missing,managerReported=any(x['role']=='manager' for x in s['usage']),
        unknownCredits=[x['key'] for x in s['usage'] if x.get('credits') is None])
def account(s,row):
    need(isinstance(row,dict) and row.get('role') in ('manager','node','route'),'usage_role')
    key=row.get('key')
    need(isinstance(key,str) and key,'usage_key')
    if row['role']=='node':
        need(any(a['id']==row.get('attempt') for a in s['attempts']),'unknown_attempt')
        need(key==row['attempt'],'usage_key')
    else:
        need('attempt' not in row and not any(a['id']==key for a in s['attempts']),'usage_key')
    if 'final' in row:need(type(row['final']) is bool,'invalid_usage')
    old=next((x for x in s['usage'] if x['key']==key),None)
    if old:
        need(all(k not in row or digest(row[k])==digest(v) for k,v in old.items() if v is not None),'usage_conflict')
        row={**old,**row}
    for k in ('input','cached','output','requests','total'):
        v=row.get(k)
        if v is not None:need(type(v) is int and 0<=v<10**14,'invalid_usage')
    credits=row.get('credits')
    if credits is not None:need(type(credits) in (float,int) and 0<=credits<=1e100,'invalid_usage')
    inp=row.get('input')
    if inp is not None:
        if row.get('cached') is not None:need(row['cached']<=inp,'invalid_usage')
        if row.get('total') is not None and row.get('output') is not None:need(row['total']==inp+row['output'],'invalid_usage')
    # Validate the complete replacement before touching the prior observation.
    if old:s['usage'].remove(old)
    s['usage'].append(row)
def can_afford(s,n):
    budget=s['plan'].get('budget')
    if budget is None:return True
    t=totals(s);known=t['reported']['credits'] or 0
    pending=sum(a.get('reserve',0) for a in [*s['active'].values(),*s.get('draining',{}).values()])
    if n.get('provider') and (n.get('credits') is None or t['unknownCredits'] or set(t['missing'])-{a['id'] for a in s['active'].values()}):return False
    return known<budget and known+pending+n.get('credits',0)<=budget
def guard_tests(old,new):
    # Keep required behaviour, including the operand behind a verifier's self.
    # Additional checks are allowed; expected data remain versioned inputs.
    need(new.get('minTests',0)>=old.get('minTests',0),'weakened')
    if 'targetCredits' in old:
        need('targetCredits' in new and new['targetCredits']<=old['targetCredits'],'weakened')
    from collections import Counter
    by={n['id']:n for n in new['nodes']}
    def unique(spec,name):
        rows=[t for t in spec.get('tests',[]) if t.get('id')==name]
        return rows[0] if len(rows)==1 else None
    def operands(t):
        return Counter(digest(c['expr']) for c in t.get('checks',[]) if 'expr' in c)
    def reads(expr):
        if not isinstance(expr,dict):return set()
        if expr.get('op')=='read':return {expr['key']}
        return set().union(*(reads(v) for v in expr.get('args',[])))
    original={n['id']:n for n in old['nodes']}
    from functools import lru_cache
    @lru_cache(None)
    def upstream_file(key):
        n=original.get(key)
        return bool(n and (n.get('files') or any(upstream_file(dep) for dep in n.get('needs',[]))))
    bound=set()
    def bind(key):
        if key in bound:return
        bound.add(key)
        if key.startswith('file:'):
            owners=lambda p:[n['id'] for n in p['nodes'] if key[5:] in n.get('files',[])]
            need(owners(old)==owners(new),'weakened')
            for writer in owners(old):bind(writer)
        elif key.startswith('ref:'):
            need(digest(old.get('refs',{}).get(key[4:]))==digest(new.get('refs',{}).get(key[4:])),'weakened')
        else:
            src=original.get(key)
            if src is None:return
            target=by.get(key)
            need(target and set(src.get('files',[]))<=set(target.get('files',[])),'weakened')
            # Walk the old data path, never the manager's proposed replacement.
            # Preserve each observer, including an unlabelled read-through
            # node. A leaf producer may still fix the actual artifact.
            deps=reads(src.get('action'))
            dynamic='action' not in src
            if dynamic:
                deps.update(src.get('needs',[]))
                deps.update('ref:'+key for key in src.get('read',[]))
            # A chosen tool is a part of the measurement, independent of label.
            observer=('workspace' in src or src.get('kind')=='verify' or
                      (not src.get('files') and (deps or dynamic)) or any(upstream_file(k) for k in deps))
            if observer:
                if src.get('fallbacks'):need(digest(src.get('credits'))==digest(target.get('credits')),'weakened')
                for attr in ('action','provider','task','model','effort','fallbacks','routing','kind','files','workspace','checkout','tools','needs','read'):
                    # The registered leaf writer produces the actual deliverable.
                    # Allow re-deployment under the same grant name. check_plan
                    # validates current version/access before any new approval.
                    if attr=='workspace' and src.get('files') and not src.get('needs') and src.get(attr):
                        need(src[attr]['tool']==target.get(attr,{}).get('tool'),'weakened')
                        continue
                    need(digest(src.get(attr))==digest(target.get(attr)),'weakened')
            if dynamic:
                need(set(src.get('needs',[]))==set(target.get('needs',[])),'weakened')
            for dep in deps:bind(dep)
    for prior,after in [(old,new)]+[(n,by.get(n['id'],{})) for n in old['nodes']]:
        for name in prior.get('required',[]):
            need(name in after.get('required',[]),'weakened')
            t=unique(prior,name)
            if t is None:continue
            nxt=unique(after,name)
            need(nxt is not None,'weakened')
            # A prose requirements statement or a named requirements list
            # binds expected values too. Generic metadata (currency, etc.)
            # still allows versioned expected outputs for changing input data.
            contract=old.get('contract')
            declared=contract if isinstance(contract,str) else contract.get('requirements') if isinstance(contract,dict) else None
            if declared:
                need(digest(contract)==digest(new.get('contract')),'weakened')
                before=Counter(map(digest,t.get('checks',[])))
                need(not (before-Counter(map(digest,nxt.get('checks',[])))),'weakened')
            if 'suite' in t:
                need(all(t.get(k)==nxt.get(k) for k in ('suite','case','sha256')),'weakened')
                for dep in prior.get('needs',[]):bind(dep)
                need(set(prior.get('needs',[]))<=set(after.get('needs',[])),'weakened')
            else:
                need('suite' not in nxt and not (operands(t)-operands(nxt)),'weakened')
                for c in t.get('checks',[]):
                    for key in reads(c.get('expr')):
                        if key=='self' and prior is not old:
                            bind(prior['id'])
                        else:bind(key)
def route(s,op,arg,note):
    phase=s['phase']
    if op=='send':
        to=arg['to'];p=s['plan']
        need(to in ['manager']+[n['id'] for n in p['nodes']],'recipient')
        need(isinstance(arg.get('text'),str) and 0<len(arg['text'])<=4096,'message')
        if 'replyTo' in arg:need(any(x['id']==arg['replyTo'] for x in s['mail']),'reply')
        s['mail'].append(dict(id=len(s['mail'])+1,to=to,text=arg['text'],replyTo=arg.get('replyTo'),sender='manager',at=time.time(),v=s['v']))
    elif op=='usage':account(s,arg['row'])
    elif op=='reject':
        need(phase in ('approval','review','conflict','repair'),'phase')
        s.update(phase='rejected',error=arg.get('reason','rejected'))
    elif op=='pause':
        need(phase in ('running','input'),'phase')
        s['phase']='paused'
    elif op in ('resume','recover','retry'):
        need(phase in ('running','paused','repair','input','budget','blocked'),'phase')
        if phase in ('running','input'):need(op=='recover','active')
        if op=='recover':
            revoke(s,list(s['active']),'lost_or_cancelled')
        if phase=='repair':need(not s['active'],'active')
        decision=decide(s['plan'],s['done'])
        s.update(decision=decision,error=None,phase='blocked' if 'block' in decision else 'running')
        note(s,'recompare',decision=decision)
    else:return False
    return True
def amend(prior,change):
    from source_edits import expand
    if isinstance(change,dict):
        if change=={'unchanged':True}:
            need(prior is not None,'baseline');return prior
        change=[change]
    return expand(change,prior)


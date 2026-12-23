"""Translate historical state into anonymous timing and quality observations."""
from pathlib import PurePath
from cost_profile import observe,count,calibrate,usage
from brief import receipt

def category(name):
    p=PurePath(name.lower())
    if p.name=='project.md':return 'status'
    if p.name.startswith(('test.','test_')) or p.stem.endswith(('_test','.test','.spec')):return 'test'
    for kind,extensions in [('doc','md txt rst'),('style','css scss'),('page','html htm jsx tsx vue'),('code','py js ts rs go java cpp cs c')]:
        if p.suffix[1:] in extensions.split():return kind
    return 'other'

def measure(task):
    m=task.get('meter') or {}
    tokens=usage(m,task.get('tokens'))
    a,b=task.get('started'),task.get('finished')
    seconds=(b-a)/1000 if count(a) and count(b) and 0<b-a<7200000 else None
    return dict(tokens=tokens,seconds=seconds,**(observe(m,task.get('requestCount'),task.get('contextBytes')) if tokens else {}))

def reasons(s):
    result=set()
    if s.get('status')!='delivered':result.add('failed')
    if not all(t.get('status')=='done' for k,t in s['tasks'].items() if k!=s.get('final')):result.add('unfinished')
    if any(s.get('previous',{}).values()):result.add('retry')
    if s.get('versions'):result.add('revised')
    checks=[]
    for e in s['events']:
        kind=e.get('kind')
        if kind in ('pause','review','suspended','reused','revised','retry'):result.add(kind)
        if kind=='integration':checks.append(e)
    if 'integration' in s:
        final=s['integration']
        if not isinstance(final,dict) or final.get('ok') is not True:result.add('integration')
    if not checks:result.add('missing_integration')
    elif len(checks)!=1 or checks[0].get('ok') is not True or checks[0].get('revision',0)!=0:result.add('integration')
    for t in s['tasks'].values():
        if t.get('recoveries') or t.get('attempt',1)>1:result.add('retry')
        if t.get('reused'):result.add('reused')
        if any(v.get('ok') is not True for v in t.get('validation',[])):result.add('validation')
        if t.get('status','done')!='done':result.add('unfinished')
    for n in s['plan']['nodes']:
        if n['id']==s['final'] and n.get('mode')=='pm':
            if len(s['tasks'][n['id']].get('contributions',[]))!=int(bool(n.get('files'))):result.add('contributions')
    return result

def rows(state):
    ok=not reasons(state)
    result=[]
    for n in state['plan']['nodes']:
        files=n.get('files',[])
        if not files:continue
        task=state['tasks'][n['id']]
        role='pm' if n.get('mode')=='pm' else n.get('delivery','source')
        result.append(dict(mode=role,kinds=sorted(map(category,files)),ok=ok,model=task.get('model'),
                           effort=task.get('effort'),**measure(task)))
    return result

def report(state):
    why=reasons(state)
    attempts=[]
    for k,t in state['tasks'].items():
        prev=state.get('previous',{}).get(k,[])
        for ix,item in enumerate([*prev,t]):
            metric=measure(item)
            manager=k==state['final']
            if metric['seconds'] is None:why.add('missing_duration')
            if not manager:
                if metric['tokens'] is None:why.add('missing_usage')
                if 'contextBytes' not in metric:why.add('missing_dimensions')
            for field in ('contextBytes','requestCount','tokens'):
                value=item.get(field)
                if field=='tokens':field='totalTokens'
                metric[field]=value if count(value) else None
            attempts.append(dict(role='final' if manager else 'worker',previous=ix<len(prev),**metric))
    records=rows(state)
    estimates=[]
    for i,r in enumerate(records):
        fit=calibrate(records,r['kinds'],r['model'],r['effort'],r['mode'],r.get('contextBytes'),r.get('requestCount'),strict=True)
        if fit:estimates.append(dict(index=i,**fit))
    clean=receipt({k:state[k] for k in ('diagnostic','integration') if k in state})
    return dict(attempts=attempts,firstPass=not reasons(state),reasons=sorted(why),withinRun=estimates,diagnostics=clean)


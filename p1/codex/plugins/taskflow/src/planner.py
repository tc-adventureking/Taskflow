"""One ready queue for projection and live leases. All times in seconds."""
import re,math,hashlib,json
def dump(x):
    return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def digest(x):
    return hashlib.sha256(dump(x).encode()).hexdigest()
class Refusal(ValueError): pass
def need(ok,message):
    if not ok: raise Refusal(message)
def amount(n):
    need(type(n) in (int,float) and math.isfinite(n) and n>=0,'cost')
    return n
def check(p):
    need(not {'economy','balance'}.intersection(p),'retired_option')
    if 'managerReason' in p:need(isinstance(p['managerReason'],str) and 0<len(p['managerReason'].strip())<=2048,'manager_reason')
    if 'minTests' in p:need(type(p['minTests']) is int and 1<=p['minTests']<=10000,'min_tests')
    if 'budgetReason' in p:
        why=p['budgetReason']
        need(isinstance(why,str) and why.strip() and len(why)<=160,'budget_reason')
    if 'targetCredits' in p:
        cap=p['targetCredits']
        need(type(cap) in (float,int) and 0<cap<=1000000,'target_credits')
        need('budget' not in p or (type(p['budget']) in (int,float) and p['budget']==cap),'budget_conflict')
        p['budget']=cap
    nodes=p['nodes']
    for n in nodes:
        if 'seconds' not in n and n.get('task'):
            n['seconds']=max(1,len(n['task'].encode('utf8'))/100)
            n['estimateOrigin']='uncalibrated task bytes / 100'
    need(1<=len(nodes)<=24,'node_limit')
    need(type(p.get('limit',4)) is int and 1<=p.get('limit',4)<=4,'slot_limit')
    ids=[n['id'] for n in nodes]
    need(len(set(ids))==len(ids) and all(re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,39}',i) for i in ids),'id')
    done=set()
    for n in nodes:
        need(set(n.get('needs',[]))<=set(ids),'dependency')
        selected=n.get('read',[])
        need(isinstance(selected,list) and all(isinstance(k,str) for k in selected),'scope')
        need(len(selected)==len(set(selected)),'duplicate_reference')
        need(len(selected)<=16,'node_reference_limit')
        need(n.get('kind','implement') in ['implement','verify','integrate','research'],'role')
        need(n.get('who','either') in ('either','manager','worker'),'role')
        if n.get('kind') in ('verify','research'): need(not n.get('files'),'read_only')
        for v in ('seconds','risk','context','retrySeconds','tokens','credits'):
            if v in n: amount(n[v])
        need(n.get('risk',0)<=1,'risk')
    while len(done)<len(ids):
        new={n['id'] for n in nodes if set(n.get('needs',[]))<=done}-done
        need(new,'cycle')
        done.update(new)
    for k in ('startup','alignment','tail','managerFactor','workerFactor','budget'):
        if k in p:amount(p[k])
    return nodes
def lanes(p,mode):
    ns=p['nodes']
    if mode=='direct':return {n['id']:'manager' for n in ns}
    if mode in ('single','multi'):return {n['id']:'worker' for n in ns}
    return {n['id']:('manager' if n['id'] in mode.split(':',1)[1].split(',') else 'worker') for n in ns}
def length(p,n,role):
    base=amount(n['seconds']*p.get(role+'Factor',1))
    return base+n.get('risk',0)*n.get('retrySeconds',base)+(p.get('startup',1)+n.get('context',0) if role=='worker' else 0)
def available(p,c,complete,running,held=(),draining=()):
    ns=p['nodes']; cap=c['capacity'];roles=c['roles']
    def remaining(i):
        if i not in cache:
            cache[i]=length(p,by[i],roles[i])+max((remaining(n['id']) for n in ns if i in n.get('needs',[])),default=0)
        return cache[i]
    cache={};by={n['id']:n for n in ns}
    waiting=[n for n in ns if n['id'] not in held and n['id'] not in complete and n['id'] not in running and set(n.get('needs',[]))<=complete]
    busy=sum(roles[i]=='manager' for i in running)+sum(a['role']=='manager' for a in draining)
    out=[]
    # Stable sort keeps the approved node order for equal critical paths and costs.
    for n in sorted(waiting,key=lambda n:(-remaining(n['id']),-length(p,n,roles[n['id']]))):
        if len(out)+len(running)+len(draining)>=cap:break
        if roles[n['id']]=='manager':
            if busy:continue
            busy=1
        out.append(n)
    return out
def project(p,mode,done=()):
    roles=lanes(p,mode)
    c=dict(mode=mode,roles=roles,capacity=1 if mode in ('single','direct') else p.get('limit',4))
    complete=set(done);running={};times={}
    t=p.get('alignment',0) if 'worker' in roles.values() else 0
    while len(complete)<len(roles):
        for n in available(p,c,complete,running):
            i=n['id'];running[i]=amount(t+length(p,n,roles[i]))
            times[i]=[t,running[i]]
        need(running,'cycle')
        t=min(running.values())
        for i in list(running):
            if running[i]<=t:complete.add(i);del running[i]
    c.update(seconds=amount(t+p.get('tail',0)),timeline=times)
    return c
def user_constraint(p):
    # A manager's declaration of the user's constraint, never proof of identity.
    evidence=p.get('constraint')
    need(isinstance(evidence,dict) and evidence.get('requestedMode')==p['override'],'override_fact')
    text=evidence.get('userText')
    need(isinstance(text,str) and text.strip(),'override_fact')
    text=text.strip()
    # A digest remains circular evidence even if pasted into the quotation.
    need(digest(p['nodes']) not in text.lower(),'override_fact')
    bare=re.sub(r'(?i)^sha[-_ ]?(?:256|384|512)\s*[:=]?\s*','',text)
    need(not re.fullmatch(r'[0-9a-fA-F\s:-]{32,}',bare) and any(c.isalpha() for c in bare),'override_fact')
    # Only an affirmative, whole command can constrain the optimizer. A
    # substring match would accept negated, conditional or quoted fragments.
    mode=p['override']
    need(isinstance(mode,str),'illegal_choice')
    forms={
        'direct':r'(?:请|必须|要求)?(?:只|仅)?(?:由|让)?(?:项目)?经理(?:本人|自己)?(?:独立|直接|单独|亲自)?(?:完成|执行|处理|负责|直做)',
        'single':r'(?:请|必须|要求)?(?:只|仅|限定)(?:开|用|使用|允许)?(?:一|1)个?(?:工位|执行节点)',
        'multi':r'(?:请|必须|要求)(?:使用|采用|开启)?(?:多工位|多节点)(?:并行)?(?:执行|处理|完成)?'}
    command=text.rstrip('。！.!').strip()
    matched=(command=='mode='+mode or (mode in forms and re.fullmatch(forms[mode],command) is not None))
    return dict(source='manager_reported_user_constraint',mode=mode,quotation=text,
                accepted=matched,reason='explicit_mode' if matched else 'unverified_constraint')

def decide(p,done=()):
    nodes=check(p)
    missing=[n['id'] for n in nodes if 'seconds' not in n]
    if missing:return dict(block='missing_estimate',affected=missing,recover='provide seconds and revise')
    fixed={n['id']:n.get('who','either') for n in nodes}
    groups=[[n['id']] for n in nodes]+[[i for i in fixed if fixed[i]=='manager']]
    groups+=p.get('managerGroups',[])
    modes=['direct','single','multi']+['mixed:'+','.join(sorted(g)) for g in groups if g and set(g)<set(fixed)]
    candidates=[]
    try:
        for m in dict.fromkeys(modes):
            roles=lanes(p,m)
            if any(v not in ('either',roles[i]) for i,v in fixed.items()):continue
            if p.get('managerZero') and any(n.get('files') and roles[n['id']]=='manager' for n in nodes):continue
            candidates.append(project(p,m,done))
    except (OverflowError,ArithmeticError,Refusal) as e:
        return dict(block='comparison_error',affected=list(fixed),recover='correct numeric inputs and revise',detail=str(e))
    need(candidates,'infeasible')
    best=min(candidates,key=lambda c:(c['seconds'],list(c['roles'].values()).count('worker'),c['capacity']))
    chosen=best;reason='autonomous';evidence=None
    need(not ('override' in p and 'explicit' in p),'conflicting_modes')
    if 'explicit' in p or 'override' in p:
        key='explicit' if 'explicit' in p else 'override'
        if key=='override':
            evidence=user_constraint(p)
        chosen=next((c for c in candidates if c['mode']==p[key]),None)
        need(chosen,'illegal_choice');reason=key
        if evidence and not evidence['accepted']:
            chosen=best;reason='autonomous'
    return dict(facts=digest(p),overrideEvidence=evidence,candidates=candidates,best=best['mode'],chosen=chosen,reason=reason,uncertainty='uncalibrated',tokenProxy=sum(n['tokens'] for n in nodes) if all('tokens' in n for n in nodes) else None)


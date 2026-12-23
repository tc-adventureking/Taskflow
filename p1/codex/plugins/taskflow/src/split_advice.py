"""Translate beta survey file groups into the production projection rules."""
from planner import check,project,amount,need

def evaluate(choice,facts,coordination,needs_workspace,limit):
    roles=choice['roles']
    need(2<=len(roles)<=24,'roles')
    owners={}
    for i,role in enumerate(roles):
        need(not needs_workspace or role['delivery']=='workspace','workspace')
        for name in role['files']:
            need(name not in owners,'owner')
            owners[name]=i
    nodes=[]
    for i,role in enumerate(roles):
        deps={owners[name] for f in role['files'] for name in facts.get(f,{}).get('uses',[])
              if name in owners and owners[name]!=i}
        nodes.append(dict(id='g'+str(i),seconds=amount(role['seconds']),needs=['g'+str(x) for x in sorted(deps)]))
    p=dict(startup=0,alignment=amount(coordination),nodes=nodes,limit=limit)
    check(p)
    return project(p,'mixed:g0')

def recommend(decision,choices,facts,*,needs_workspace=False,remaining=None,limit=4):
    solo=dict(strategy='solo',workers=0)
    if remaining is not None and amount(remaining)==0:return solo
    best=amount(decision['managerOnly']['seconds'])
    overhead={a['goal']:a.get('coordination',{}).get('seconds',0) for a in decision.get('alternatives',[])}
    result=solo
    for c in choices:
        try:
            goal=c['goal']
            projection=evaluate(c,facts,overhead.get(goal,0),needs_workspace,limit)
        except (ValueError,TypeError,KeyError):continue
        if projection['seconds']<best:
            best=projection['seconds']
            result=dict(strategy=goal,workers=len(c['roles'])-1,criticalSeconds=best,
                        timeline=projection['timeline'])
    return result

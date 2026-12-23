"""Read-only interpretation of archived beta.2 meter partitions.

No estimates are turned into real debits. Live scheduling uses lifecycle.
"""
import math
from cost_profile import usage
def number(x):
    if type(x) in (float,int) and 0<=x<=1e300 and math.isfinite(x):return x

def charge(item):
    if not isinstance(item,dict):return
    m,p=item.get('meter'),item.get('price')
    if usage(m,item.get('tokens')) is None or not isinstance(p,dict):return
    prices=p.get('credits')
    if not isinstance(prices,(list,tuple)) or len(prices)!=3:return
    values=[m.get('input'),m.get('written',0),m.get('cached'),m.get('output'),*prices]
    if any(number(x) is None for x in values):return
    i,w,c,o,a,b,d=values
    return number(round(((i+w)*a+c*b+o*d)/1_000_000,10))

def snapshot(state,manager=None):
    manager=manager or {}
    unknown=bool(state.get('estimate',{}).get('dsh'))
    pm=None if unknown else number(manager.get('credits'))
    prior=number((state.get('budgetLive') or {}).get('manager'))
    incomplete=pm is None or not manager.get('closed')
    if not unknown and prior is not None and (pm is None or prior>pm):
        pm=prior;incomplete=True
    parts=[]
    for current,source in [(False,state.get('previous',{})),(True,state.get('tasks',{}))]:
        for k,group in source.items():
            if state.get('final')==k:continue
            for row in ([group] if current else group):
                if row.get('local') or row.get('reused'):continue
                cost=charge(row)
                if cost is not None:parts.append(cost)
                if cost is None or row.get('status') in ('running','waiting','ready'):incomplete=True
    stage=state.get('stageBudget') or {};extra=number(stage.get('credits'))
    report=state.get('budget') or {}
    nodes=max(math.fsum(parts),number(report.get('credits')) or 0)
    known=round(math.fsum(v for v in (pm,nodes,extra) if v is not None),10)
    data=dict(known=known,manager=pm,nodes=round(nodes,10),stages=extra,
              partial=bool(incomplete or report.get('partial') or stage.get('partial') or (stage and extra is None)),
              scope='codex-only' if unknown else 'turn-plus-run')
    cap=number(state.get('plan',{}).get('targetCredits'))
    if cap is not None:data.update(target=cap,remaining=round(cap-known,10),over=known>cap,exhausted=known>=cap)
    return data


"""Descriptive statistics for archived observations. No budget authority."""
from statistics import median

def count(x,minimum=0):
    return type(x) is int and minimum<=x<2**63

def usage(meter,reported_total=None):
    if not isinstance(meter,dict):return
    vector=[meter.get('input'),meter.get('written',0),meter.get('cached'),meter.get('output')]
    if not all(count(x) for x in vector):return
    expected=sum(vector)
    if expected>=10**14:return
    totals=[meter.get('tokens',expected)]
    if reported_total is not None:totals.append(reported_total)
    if all(type(x) is int and x==expected for x in totals):
        return [vector[0]+vector[1],*vector[2:]]

def observe(meter,requests,context_bytes):
    if usage(meter) is None or not count(requests,1) or not count(context_bytes):return {}
    if max(requests,context_bytes)>=10**12:return {}
    return dict(contextBytes=context_bytes,requestCount=requests)

def bucket(n):
    if not n:return 0
    upper=1
    while upper<n:upper*=4
    return upper

def calibrate(records,kinds,model,effort,mode,context_bytes,requests=None,*,strict=False):
    if not isinstance(records,(list,tuple)) or not count(context_bytes):return
    if not isinstance(kinds,(list,tuple)) or not all(isinstance(x,str) for x in kinds):return
    if mode not in ('workspace','source','pm') or not isinstance(model,str) or not isinstance(effort,str):return
    if requests is not None and not count(requests,1):return
    selected=[]
    for r in records:
        if not isinstance(r,dict) or r.get('ok') is not True:continue
        if (r.get('model'),r.get('effort'),r.get('mode'))!=(model,effort,mode):continue
        labels=r.get('kinds')
        if not isinstance(labels,list) or not all(isinstance(x,str) for x in labels) or sorted(labels)!=sorted(kinds):continue
        legacy=not strict and 'contextBytes' not in r and 'requestCount' not in r
        size,num=(0,1) if legacy else (r.get('contextBytes'),r.get('requestCount'))
        if not count(size) or not count(num,1) or bucket(size)!=bucket(context_bytes):continue
        value,t=r.get('tokens'),r.get('seconds')
        if type(t) not in (float,int) or not 0<t<7200:continue
        if isinstance(value,(tuple,list)) and len(value)==3 and all(count(x) for x in value):
            selected.append((num,t,*value))
    if not selected:return
    n=requests or round(median(x[0] for x in selected))
    sample=[x[1:] for x in selected if bucket(x[0])==bucket(n)]
    if sample:
        duration,*tokens=map(median,zip(*sample))
        return dict(requestCount=n,samples=len(sample),seconds=duration,tokens=tokens)


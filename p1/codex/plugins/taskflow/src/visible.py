"""Embedded panel capability and per-revision proof. The host is trusted."""
import uuid,time
from planner import need,digest
def check(p,outputs):
    v=p.get('visible')
    if v is None:return
    need(isinstance(v,dict) and v.get('file') in outputs and v['file'].lower().endswith(('.html','.htm')),'preview_file')
    for key in ('button','watch','expected'):
        need(isinstance(v.get(key),str) and 0<len(v[key])<=512,'preview_step')
def authorized(s):
    obs=s.get('observation')
    return obs and obs['revision']==s['revision'] and obs['v']==s['v']
def interact(s,op,arg,files):
    need(s['phase']=='preview' and s['revision']==arg.get('revision'),'stale_preview')
    v=s['plan']['visible']
    if op=='prepare_view':
        token=uuid.uuid4().hex
        s['challenge']=dict(token=token,start=time.time(),v=s['v'],revision=s['revision'])
        return dict(token=token,html=files[v['file']],spec=v)
    issued=s.get('challenge')
    need(issued and issued['token']==arg.get('token') and issued['revision']==s['revision'] and time.time()-issued['start']<180,'preview_expired')
    need(arg.get('before')!=v['expected'] and isinstance(arg.get('before'),str) and arg.get('after')==v['expected'] and arg.get('button')==v['button'],'observation')
    s['observation']=dict(v=s['v'],revision=s['revision'],button=v['button'],before=arg['before'][:512],after=arg['after'],source='embedded-panel',artifact=digest(files[v['file']]))
    s.pop('challenge',None);s['phase']='review'
    return s['observation']

def view(db,s,op,arg):
    # Engine already checked the run's owner and current version in this tx.
    import json
    row=db.execute('select sequence,position from panel_positions where run=? and v=?',(s['id'],s['v'])).fetchone()
    seq,previous=(row[0],json.loads(row[1])) if row else (0,None)
    if op=='view_load':return dict(sequence=seq,position=previous)
    need(type(arg.get('sequence')) is int and seq==arg['sequence'],'view_changed')
    pos=arg.get('position')
    def number(v,lower=-1e6,upper=1e6):
        return type(v) in (int,float) and lower<=v<=upper
    invalid='view_invalid'
    need(isinstance(pos,dict) and set(pos)-{'tab','detail','all'}=={'x','y','z','scroll','selected','expanded','xy'},invalid)
    need(number(pos['x']) and number(pos['y']) and number(pos['z'],.1,2) and number(pos['scroll'],0,1e8),invalid)
    need(pos.get('tab','任务') in ('任务','交流','产物','用量','验收','记录','事件'),invalid)
    need(all(type(pos.get(k,False)) is bool for k in ('detail','all')),invalid)
    keys={n['id'] for n in s['plan']['nodes']}
    if s.get('reviewNode'):keys.add(s['reviewNode']['id'])
    need(isinstance(pos['selected'],str) and pos['selected'] in keys,invalid)
    details=pos['expanded']
    need(isinstance(details,list) and len(details)==4 and all(type(x) is bool for x in details),invalid)
    xy=pos['xy']
    need(isinstance(xy,dict) and set(xy)==keys,invalid)
    need(all(isinstance(v,list) and len(v)==2 and all(map(number,v)) for v in xy.values()),invalid)
    db.execute('insert or replace into panel_positions values(?,?,?,?)',(s['id'],s['v'],seq+1,json.dumps(pos)))
    return dict(sequence=seq+1)

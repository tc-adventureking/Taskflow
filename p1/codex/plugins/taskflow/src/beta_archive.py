"""Local-only archival bridge. A snapshot is never a live scheduler entry."""
import os,hashlib,stat,json,re,shutil,tempfile
from pathlib import Path
from economy import ledger,host_cost
from experience import report

def require(cond,why):
    if not cond:raise ValueError(why)
def clean(p):
    p=p.absolute()
    for part in (p,*p.parents):
        require(not part.is_symlink() and not part.is_junction(),'linked archive')
        if part.exists():require(not part.stat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT,'reparse point')
    return p.resolve()
def separate(path,others):
    for reserved in others:
        require(not path.is_relative_to(reserved) and not reserved.is_relative_to(path),'overlap')
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def inventory(path):
    result={}
    require(clean(path).is_dir(),'run directory')
    for p in path.rglob('*'):
        require(clean(p).is_relative_to(path),'outside')
        key=p.relative_to(path).as_posix()
        if p.is_dir():result[key]=None
        else:
            require(p.is_file() and p.stat().st_nlink==1,'linked file')
            result[key]=sha(p)
    return result
def state_info(path):
    f=path/'state.json'
    require(f.is_file(),'missing state')
    state=json.loads(f.read_bytes())
    ident=state.get('id','')
    require(re.fullmatch(r'[0-9]{8}-[0-9]{6}-[0-9a-f]{6}',ident),'beta id')
    tasks=state.get('tasks')
    nodes=state.get('plan',{}).get('nodes',[])
    require(isinstance(tasks,dict) and 0<len(nodes)<=24 and len(nodes)==len(tasks)
        and {n['id'] for n in nodes}==set(tasks) and state.get('final') in tasks,'beta graph')
    require(isinstance(state.get('events'),list),'beta events')
    try:budget=ledger(dict(state),host_cost(state))
    except (TypeError,ValueError,OverflowError,AttributeError):budget={'partial':True,'unsupported':True}
    try:history=report(state)
    except (TypeError,ValueError,KeyError,OverflowError,AttributeError):history={'unsupported':True}
    return dict(history=history,id=ident,status=state.get('status'),nodes=len(tasks),events=len(state['events']),
                inFlight=[k for k,t in tasks.items() if t.get('status')=='running'],
                historicalMeter=budget,authority='archived-only')
def identifier(files):
    return hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def transfer(source,target,expected):
    require(not target.exists(),'output exists')
    require(target.parent.is_dir(),'parent missing')
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.archive-') as tmp:
        stage=Path(tmp)/'snapshot';stage.mkdir()
        for name,digest in sorted(expected.items()):
            p=source/name;out=stage/name
            require(clean(p).is_relative_to(source) and clean(out).is_relative_to(stage),'outside')
            if digest is None:out.mkdir()
            else:shutil.copy2(p,out)
        require(inventory(stage)==expected and inventory(source)==expected,'changed during copy')
        stage.rename(target)
def handle(action,opt,data,workspace,dest):
    require((data/'.taskflow-data').is_file(),'unowned data')
    root=clean(data/'beta-archives')
    if action=='archive-beta':
        require(opt.run and not opt.output and not opt.archive,'provide --run')
        source=clean(opt.run)
        separate(source,[workspace,data,dest])
        files=inventory(source);result=state_info(source);key=identifier(files)
        require(source.name==result['id'],'run folder mismatch')
        root.mkdir(exist_ok=True)
        target=root/key
        if target.exists():require(inventory(target)==files,'archive mismatch')
        else:transfer(source,target,files)
    else:
        key=opt.archive or ''
        require(re.fullmatch('[a-f0-9]{64}',key) and not opt.run,'archive id')
        target=clean(root/key)
        files=inventory(target)
        require(identifier(files)==key,'archive mismatch')
        result=state_info(target)
        if action=='restore-beta':
            require(opt.output,'provide --output')
            out=clean(opt.output)/result['id']
            separate(out,[workspace,data,dest])
            transfer(target,out,files)
            result['restored']=str(out)
    return dict(archive=key,entries=len(files),**result)


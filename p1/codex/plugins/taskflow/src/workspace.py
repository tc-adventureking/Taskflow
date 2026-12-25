"""Deployment grants for trusted file tools. No command line comes from MCP."""
import os,sys,json,hashlib,re
from pathlib import Path
from planner import need,digest,dump

def pathcheck(p):
    for part in (p,*p.parents):
        need(not part.is_symlink() and not part.is_junction(),'tool_link')
    return p
def registry(store,name):
    need(isinstance(name,str) and re.fullmatch('[a-z][a-z0-9_-]{0,43}',name),'tool_name')
    return pathcheck(store/'trusted-tools'/(name+'.json'))
def hashfile(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def install(opt,meta,emit):
    store=Path(meta['data']);dst=registry(store,opt.tool)
    need((store/'.taskflow-data').is_file(),'unowned data')
    if opt.action=='revoke-tool':
        need(dst.is_file(),'tool_unavailable')
        dst.unlink();return {'revoked':opt.tool}
    need(opt.script and opt.access,'tool_spec')
    source=pathcheck(opt.script.absolute()).resolve(strict=True)
    need(source.suffix=='.py' and source.stat().st_size<=512000,'tool_spec')
    for folder in [store,Path(meta['workspace']),opt.target.resolve()]:
        need(not source.is_relative_to(folder),'tool_scope')
    script=source.read_bytes();compile(script,'<registered>','exec')
    sha=hashlib.sha256(script).hexdigest()
    cli=None
    if opt.codex:
        cli=pathcheck(opt.codex.absolute()).resolve(strict=True)
        need(cli.name.lower()=='codex.exe' and cli.is_file(),'tool_host')
        need(not cli.is_relative_to(Path(meta['workspace'])),'tool_scope')
    rec=dict(name=opt.tool,access=opt.access,sha256=sha,host='codex' if cli else 'local',
             binary=hashfile(cli) if cli else None)
    emit(pathcheck(dst.parent/(sha+'.py')),script)
    emit(dst,dict(record=rec,executable=str(cli) if cli else None))
    return dict(**rec,version=digest(rec))
def resolve(store,name):
    f=registry(store,name)
    if not f.is_file():return None
    config=json.loads(f.read_bytes());rec=config['record']
    sha=rec['sha256'];need(re.fullmatch('[0-9a-f]{64}',sha),'tool_manifest')
    code=pathcheck(f.parent/(sha+'.py')).read_bytes()
    need(hashlib.sha256(code).hexdigest()==sha and rec['name']==name,'tool_changed')
    exe=config.get('executable')
    if rec['host']=='codex':
        need(exe and Path(exe).is_file() and hashfile(Path(exe))==rec['binary'],'tool_host')
    else:need(rec['host']=='local' and not exe,'tool_host')
    return dict(**rec,version=digest(rec)),code,exe
def catalog(store):
    folder=pathcheck(store/'trusted-tools')
    result=[]
    for f in sorted(folder.glob('*.json')):
        try:result.append(resolve(store,f.stem)[0])
        except (ValueError,OSError,TypeError,KeyError):result.append(dict(name=f.stem,unavailable=True))
    return result
def validate(p,n):
    w=n.get('workspace')
    need(p.get('authorizeWorkspace') is True,'workspace_authorization')
    need(isinstance(w,dict) and set(w)=={'tool','version'} and isinstance(w['version'],str),'tool_spec')
    need(n.get('who')=='worker' and not n.get('provider') and 'action' not in n and n.get('tools')==['workspace'],'tool_scope')
    if n.get('kind') in ('verify','research'):need(not n.get('files'),'read_only')
def permission(store,n):
    w=n['workspace'];entry=resolve(store,w['tool'])
    if not entry:return None
    rec=entry[0]
    need(rec['version']==w['version'],'tool_version')
    need((rec['access']=='write')==bool(n.get('files')),'tool_access')
    return entry
def check_plan(store,p,decision):
    affected=[]
    for n in p['nodes']:
        if 'workspace' not in n:continue
        try:allowed=permission(store,n)
        except (ValueError,KeyError,OSError):allowed=None
        if allowed is None:affected.append(n['id'])
    if affected:
        decision.update(block='tool_unavailable',affected=affected,recover='restore same grant and resume for fresh approval')
    return decision
def prepare(store,cwd,n,job):
    entry=permission(store,n)
    need(entry,'tool_unavailable')
    rec,script,exe=entry
    (cwd/'tool.py').write_bytes(script)
    return dict(metadata=rec,exe=exe,job=job,files=n.get('files',[]),task=n.get('task',''))


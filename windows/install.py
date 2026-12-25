"""Only operates on dedicated offline installations; does not touch global hosts."""
import argparse,json,os,shutil,hashlib,uuid,subprocess,sys
from pathlib import Path
src=Path(__file__).resolve().parent
def need(ok,x):
    if not ok:raise RuntimeError(x)
def read(f):return json.loads(f.read_bytes())
def emit(f,obj):
    f.parent.mkdir(exist_ok=True,parents=True)
    tmp=f.with_name(uuid.uuid4().hex)
    try:
        tmp.write_bytes(obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False,indent=2).encode())
        os.replace(tmp,f)
    finally:tmp.unlink(missing_ok=True)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def safe(p):
    for f in (p,*p.parents):need(not f.is_symlink() and not f.is_junction(),'linked directory')
    return p.resolve()
def manifest(d):
    return {p.relative_to(d).as_posix():sha(p) for p in d.rglob('*') if safe(p).is_file()}
def verify(d):
    for f,h in read(d/'bundle.json')['sha256'].items():
        target=safe(d/f)
        need(target.is_relative_to(d) and sha(target)==h,'corrupt '+f)
def command(d,m):
    return dict(command=str(d/'python/python.exe'),args=['-I','-B','-X','utf8',str(d/'src/server.py'),'--root',m['workspace'],'--store',m['data']])
def entry(dest,m):
    d=dest/m['active']
    verify(d)
    cfg=read(d/'codex/.mcp.json')
    market=dict(name='taskflow-rewrite-local',plugins=[dict(name='taskflow-rewrite',source=dict(source='local',path='./'+m['active']+'/codex'),policy=dict(installation='AVAILABLE',authentication='ON_INSTALL'),category='Developer Tools')])
    targets=[(dest/'mcp.json',cfg),(dest/'.agents/plugins/marketplace.json',market),(dest/'install.json',m)]
    applied=[]
    try:
        for f,obj in targets:
            safe(f)
            prior=f.read_bytes() if f.exists() else None
            emit(f,obj)
            applied.append((f,prior))
    except BaseException:
        for f,prior in reversed(applied):
            if prior is None:f.unlink()
            else:emit(f,prior)
        raise
    print(json.dumps(dict(version=m['version'],path=str(d),store=m['data'],codex=str(dest/'mcp.json'),dsh=str(d/'dsh'))))
def main():
    a=argparse.ArgumentParser()
    a.add_argument('action',choices=['install','repair','upgrade','rollback','verify','uninstall','archive-beta','inspect-beta','restore-beta','grant-tool','revoke-tool'])
    a.add_argument('target',type=Path)
    a.add_argument('--workspace',type=Path);a.add_argument('--data',type=Path)
    a.add_argument('--run',type=Path)
    a.add_argument('--archive')
    a.add_argument('--output',type=Path)
    a.add_argument('--tool')
    a.add_argument('--script',type=Path)
    a.add_argument('--access',choices=['read','write'])
    a.add_argument('--codex',type=Path)
    opt=a.parse_args();action=opt.action;dest=safe(opt.target.absolute())
    need(dest!=dest.parent and not src.is_relative_to(dest) and not dest.is_relative_to(src),'dedicated destination')
    if action=='install':
        need(not dest.exists() or not any(dest.iterdir()),'nonempty')
        root=safe(opt.workspace.absolute());data=safe(opt.data.absolute())
        need(root.is_dir() and (not data.exists() or not any(data.iterdir()) or (data/'.taskflow-data').is_file()),'data')
        paths=[root,data,dest]
        need(not any(x.is_relative_to(y) for i,x in enumerate(paths) for j,y in enumerate(paths) if i!=j),'overlap')
        m=dict(product='taskflow-rewrite',workspace=str(root),data=str(data),releases=[],history=[])
    else:
        m=read(dest/'install.json')
        need(m['product']=='taskflow-rewrite','wrong product')
        for r in m['releases']:
            need(Path(r['dir']).name==r['dir'] and r['dir'].startswith('bundle-') and safe(dest/r['dir']).parent==dest,'invalid path')
        need(m['active'] in [r['dir'] for r in m['releases']],'active')
        need(not Path(m['data']).resolve().is_relative_to(dest),'data overlap')
        for x in dest.rglob('*'):safe(x)
    if action.endswith(('-beta','-tool')):
        d=dest/m['active']
        verify(d)
        need(manifest(d)==next(r['files'] for r in m['releases'] if r['dir']==m['active']),'release differs')
        sys.path.insert(0,str(src/'src'))
        if action.endswith('-tool'):
            import workspace
            print(json.dumps(workspace.install(opt,m,emit)))
            return
        from beta_archive import handle
        print(json.dumps(handle(action,opt,safe(Path(m['data'])),safe(Path(m['workspace'])),dest),ensure_ascii=True))
        return
    if action=='uninstall':
        allowed={'install.json','mcp.json','.agents/plugins/marketplace.json'}
        for r in m['releases']:
            allowed.update(r['dir']+'/'+k for k in r['files'])
        dirs={p.as_posix() for k in allowed for p in Path(k).parents}
        for x in dest.rglob('*'):
            rel=x.relative_to(dest).as_posix()
            need(rel in (dirs if x.is_dir() else allowed),'unowned '+rel)
        shutil.rmtree(dest);print('Removed only managed installation. Retained',m['data']);return
    if action=='rollback':
        need(m['history'],'no previous version')
        m['active']=m['history'].pop()
        m['version']=read(dest/m['active']/'bundle.json')['version']
    elif action=='verify':
        d=dest/m['active'];verify(d)
        need(manifest(d)==next(r['files'] for r in m['releases'] if r['dir']==m['active']),'release differs')
        need(read(dest/'mcp.json')==read(d/'codex/.mcp.json'),'config')
        need(read(dest/'.agents/plugins/marketplace.json')['plugins'][0]['source']['path']=='./'+m['active']+'/codex','registration')
        print('verified',d,m['version']);return
    else:
        verify(src);b=read(src/'bundle.json')
        if action=='repair':need(m['version']==b['version'],'use matching bundle')
        if action=='upgrade':m['history'].append(m['active'])
        new='bundle-'+uuid.uuid4().hex[:12];d=dest/new
        d.mkdir(parents=True)
        try:
            for k in [*b['sha256'],'bundle.json']:
                (d/k).parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(src/k,d/k)
            verify(d)
            data=Path(m['data']);data.mkdir(parents=True,exist_ok=True);(data/'.taskflow-data').touch()
            cmd=command(d,m)
            emit(d/'dsh/runtime.json',cmd)
            emit(d/'codex/.mcp.json',{'mcpServers':{'taskflow-rewrite':dict(command=cmd['command'],args=cmd['args']+['--codex'],
                tool_timeout_sec=510,env_vars=['TF_ENABLE_MODEL','TF_CHAT_PORT','TF_CHAT_MODEL','TF_CHAT_MODELS','TF_CHAT_CATALOG','TF_ENABLE_CODEX_WORKER','TF_CODEX_BIN','CODEX_HOME','TF_ENABLE_AGENT_WORKER','TF_AGENT_ENDPOINT','TF_AGENT_MODEL','TF_AGENT_MODELS','TF_AGENT_API_KEY','HTTP_PROXY','HTTPS_PROXY','NO_PROXY','ALL_PROXY','SSL_CERT_FILE','TF_TEST_ROOT'])}})
            m['releases'].append(dict(dir=new,files=manifest(d)))
            m.update(active=new,version=b['version'])
            entry(dest,m)
        except BaseException:
            # Remove only this invocation's randomly named release. Keep any
            # unrecognized additions for recovery rather than deleting them.
            if safe(d).parent==dest and d.name==new and new.startswith('bundle-'):
                owned=set(b['sha256'])|{'bundle.json','dsh/runtime.json','codex/.mcp.json'}
                if set(manifest(d))<=owned:
                    for item in sorted(d.rglob('*'),key=lambda p:len(p.parts),reverse=True):
                        if item.is_dir():item.rmdir()
                        else:item.unlink()
                    d.rmdir()
            raise
        return
    entry(dest,m)
if __name__=='__main__':main()

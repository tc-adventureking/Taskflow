"""One trusted command in a new attempt directory. No shell or model turns."""
from pathlib import Path
import ctypes,ctypes.wintypes as w,hashlib,json,os,sys,subprocess,threading,queue,uuid,time
root=Path.cwd()
jobdir=root/'workspace'
def need(value,reason):
    if not value:raise ValueError(reason)
def contain():
    # Close all descendants with the runner, including timeout or process loss.
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateJobObjectW.restype=w.HANDLE
    h=w.HANDLE(kernel.CreateJobObjectW(None,None))
    class Limits(ctypes.Structure):
        _fields_=[('flags',ctypes.c_longlong*2),('limitFlags',w.DWORD),('reserved',ctypes.c_byte*124)]
    limits=Limits();limits.limitFlags=0x2000
    need(h.value and kernel.SetInformationJobObject(h,9,ctypes.byref(limits),ctypes.sizeof(limits)),'job_limits')
    need(kernel.AssignProcessToJobObject(h,w.HANDLE(-1)),'job_containment')
    # Process owns the handle until termination.
def scan():
    files={}
    for f in jobdir.rglob('*'):
        need(not f.is_symlink() and not f.is_junction(),'tool_link')
        if f.is_dir():continue
        need(f.is_file() and f.stat().st_nlink==1 and f.stat().st_size<=4000000,'tool_output')
        files[f.relative_to(jobdir).as_posix()]=hashlib.sha256(f.read_bytes()).hexdigest()
    return files
def run_codex(exe,cmd,write,meta,brief):
    home=root/'codex-home';home.mkdir()
    env=dict(os.environ,CODEX_HOME=str(home))
    proc=subprocess.Popen([exe,'app-server','-c','windows.sandbox="unelevated"'],stdin=-1,stdout=-1,stderr=subprocess.DEVNULL,env=env,cwd=jobdir,creationflags=subprocess.CREATE_NO_WINDOW)
    q=queue.Queue()
    def listen():
        try:
            for line in proc.stdout:
                row=json.loads(line)
                if 'id' in row:q.put(row)
        finally:q.put(None)
    threading.Thread(target=listen,daemon=True).start()
    def call(method,params,notify=False,probe=False):
        key=uuid.uuid4().hex;payload=dict(jsonrpc='2.0',method=method,params=params)
        if not notify:payload.update(id=key)
        proc.stdin.write(json.dumps(payload).encode()+b'\n');proc.stdin.flush()
        if notify:return
        reply=q.get(timeout=18)
        need(reply and reply.get('id')==key,'host_protocol')
        if probe:
            text=reply.get('error',{}).get('message','')
            need('PermissionError' in text and 'tf-write-probe' in text and not (jobdir/'tf-write-probe').exists(),'read_only_inactive')
            return
        need('result' in reply,'host_'+method.replace('/','_'))
        return reply['result']
    try:
        info=call('initialize',dict(clientInfo=dict(name='taskflow-workspace',version='1'),capabilities=dict(experimentalApi=True)))
        call('initialized',{},True)
        meta['client']=info.get('userAgent','')[:120]
        need(call('windowsSandbox/readiness',{}).get('status')=='ready','sandbox_unavailable')
        meta['serverPid']=proc.pid
        rootarg=dict(cwd=str(jobdir),sandbox='read-only',approvalPolicy='never',ephemeral=False)
        parent=call('thread/start',rootarg)['thread']['id']
        # The parent is freshly created for this grant. It has no personal history.
        call('thread/inject_items',dict(threadId=parent,items=[dict(type='message',role='user',content=[dict(type='input_text',text=brief)])]))
        child=call('thread/fork',dict(**rootarg,threadId=parent,excludeTurns=False))['thread']
        need(child['id']!=parent and child.get('forkedFromId')==parent,'fork_lineage')
        need(brief.split(' ',1)[0] in child.get('preview',''),'fork_preview')
        meta.update(parent=parent,child=child['id'],inherited=True)
        ro=dict(type='readOnly',networkAccess=False)
        rw=dict(type='workspaceWrite',writableRoots=[str(jobdir)],excludeTmpdirEnvVar=True,excludeSlashTmp=True,networkAccess=False)
        probe=[sys.executable,'-I','-B','-c',"from pathlib import Path; Path('tf-write-probe').write_text('blocked')"]
        call('command/exec',dict(command=probe,cwd=str(jobdir),timeoutMs=5000,sandboxPolicy=ro),probe=True)
        meta['deniedWrite']=True
        result=call('command/exec',dict(command=cmd,cwd=str(jobdir),timeoutMs=12000,sandboxPolicy=rw if write else ro))
        need(result['exitCode']==0,'tool_exit')
        need(len(result['stdout'].encode())<=128000,'tool_output')
        return result['stdout']
    finally:
        proc.stdin.close()
        try:proc.wait(4)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
def execute(payload,meta):
    contain()
    jobdir.mkdir()
    output=jobdir/'out';output.mkdir()
    data=payload['job']
    body=json.dumps(dict(data=data['data'],contract=data['contract'],mail=data['mail'],task=payload['task'],outputs=payload['files']),ensure_ascii=False,sort_keys=True).encode()
    (jobdir/'inputs.json').write_bytes(body)
    for key,files in data.get('artifacts',{}).items():
        for rel,text in files.items():
            dst=jobdir/'upstream'/key/rel
            need(dst.resolve().is_relative_to(jobdir/'upstream'/key),'tool_scope')
            dst.parent.mkdir(parents=True,exist_ok=True);dst.write_bytes(text.encode())
    for k,path in data.get('mounts',{}).items():
        import base64
        dst=jobdir/'project'/path
        need(dst.resolve().is_relative_to(jobdir/'project'),'tool_scope')
        dst.parent.mkdir(parents=True,exist_ok=True)
        val=data['data']['ref:'+k]
        payload_bytes=val.encode() if isinstance(val,str) else base64.b64decode(val['base64'],validate=True)
        with dst.open('xb') as f:f.write(payload_bytes)
    initial=scan()
    tool=root/'tool.py'
    need(hashlib.sha256(tool.read_bytes()).hexdigest()==payload['metadata']['sha256'],'tool_changed')
    meta.update(tool=payload['metadata']['name'],version=payload['metadata']['version'],host=payload['metadata']['host'])
    meta.update(available=initial,reads=None,consumed=None,observation='pathlib.Path.read_bytes only')
    marker='TF_READS_'+uuid.uuid4().hex
    cmd=[sys.executable,'-I','-B','-S','-X','utf8',str(Path(__file__).with_name('tool_entry.py')),str(tool),marker]
    if payload['exe']:
        brief='taskflow-'+hashlib.sha256(body).hexdigest()[:20]+' '+payload['task'][:300]
        raw=run_codex(payload['exe'],cmd,bool(payload['files']),meta,brief)
    else:
        proc=subprocess.Popen(cmd,cwd=jobdir,stdin=subprocess.DEVNULL,stdout=-1,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        meta['toolPid']=proc.pid
        raw=proc.communicate(timeout=12)[0]
        need(not proc.returncode,'tool_exit')
    after=scan()
    need(all(after.get(k)==v for k,v in initial.items()),'tool_modified_inputs')
    need(set(after)-set(initial)=={'out/'+k for k in payload['files']},'tool_outputs')
    if isinstance(raw,str):raw=raw.encode()
    raw,sep,trailer=raw.rpartition(marker.encode())
    need(sep,'tool_trace')
    observed=json.loads(trailer)
    meta['reads']={k:v for k,v in observed.items() if initial.get(k)==v}
    if payload['files']:return {k:(output/k).read_bytes().decode('utf8') for k in payload['files']}
    need(len(raw)<=128000,'tool_output')
    return json.loads(raw)['value']
if __name__=='__main__':
    meta={}
    try:reply=dict(value=execute(json.load(sys.stdin.buffer),meta))
    except ValueError as exc:reply=dict(error=str(exc)[:90])
    except Exception as exc:reply=dict(error='tool_'+type(exc).__name__)
    print(json.dumps(dict(**reply,pid=os.getpid(),workspace=meta),allow_nan=False))


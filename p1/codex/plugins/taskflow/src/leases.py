"""An invalid result token does not terminate its underlying work."""
import ctypes,os,time
from ctypes import wintypes as w

def birth(pid):
    # Process identity across MCP restarts. Unknown access fails closed.
    dll=ctypes.WinDLL('kernel32',use_last_error=True)
    dll.OpenProcess.restype=w.HANDLE
    h=dll.OpenProcess(0x101000,False,pid)
    if not h:
        error=ctypes.get_last_error()
        # A recycled PID may now belong to a privileged process.
        if pid!=os.getpid() and error in (5,87):return None
        raise ctypes.WinError(error)
    handle=w.HANDLE(h)
    try:
        if dll.WaitForSingleObject(handle,0)==0:return None
        stamps=[ctypes.c_ulonglong() for _ in range(4)]
        if not dll.GetProcessTimes(handle,*map(ctypes.byref,stamps)):raise ctypes.WinError(ctypes.get_last_error())
        return stamps[0].value
    finally:dll.CloseHandle(handle)

def revoke(s,nodes,reason):
    for i in nodes:
        a=s['active'].pop(i,None)
        if not a:continue
        row=next(x for x in s['attempts'] if x['id']==a['id'])
        row.update(revoked=time.time(),error=reason)
        if not a.get('manual') and a.get('hostPid'):
            s.setdefault('draining',{})[a['id']]=a
        else:row.update(end=time.time())

def cleanup_attempt_dirs(store,run_id,ticket):
    from pathlib import Path
    import attempt_sandbox as sandbox
    base=Path(store)/run_id/ticket
    for name in ('codex-home','sandbox','tmp'):
        target=base/name
        if target.exists():sandbox.cleanup_sandbox(target)

def sweep_orphans(store,db):
    # Remove leftover attempt credential/sandbox dirs from hard-crashed runs.
    from pathlib import Path
    root=Path(store)
    live=set()
    for run_id,body in db.execute('select id,body from runs'):
        try:
            import json
            s=json.loads(body)
        except Exception:continue
        for a in [*s.get('active',{}).values(),*s.get('draining',{}).values()]:
            host_alive=a.get('hostPid') and birth(a['hostPid'])==a.get('hostBirth')
            worker_alive=a.get('workerPid') and a.get('workerBirth') and birth(a['workerPid'])==a.get('workerBirth')
            if host_alive or worker_alive:live.add((run_id,a['id']))
    for item in root.glob('*/*/codex-home'):
        attempt_dir=item.parent
        key=(attempt_dir.parent.name,attempt_dir.name)
        if key not in live:
            cleanup_attempt_dirs(root,key[0],key[1])

def reap(s,store=None):
    # A live host owns the final usage and late callback. If the host died,
    # a child may survive it and must exit before its slot can be reused.
    retired=s.get('draining',{})
    for ticket,a in list(retired.items()):
        if birth(a['hostPid'])==a['hostBirth']:continue
        if a.get('workerBirth') and birth(a['workerPid'])==a['workerBirth']:continue
        del retired[ticket]
        if store is not None:cleanup_attempt_dirs(store,s['id'],ticket)
        row=next(x for x in s['attempts'] if x['id']==ticket)
        row.update(end=time.time(),exitObservedAfterRestart=True)
        s['events'].append(dict(event='orphan_exited',at=time.time(),v=s['v'],attempt=ticket))


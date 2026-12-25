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

def reap(s):
    # A live host owns the final usage and late callback. If the host died,
    # a child may survive it and must exit before its slot can be reused.
    retired=s.get('draining',{})
    for ticket,a in list(retired.items()):
        if birth(a['hostPid'])==a['hostBirth']:continue
        if a.get('workerBirth') and birth(a['workerPid'])==a['workerBirth']:continue
        del retired[ticket]
        row=next(x for x in s['attempts'] if x['id']==ticket)
        row.update(end=time.time(),exitObservedAfterRestart=True)
        s['events'].append(dict(event='orphan_exited',at=time.time(),v=s['v'],attempt=ticket))


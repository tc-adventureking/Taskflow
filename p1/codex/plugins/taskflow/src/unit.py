"""Data transformation worker. No shell, eval or dynamic file paths."""
import sys,json,os,time,operator
def run(x,data,depth=0):
    if depth>40:raise ValueError('depth')
    if not isinstance(x,dict) or 'op' not in x:return x
    op=x['op']
    if op=='literal':return x['value']
    if op=='read':return data[x['key']]
    a=[run(v,data,depth+1) for v in x.get('args',[])]
    if op=='wait':
        if not 0<=a[0]<=10:raise ValueError('wait')
        time.sleep(a[0]);return a[1]
    if op=='concat':
        if sum(len(str(v)) for v in a)>1000000:raise ValueError('size')
        return ''.join(map(str,a))
    if op=='json':return json.loads(a[0])
    if op=='encode':return json.dumps(a[0],ensure_ascii=False)
    if op=='upper':return a[0].upper()
    if op=='get':return a[0][a[1]]
    if op=='contains':return a[1] in a[0]
    if op=='equal':return json.dumps(a[0],sort_keys=True)==json.dumps(a[1],sort_keys=True)
    if op=='int':return int(a[0])
    if op in ('add','mul','sub','div') and all(type(v) in (int,float) and abs(v)<=1e100 for v in a):
        return {'add':operator.add,'mul':operator.mul,'sub':operator.sub,'div':operator.truediv}[op](*a)
    raise ValueError('unsupported_operation')
def execute(job):
    result=run(job['action'],job['data'])
    return dict(value=result,pid=os.getpid())
if __name__=='__main__':
    try:r=execute(json.loads(sys.stdin.buffer.read()))
    except Exception as e:r={'error':str(e)[:200]}
    sys.stdout.buffer.write(json.dumps(r,allow_nan=False).encode())

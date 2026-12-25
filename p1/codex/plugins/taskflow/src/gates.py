import os,re,sys,json,tempfile,subprocess,hashlib
from pathlib import Path
from planner import dump,digest,need
def trusted_test(t,data):
    if not os.getenv('TF_TEST_ROOT'):return 'test_capability',{}
    root=Path(os.environ['TF_TEST_ROOT']).resolve()
    key=t['suite'];case=t['case']
    need(re.fullmatch(r'[a-zA-Z0-9_]+',key) and re.fullmatch(r'\w+\.\w+',case),'test_identity')
    f=root/(key+'.py')
    if not f.is_file() or f.is_symlink() or f.resolve().parent!=root:return 'missing_test',{}
    sha=hashlib.sha256(f.read_bytes()).hexdigest()
    if sha!=t.get('sha256'):return 'test_version',{}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc=subprocess.run([sys.executable,'-I','-S','-B',str(Path(__file__).with_name('checker.py')),str(f),case],cwd=tmp,
               input=dump(data).encode(),capture_output=True,timeout=12,
               env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP')},
               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            status=json.loads(proc.stdout)
            if proc.returncode or hashlib.sha256(f.read_bytes()).hexdigest()!=sha:return 'test_version',{}
        except Exception:return 'unexecutable',{}
    evidence=dict(test=t['id'],suite=key,case=case,sha=sha,supplied=digest(data),pid=status['pid'],status=status['status'])
    return (None if status['status']=='passed' else status['status']),evidence
def validate_expr(expr,keys,depth=0):
    need(depth<=40,'depth')
    if isinstance(expr,dict):
        if expr.get('op')=='read':need(expr['key'] in keys,'scope')
        for v in expr.get('args',[]):validate_expr(v,keys,depth+1)
def validate_node(n):
    keys=set(n.get('needs',[]))|{'ref:'+k for k in n.get('read',[])}
    validate_expr(n.get('action'),keys)
    for t in n.get('tests',[]):
        if t.get('suite'):need('unittest' in n.get('tools',[]),'test_capability')
        for c in t.get('checks',[]):validate_expr(c.get('expr'),keys|{'self'})
    need(set(n.get('tools',[]))<=detected()|({'workspace'} if 'workspace' in n else set()),'tool_scope')
def validate_plan(p):
    keys={n['id'] for n in p['nodes']}|{'file:'+k for n in p['nodes'] for k in n.get('files',[])}
    required=p.get('required',[])
    tests=p.get('tests',[])
    need(isinstance(required,list) and all(isinstance(k,str) for k in required),'required')
    need(len(set(required))==len(required),'duplicate')
    need(isinstance(tests,list) and all(isinstance(t,dict) for t in tests),'tests')
    for name in required:
        need(sum(t.get('id')==name for t in tests)==1,'missing_test')
    for t in tests:
        need(isinstance(t.get('id'),str) and t['id'],'missing_test')
        if 'suite' in t:
            need('unittest' in detected(),'test_capability')
            need(isinstance(t['suite'],str) and re.fullmatch(r'[a-zA-Z0-9_]+',t['suite'])
                 and isinstance(t.get('case'),str) and re.fullmatch(r'\w+\.\w+',t['case']),'test_identity')
        checks=t.get('checks',[])
        need(isinstance(checks,list) and all(isinstance(c,dict) for c in checks),'checks')
        for c in checks:validate_expr(c.get('expr'),keys)
def detected():
    return {'unittest'} if os.getenv('TF_TEST_ROOT') else set()

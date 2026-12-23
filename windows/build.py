"""Deterministic, offline Windows package. Run from repository root."""
import sys,zipfile,hashlib,json
from pathlib import Path as P
plugin=P('p1/codex/plugins/taskflow')
sys.path.insert(0,str((plugin/'src').resolve()))
from server import VERSION,tool,ops
def sha(b):return hashlib.sha256(b).hexdigest()
py=P(sys.argv[1])
if sha(py.read_bytes())!='1e803610b140cbf69dfa2ceaaeb39651bef75a239c381289e827c30862a27b93':raise RuntimeError('Python distribution mismatch')
inputs={}
for folder in [plugin/'src',P('windows/pack')]:
    for f in P(folder).rglob('*'):
        if f.is_file() and '__pycache__' not in f.parts:
            k=f.relative_to(plugin if folder.name=='src' else folder).as_posix()
            inputs[k]=f.read_bytes().replace(b'\r\n',b'\n')
for k in ['dsh/package.json','codex/.codex-plugin/plugin.json']:
    data=json.loads(inputs[k]);data['version']=VERSION;inputs[k]=json.dumps(data,ensure_ascii=False).encode()
inputs['dsh/tools.json']=json.dumps(list(map(tool,ops)),ensure_ascii=False).encode()
inputs['dsh/board.html']=inputs['src/board.html']
inputs['install.py']=P('windows/install.py').read_bytes().replace(b'\r\n',b'\n')
inputs['README.md']=P('README.md').read_bytes().replace(b'\r\n',b'\n')
with zipfile.ZipFile(py) as runtime:
    for f in runtime.namelist():
        if not f.endswith('/'):inputs['python/'+f]=runtime.read(f)
inputs['bundle.json']=json.dumps({'version':VERSION,'sha256':{k:sha(v) for k,v in sorted(inputs.items())}},indent=1).encode()
out=P(sys.argv[2]);out.parent.mkdir(exist_ok=True,parents=True)
with zipfile.ZipFile(out,'x') as z:
    for k,b in sorted(inputs.items()):
        z.writestr(zipfile.ZipInfo(k),b,compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
print(VERSION,len(inputs),out,sha(out.read_bytes()))

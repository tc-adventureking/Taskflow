"""Build the isolated web panel, using locked dependencies staged under work/ui22."""
from pathlib import Path as P
import shutil,subprocess
p=P('work/ui22')
p.mkdir(exist_ok=True,parents=True)
for f in P('frontend').rglob('*'):
    if f.is_file() and not {'node_modules','dist','__pycache__'}.intersection(f.parts):
        target=p/f.relative_to('frontend')
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(f,target)
if not (p/'node_modules/elkjs/package.json').is_file():
    subprocess.run(['npm.cmd','ci','--no-audit','--no-fund'],cwd=p,check=True)
for args in [['node_modules/typescript/bin/tsc','--noEmit'],['node_modules/vite/bin/vite.js','build'],['inline.mjs','panel.html']]:
    print('node',*args,flush=True)
    subprocess.run(['node',*args],cwd=p,check=True)
html=(p/'panel.html').read_text('utf8')
assert 'taskflow_panel' in html and 'ui/initialize' in html and '1.1.5' in html and 'elk-layered' in html
P('p1/codex/plugins/taskflow/src/board.html').write_bytes(html.encode())

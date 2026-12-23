"""Read a predecessor's staged file. No changes to the workspace."""
import json
from pathlib import Path
files=list(Path('upstream').glob('*/**/*.json'))
if len(files)!=1:raise ValueError('expected one JSON report')
print(json.dumps({'value':json.loads(files[0].read_bytes())['total']}))


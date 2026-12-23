"""Compute an integer quantity report from an authorized CSV reference."""
import csv,io,json
from pathlib import Path
data=json.loads(Path('inputs.json').read_bytes())
rows=list(csv.DictReader(io.StringIO(data['data']['ref:orders'])))
report={'lines':len(rows),'total':sum(int(r['quantity'])*int(r['price']) for r in rows)}
(Path('out')/data['outputs'][0]).write_text(json.dumps(report),encoding='utf8')


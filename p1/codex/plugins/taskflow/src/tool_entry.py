"""Observe successful full Path.read_bytes results inside trusted deployments.

No inference about other APIs, subprocesses, tests or business use.
"""
import hashlib,json,runpy,sys
from pathlib import Path
def main():
    name,marker=sys.argv[1:]
    root=Path.cwd()
    original=Path.read_bytes
    seen={}
    def observed(path):
        p=path.resolve()
        data=original(path)
        if p.is_relative_to(root):
            seen[p.relative_to(root).as_posix()]=hashlib.sha256(data).hexdigest()
        return data
    sys.argv=[name]
    Path.read_bytes=observed
    try:
        try:runpy.run_path(name,run_name='__main__')
        except SystemExit as e:
            if e.code not in (None,0):raise
    finally:
        Path.read_bytes=original
    sys.stdout.flush()
    sys.stdout.buffer.write(marker.encode()+json.dumps(seen).encode())
if __name__=='__main__':main()

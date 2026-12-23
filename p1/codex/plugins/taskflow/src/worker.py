"""Parse a manager patch and materialize only the assigned paths in private staging."""
import json
from pathlib import Path
from planner import need
from lifecycle import amend

def unique(fields):
    record={}
    for key,value in fields:
        need(key not in record,'duplicate_field')
        record[key]=value
    return record

def source_result(files,raw,source):
    need(isinstance(raw,str),'edit_json')
    updates=json.loads(raw,object_pairs_hook=unique)
    need(isinstance(updates,dict) and set(updates)==set(files),'scope')
    return {key:amend(source.get(key),updates[key]) for key in files}

def materialize(root,files,raw,source):
    from core import clean
    folder=Path(root).resolve(strict=True)
    values=source_result(files,raw,source)
    for key,text in values.items():
        target=clean(folder,key)
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as f:f.write(text.encode())
    actual={key:clean(folder,key).read_bytes().decode() for key in files}
    need(actual==values,'staging')
    return actual

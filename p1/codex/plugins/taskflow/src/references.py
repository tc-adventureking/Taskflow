"""Validate and bind one graph's UTF-8 sources before dispatch."""
import base64,json,re
from planner import need

def coordinates(item):
    need(isinstance(item,dict) and isinstance(item.get('path'),str),'range')
    if set(item)=={'path'}:return None
    if set(item)=={'path','asset'} and item['asset'] is True:return None
    if set(item)=={'path','lines'}:
        pair=item['lines']
        need(isinstance(pair,list) and len(pair)==2 and all(type(v) is int for v in pair),'range')
        a,b=pair
    else:
        need(set(item)=={'path','start','count'} and all(type(item[k]) is int for k in ('start','count')),'range')
        a=item['start'];b=a+item['count']-1
    need(1<=a<=b,'range')
    return a,b

def decode(path,limit,reason,asset=False):
    need(path.is_file(),'missing_input')
    with path.open('rb') as f:raw=f.read(limit+1)
    need(len(raw)<=limit,reason)
    need(not re.search(rb'(?i)\bbearer\s+[a-z0-9._~+/-]{12,}|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:ghp_|sk-)[\w-]{20,}',raw),'sensitive')
    if asset:
        need(path.suffix.lower() in {'.png','.jpeg','.jpg','.gif','.webp','.ico'},'asset_type')
        need(not re.search(rb'''(?i)(?:password|access.token|api.key|secret)["']?\s*[:=]''',raw),'sensitive')
        return {'base64':base64.b64encode(raw).decode()},len(raw)
    need(b'\0' not in raw,'binary')
    try:text=raw.decode('utf-8-sig')
    except UnicodeDecodeError:raise ValueError('encoding') from None
    # Detect obvious local credentials even beyond the selected excerpt.
    literal=r"""(?i)\b(?:password|passwd|api[_-]?key|access[_-]?token|secret|client[_-]?secret)\b["']?\s*[:=]\s*"""
    need(not re.search(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:ghp_|sk-)[\w-]{20,}',text),'sensitive')
    need(not re.search(literal+r"""["'][^"'\r\n]+["']""",text),'sensitive')
    if path.suffix.lower() in {'.txt','.json','.ini','.toml','.yaml','.yml','.conf','.cfg','.properties'}:
        need(not re.search(literal+r'\S+',text),'sensitive')
    return text,len(raw)

def source_path(root,spec,clean):
    path=clean(root,spec['path'])
    need(not any(re.fullmatch(r'(?i)(?:secrets?|credentials?|id_rsa|id_ed25519|private[_-]?key)(?:\..*)?',p) for p in path.relative_to(root).parts),'sensitive')
    need(not re.fullmatch(r'(?i)(auth\.json|.*\.env(?:\..+)?|\.npmrc|\.netrc|\.pypirc)',path.name),'sensitive')
    return path

def excerpts(root,requests,clean):
    # Exploratory reads may be shorter at EOF. Never persist these as task inputs.
    need(isinstance(requests,list) and 1<=len(requests)<=48,'range')
    batch=[];cache={};remaining=2000000
    for spec in requests:
        need(isinstance(spec,dict) and set(spec)=={'path','start','count'},'range')
        a,b=coordinates(spec)
        path=source_path(root,spec,clean)
        if path not in cache:
            text,size=decode(path,remaining,'scan_limit 2MB')
            remaining-=size;cache[path]=text.splitlines(keepends=True)
        lines=cache[path][a-1:b]
        batch.append(dict(path=spec['path'],start=a,count=len(lines),source=''.join(lines)))
        need(len(json.dumps(batch))<=48000,'excerpt_limit 48KB')
    return batch

def capture(root,refs,clean):
    need(isinstance(refs,dict),'ref')
    seen=set();full={};parts={}
    for name,spec in refs.items():
        need(re.fullmatch(r'[\w-]+',name),'ref')
        pos=coordinates(spec)
        path=source_path(root,spec,clean)
        need((path,pos) not in seen,'duplicate_reference')
        seen.add((path,pos))
        if pos:parts[name]=(path,pos)
        else:full[name]=path
    need(len(full)<=16 and len(parts)<=48,'reference_limit')
    bound={};cache={};remain=192000
    for key,path in full.items():
        text,size=cache[path]=decode(path,remain,'byte_limit',refs[key].get('asset',False))
        bound[key]=text;remain-=size
    lines={};scan=2000000;batch=[]
    for key,(path,(a,b)) in parts.items():
        if path not in lines:
            text,size=cache[path] if path in cache else decode(path,scan,'scan_limit')
            scan-=size;need(scan>=0,'scan_limit')
            need(isinstance(text,str),'asset_type')
            lines[path]=text.splitlines(keepends=True)
        need(b<=len(lines[path]),'range')
        excerpt=''.join(lines[path][a-1:b])
        need(excerpt.strip(),'range')
        remain-=len(excerpt.encode())
        batch.append(dict(path=refs[key]['path'],start=a,count=b-a+1,source=excerpt))
        need(len(json.dumps(batch))<=48000,'excerpt_limit')
        bound[key]=excerpt
    need(remain>=0,'byte_limit')
    return bound

def inspect(root,arg,clean):
    files=arg.get('inspect')
    read=arg.get('read',[])
    need(isinstance(files,list) and files and isinstance(read,list) and all(isinstance(k,str) for k in files+read),'scope')
    need(set(read)<=set(files) and len(read)==len(set(read)),'scope')
    refs={str(i):dict(path=name) for i,name in enumerate(files)}
    selected=capture(root,refs,clean)
    texts={files[int(i)]:v for i,v in selected.items()}
    source={k:texts[k] for k in read}
    need(sum(len(s.encode()) for s in source.values())<=48000,'excerpt_limit')
    from survey import scan
    return dict(project=dict(source=source,facts=scan(texts)))

def mounts(plan,n):
    # Original relative names only for explicitly selected complete copies.
    # Never reconstruct a full source from its allowed line segments.
    from pathlib import PureWindowsPath
    need(n.get('checkout') is True and 'workspace' in n,'tool_scope')
    result={};seen=set()
    for k in n.get('read',[]):
        spec=plan['refs'][k]
        need(coordinates(spec) is None,'checkout_range')
        name=spec['path'];path=PureWindowsPath(name)
        need(path not in seen,'duplicate_reference')
        seen.add(path);result[k]=name
    need(result,'scope')
    return result

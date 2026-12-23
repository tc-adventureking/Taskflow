"""Local dependency hints. Resolve only names already authorized by the caller."""
import ast,posixpath as path,re
from html.parser import HTMLParser

def python(name,text,files,row):
    try:tree=ast.parse(text)
    except (SyntaxError,ValueError,RecursionError,OverflowError):
        row['parsed']=False
        return set()
    row['parsed']=True
    used=set()
    here=path.dirname(name)
    package=path.join(here,'__init__.py') in files
    def resolve(module,level=0):
        if level:
            base=here.split('/') if here else []
            if level>len(base)+1:return None
            roots=['/'.join(base[:len(base)+1-level])]
        else:
            roots=['','src']
            if not package:roots.append(here)
        for root in roots:
            prefix=path.join(root,module.replace('.','/'))
            for key in (prefix+'.py',path.join(prefix,'__init__.py')):
                if key in files:return key
    for n in ast.walk(tree):
        if isinstance(n,(ast.AsyncFor,ast.For,ast.If,ast.IfExp,ast.While,ast.ExceptHandler,ast.comprehension)):row['branches']+=1
        if isinstance(n,ast.BoolOp):row['branches']+=len(n.values)-1
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name.startswith('test_'):row['tests']+=1
        if isinstance(n,ast.Import):
            used.update(resolve(a.name) for a in n.names)
        if isinstance(n,ast.ImportFrom):
            module=n.module or ''
            for a in n.names:
                full=(module+'.' if module else '')+a.name
                used.add(resolve(full,n.level) or resolve(module,n.level))
    return used-{None,name}

def tokens(text):
    i=0
    while i<len(text):
        ch=text[i]
        if ch.isspace():i+=1;continue
        if text.startswith('//',i):
            j=text.find('\n',i+2)
            if j<0:break
            i=j+1;continue
        if text.startswith('/*',i):
            j=text.find('*/',i+2)
            if j<0:break
            i=j+2;continue
        if ch in ('"',chr(39),chr(96)):
            start=i;i+=1
            while i<len(text) and text[i]!=ch:i+=2 if text[i]=='\\' else 1
            if i>=len(text):break
            yield text[start:i+1];i+=1;continue
        found=word.match(text,i)
        if found:
            yield found[0];i=found.end()
        else:yield ch;i+=1
word=re.compile(r'[\w$]+|&&|\|\||\?\?|\?\.')
def script(text,add,row):
    seq=[None]+list(tokens(text))+[None]*4
    awaiting=False
    for i in range(1,len(seq)-4):
        prev,t,n,m=seq[i-1:i+3]
        if t in ('if','while','for','case','catch','&&','||','?','??'):row['branches']+=1
        if t in ('test','it') and n=='(':row['tests']+=1
        if t==';':awaiting=False
        if prev in ('.','?.'):continue
        spec=None
        if t in ('require','import') and n=='(':spec=m
        elif t in ('import','export'):
            awaiting=True
            if t=='import' and n and n[0] in ('"',chr(39)):spec=n
        elif awaiting and t=='from':spec=n
        if spec and spec[0] in ('"',chr(39)):
            awaiting=False
            add(spec[1:-1],True)

def css(text,add):
    seq=list(tokens(text))+[None]*6
    for i,t in enumerate(seq[:-6]):
        if t=='@' and seq[i+1]=='import':
            f=seq[i+4] if seq[i+2:i+4]==['url','('] else seq[i+2]
            if f and f[0] in ('"',chr(39)):add(f[1:-1])

class Markup(HTMLParser):
    def __init__(self,add,row):
        super().__init__();self.add=add;self.row=row;self.inline=None
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag=='link' and d.get('href') and d.get('rel')=='stylesheet':self.add(d['href'])
        if tag=='script' and d.get('type','') in ('','module','text/javascript','application/javascript'):
            if d.get('src'):self.add(d['src'])
            else:self.inline='js'
        if tag=='style':self.inline='css'
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.inline=None
    def handle_data(self,text):
        if self.inline=='js':script(text,self.add,self.row)
        if self.inline=='css':css(text,self.add)

def web(name,text,files,row):
    found=set()
    def add(ref,module=False):
        if module and not ref.startswith(('./','../','/')):return
        if not ref or ref.startswith('//') or ':' in ref:return
        ref=re.split(r'[?#]',ref,1)[0]
        target=path.normpath(path.join(path.dirname(name),ref)).lstrip('/')
        if target in files:found.add(target);return
        base,ext=path.splitext(target)
        rewrite={'.js':['.ts','.tsx'],'.jsx':['.tsx'],'.mjs':['.mts'],'.cjs':['.cts']}
        if ext in rewrite:candidates=[base+s for s in rewrite[ext]]
        else:
            candidates=[prefix+'.'+s for prefix in (target,target+'/index') for s in ('js','ts','jsx','tsx','mjs','mts','vue','css')]
        possible=set(candidates).intersection(files)
        if len(possible)==1:found.update(possible)
    suffix=path.splitext(name)[1].lower()
    if suffix in ('.html','.htm','.vue'):
        parser=Markup(add,row)
        try:parser.feed(text);parser.close()
        except (ValueError,AssertionError):row['parsed']=False
    elif suffix=='.css':css(text,add)
    elif suffix in ('.js','.ts','.jsx','.tsx','.cjs','.cts','.mjs','.mts'):script(text,add,row)
    return found-{name}

def scan(files):
    result={}
    for name,text in files.items():
        size=len(text.encode())
        row=dict(bytes=size,size=size,lines=len(text.splitlines()),branches=0,tests=0,parsed=None)
        analyze=python if name.lower().endswith('.py') else web
        row['uses']=sorted(analyze(name,text,files,row))
        result[name]=row
    return result

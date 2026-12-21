"""Narrow, opt-in manager controls for a reviewed local candidate in DSH Browser."""

import json
import secrets
import sys
import threading
import time
from urllib.parse import quote


class Page:
    def __init__(self, entry, prefix):
        self.token = secrets.token_hex(24)
        self.route = prefix + self.token
        self.url = prefix + "taskflow-" + secrets.token_hex(8) + ".html"
        self.data = (
            HTML.replace("@ENTRY@", quote(entry))
            .replace("@TOKEN@", self.token)
            .encode()
        )
        self.lock = threading.Lock()
        self.pending = None
        self.inflight = None
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in sys.stdin.buffer:
            cmd = json.loads(line)
            with self.lock:
                self.pending = (time.monotonic() + 6, cmd)

    def handle(self, req, authority):
        if (
            req.path != self.route
            or req.headers.get("Host") != authority
            or req.headers.get("Origin") != "http://" + authority
            or req.headers.get("X-Taskflow-Page") != "1"
        ):
            return req.send_error(403)
        length = int(req.headers.get("Content-Length", "0"))
        if not 0 < length <= 20000:
            return req.send_error(400)
        payload = json.loads(req.rfile.read(length))
        with self.lock:
            now = time.monotonic()
            out = {}
            if payload.get("poll") and self.pending:
                deadline, cmd = self.pending
                self.pending = None
                if deadline > now:
                    self.inflight = (deadline, cmd)
                    out = cmd
            elif self.inflight:
                deadline, cmd = self.inflight
                if deadline > now and payload.get("id") == cmd["id"]:
                    self.inflight = None
                    print(json.dumps(dict(page=payload)), flush=True)
        raw = json.dumps(out).encode()
        req.send_response(200)
        req.send_header("Content-Type", "application/json")
        req.send_header("Cache-Control", "no-store")
        req.send_header("Content-Length", str(len(raw)))
        req.end_headers()
        req.wfile.write(raw)


HTML = """<!doctype html><meta charset=utf-8><title>Taskflow · 交互验收</title>
<style>body{margin:0}iframe{border:0;width:100vw;height:100vh;display:block}</style>
<iframe title="候选页面" src="@ENTRY@"></iframe>
<script>
const f=document.querySelector('iframe')
const send=x=>fetch('@TOKEN@',{method:'POST',headers:{'X-Taskflow-Page':'1'},body:JSON.stringify(x)}).then(r=>r.json())
const visible=()=>window===top&&document.visibilityState==='visible'&&f.clientWidth>0&&f.clientHeight>0
const read=d=>d.body.innerText.trim().slice(0,1000)
const buttons=d=>[...d.querySelectorAll('button,[role=button]')].filter(b=>!b.disabled&&b.getAttribute('aria-disabled')!=='true'&&b.getClientRects().length&&b.checkVisibility({opacityProperty:true,visibilityProperty:true}))
async function step(c){
  const d=f.contentDocument
  if(!visible()||!d||d.readyState!=='complete'||d.URL!==f.src)throw Error()
  const before=read(d)
  if(c.action==='observe')return {before,buttons:buttons(d).slice(0,20).map(b=>b.innerText.trim().slice(0,80))}
  const matches=buttons(d).filter(b=>b.innerText.trim()===c.label)
  if(matches.length!==1)throw Error()
  const b=matches[0]
  b.scrollIntoView({block:'nearest'})
  const r=b.getBoundingClientRect()
  if(!b.contains(d.elementFromPoint(r.x+r.width/2,r.y+r.height/2)))throw Error()
  b.click()
  await new Promise(r=>setTimeout(r,350))
  if(!visible()||f.contentDocument!==d||d.URL!==f.src)throw Error()
  return {before,result:read(d),steps:'点击 '+c.label}
}
async function poll(){
 try{
  if(visible()){
   const c=await send({poll:true})
   if(c.id){let result;try{result=await step(c)}catch{result={error:'页面不可见、目标非唯一或页面已变化'}}
    await send({...result,id:c.id})}
  }
 }catch{}
 setTimeout(poll,350)
}
poll()
</script>"""

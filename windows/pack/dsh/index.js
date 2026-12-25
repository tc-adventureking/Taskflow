import {spawn} from 'node:child_process'
import {existsSync,readFileSync} from 'node:fs'
import {dirname,resolve,isAbsolute} from 'node:path'
import {createInterface} from 'node:readline'
import {fileURLToPath} from 'node:url'
export const inject=['webServer','tools']
const local=fileURLToPath(new URL('.',import.meta.url))
const load=f=>JSON.parse(readFileSync(resolve(local,f),'utf8'))
const portable=existsSync(resolve(local,'runtime.json'))
const runtime=resolve(local,'../../../p1/codex/plugins/taskflow/src')
const board=portable?resolve(local,existsSync(resolve(local,'board.html'))?'board.html':'../src/board.html'):resolve(runtime,'board.html')
const allowed=new Set('SYSTEMROOT WINDIR SYSTEMDRIVE PATH PATHEXT COMSPEC PROGRAMFILES PROGRAMDATA USERPROFILE TEMP TMP LOCALAPPDATA APPDATA TF_ENABLE_MODEL TF_CHAT_PORT TF_CHAT_MODEL TF_CHAT_MODELS TF_CHAT_CATALOG TF_ENABLE_CODEX_WORKER TF_CODEX_BIN CODEX_HOME TF_ENABLE_AGENT_WORKER TF_AGENT_ENDPOINT TF_AGENT_MODEL TF_AGENT_MODELS TF_AGENT_API_KEY HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY SSL_CERT_FILE HOMEDRIVE HOMEPATH PROGRAMFILES(X86) TF_TEST_ROOT'.split(' '))
const childCap=8
const live=child=>child.exitCode===null&&child.signalCode===null&&!child.killed&&!child.stdin.destroyed
function connect(session,workspace,trim){
 const {command,args}=portable?load('runtime.json'):{
   command:'python.exe',args:['-I','-B','-X','utf8',resolve(runtime,'server.py'),'--plugin','--root',workspace]
 }
 const server=portable && args.find(a=>/(^|[\\/])server\.py$/i.test(a))
 const cwd=!portable?runtime:server?dirname(resolve(local,server)):existsSync(resolve(local,'../src'))?resolve(local,'../src'):local
 const env=Object.fromEntries(Object.entries(process.env).filter(([key])=>allowed.has(key.toUpperCase())))
 const child=spawn(command,[...args,'--session','dsh/'+session],{cwd,env,windowsHide:true,stdio:['pipe','pipe','ignore']})
 let seq=0
 const activeRuns=new Set()
 const pending=new Map()
 function observeState(text){
    try{
       const data=JSON.parse(text)
       if(Array.isArray(data)){
          activeRuns.clear()
          for(const r of data){
             if(r&&typeof r==='object'&&typeof r.id==='string'&&r.phase==='running')activeRuns.add(r.id)
          }
       }else if(data&&typeof data==='object'&&('phase' in data||'running' in data||'draining' in data)){
          const key=typeof data.id==='string'&&data.id?data.id:'__default__'
          const liveRun=data.phase==='running'||(Array.isArray(data.running)&&data.running.length>0)||(Array.isArray(data.draining)&&data.draining.length>0)
          if(liveRun)activeRuns.add(key)
          else activeRuns.delete(key)
       }
    }catch{}
 }
 createInterface({input:child.stdout}).on('line',line=>{
    let result
    try{result=JSON.parse(line)}catch{return}
    if(!result||typeof result!=='object')return
    const q=pending.get(result.id)
    if(!q)return
    pending.delete(result.id);clearTimeout(q.timer)
    const text=result.result?.content?.[0]?.text
    if(result.error||result.result?.isError){
       const message=result.error?.message||text
       q.reject(Error(typeof message==='string'&&message||'MCP 错误'))
    }else if(typeof text!=='string')q.reject(Error('MCP 响应格式无效'))
    else {observeState(text);q.resolve(text)}
 })
 const finish=()=>{activeRuns.clear();for(const q of pending.values()){clearTimeout(q.timer);q.reject(Error('MCP 连接中断'))}pending.clear()}
 child.on('close',finish);child.on('error',finish);child.stdin.on('error',finish)
 return {child,workspace,get inFlight(){return pending.size},get busy(){return pending.size>0||activeRuns.size>0},invoke(name,args){
   if(!live(child))return Promise.reject(Error('MCP 连接中断'))
   return new Promise((resolve,reject)=>{
    const id=++seq,timer=setTimeout(()=>{pending.delete(id);reject(Error('等待 MCP 超时'))},name==='taskflow_delivery'?490000:60000)
    pending.set(id,{timer,resolve,reject})
    child.stdin.write(JSON.stringify({id,jsonrpc:'2.0',method:'tools/call',params:{name,arguments:args}})+'\n')
   }).finally(()=>{if(!pending.size)trim()})
 }}
}
export function apply(ctx){
 const sessions=new Map()
 let clock=0
 function trim(current){
    if(sessions.size<=childCap)return
    const active=[...sessions.values()].filter(s=>s.child&&live(s.child))
    if(active.length<=childCap)return
    const idle=active.filter(s=>s!==current&&!s.busy).sort((a,b)=>a.lastUsed-b.lastUsed)
    for(const s of idle.slice(0,active.length-childCap)){
       if(s.child.kill())sessions.set(s.id,{workspace:s.workspace})
    }
 }
 function service(id,cwd){
    if(!id||typeof id!=='string')throw Error('会话不可用')
    const last=sessions.get(id)
    const workspace=cwd??last?.workspace
    if(!portable && (!workspace || !isAbsolute(workspace) || (last && workspace!==last.workspace)))throw Error('需要固定的 DSH 项目目录')
    const entry=last?.child&&live(last.child)?last:connect(id,workspace,trim)
    entry.lastUsed=++clock
    if(entry!==last){
       entry.id=id
       sessions.set(id,entry)
       trim(entry)
    }
    return entry
 }
 for(const t of load('tools.json')){
    if(t.name==='taskflow_panel')continue
    ctx.tools.register({name:t.name,description:t.description,parameters:t.inputSchema,host:'independent',timeoutMs:t.name==='taskflow_delivery'?495000:65000,
       output:{schema:{type:'string'},render:(_,text)=>[{type:'text',text}]},
       execute(args,exec){
          const s=exec.agent?.session
          if(!s||s.header?.parentSession)throw Error('需要当前主会话')
          if(!portable && !s.header?.cwd)throw Error('需要 DSH 项目目录')
          return service(s.id,s.header?.cwd).invoke(t.name,args)
       }})
 }
 const stop=ctx.webServer.register({kind:'exact',path:'/taskflow-local/board',auth:'required',async handler(req,res){
    res.setHeader('Cache-Control','no-store')
    try{
       const h=req.headers
       if(!/^(localhost|127\.0\.0\.1|\[::1\])(:[0-9]+)?$/i.test(h.host||'')||!h['content-type']?.startsWith('application/json'))throw Error('host')
       if(req.method!=='POST'||h['x-tf']!=='sidebar'||!['::1','127.0.0.1','::ffff:127.0.0.1'].includes(req.socket.remoteAddress))throw Error('access')
       if(h.origin?!['https://'+h.host,'http://'+h.host,'dsh-app://app'].includes(h.origin):h['x-tf-desktop']!=='1')throw Error('origin')
       let all='',size=0
       req.setEncoding('utf8')
       for await(const part of req){if((size+=part.length)>64000)throw Error('size');all+=part}
       const {id,query}=JSON.parse(all)
       if(!sessions.has(id))throw Error('请先在此会话调用 taskflow_open')
       res.setHeader('Content-Type','application/json')
       if(query===null)return res.end(JSON.stringify({html:readFileSync(board,'utf8')}))
       res.end(await service(id).invoke('taskflow_panel',query))
    }catch(e){res.statusCode=403;res.end(JSON.stringify({error:e.message}))}
 }})
 ctx.effect(()=>()=>{stop();for(const {child} of sessions.values())child?.kill();sessions.clear()},'Taskflow')
}

import {spawn} from 'node:child_process'
import {existsSync,readFileSync} from 'node:fs'
import {resolve,isAbsolute} from 'node:path'
import {createInterface} from 'node:readline'
import {fileURLToPath} from 'node:url'
export const inject=['webServer','tools']
const local=fileURLToPath(new URL('.',import.meta.url))
const load=f=>JSON.parse(readFileSync(resolve(local,f),'utf8'))
const portable=existsSync(resolve(local,'../bundle.json'))
const runtime=resolve(local,portable?'../src':'../../../p1/codex/plugins/taskflow/src')
const allowed=new Set('SYSTEMROOT WINDIR SYSTEMDRIVE PATH PATHEXT COMSPEC PROGRAMFILES PROGRAMDATA USERPROFILE TEMP TMP LOCALAPPDATA APPDATA'.split(' '))
function connect(session,workspace){
 const {command,args}=portable?load('runtime.json'):{
   command:'python.exe',args:['-I','-B','-X','utf8',resolve(runtime,'server.py'),'--plugin','--root',workspace]
 }
 const env=Object.fromEntries(Object.entries(process.env).filter(([key])=>allowed.has(key.toUpperCase())))
 const child=spawn(command,[...args,'--session','dsh/'+session],{cwd:runtime,env,windowsHide:true,stdio:['pipe','pipe','ignore']})
 let seq=0
 const pending=new Map()
 createInterface({input:child.stdout}).on('line',line=>{
    const result=JSON.parse(line),q=pending.get(result.id)
    if(!q)return
    pending.delete(result.id);clearTimeout(q.timer)
    if(result.error||result.result?.isError)q.reject(Error(result.error?.message||result.result.content[0].text))
    else q.resolve(result.result.content[0].text)
 })
 const finish=()=>{for(const q of pending.values()){clearTimeout(q.timer);q.reject(Error('MCP 连接中断'))}pending.clear()}
 child.on('close',finish);child.on('error',finish);child.stdin.on('error',finish)
 return {child,workspace,invoke(name,args){
   return new Promise((resolve,reject)=>{
    const id=++seq,timer=setTimeout(()=>{pending.delete(id);reject(Error('等待 MCP 超时'))},name==='taskflow_delivery'?490000:60000)
    pending.set(id,{timer,resolve,reject})
    child.stdin.write(JSON.stringify({id,jsonrpc:'2.0',method:'tools/call',params:{name,arguments:args}})+'\n')
   })
 }}
}
export function apply(ctx){
 const sessions=new Map()
 function service(id,cwd){
    if(!id||typeof id!=='string')throw Error('会话不可用')
    const last=sessions.get(id)
    const workspace=cwd??last?.workspace
    if(!portable && (!workspace || !isAbsolute(workspace) || (last && workspace!==last.workspace)))throw Error('需要固定的 DSH 项目目录')
    if(!last||last.child.exitCode!==null||last.child.signalCode!==null)sessions.set(id,connect(id,workspace))
    return sessions.get(id)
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
       if(query===null)return res.end(JSON.stringify({html:readFileSync(resolve(runtime,'board.html'),'utf8')}))
       res.end(await service(id).invoke('taskflow_panel',query))
    }catch(e){res.statusCode=403;res.end(JSON.stringify({error:e.message}))}
 }})
 ctx.effect(()=>()=>{stop();for(const {child} of sessions.values())child.kill();sessions.clear()},'Taskflow')
}

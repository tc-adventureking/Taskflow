import assert from 'node:assert/strict'
import {cpSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {Readable} from 'node:stream'
import {pathToFileURL} from 'node:url'
import {runInNewContext} from 'node:vm'
import {setImmediate as tick} from 'node:timers/promises'

const source=new URL('../windows/pack/dsh/',import.meta.url)
const dir=mkdtempSync(join(tmpdir(),'dsh-p1-'))
const tools=new Map()
let route,dispose
const open=(id,mode)=>tools.get('taskflow_open').execute({mode},{agent:{session:{id,header:{}}}})
async function panel(id){
 const req=Object.assign(Readable.from([JSON.stringify({id,query:{op:'history'}})]),{
   method:'POST',socket:{remoteAddress:'127.0.0.1'},
   headers:{host:'localhost',origin:'dsh-app://app','content-type':'application/json','x-tf':'sidebar'}
 })
 const res={statusCode:200,setHeader(){},end(body){this.body=body}}
 await route.handler(req,res)
 assert.equal(res.statusCode,200,res.body)
 return JSON.parse(res.body)
}
try{
 cpSync(source,dir,{recursive:true})
 writeFileSync(join(dir,'runtime.json'),JSON.stringify({command:process.execPath,args:['mock.cjs']}))
 writeFileSync(join(dir,'mock.cjs'),`
 require('node:readline').createInterface({input:process.stdin}).on('line',line=>{
   const {id,params}=JSON.parse(line)
   console.log('startup noise')
   console.log('null')
   console.log('{}')
   const replies={bad:{result:{}},error:{error:{}},failed:{result:{isError:true}},
     running:{result:{content:[{text:JSON.stringify({id:'run-1',pid:process.pid,phase:'running',running:['n1']})}]}},
     review_other:{result:{content:[{text:JSON.stringify({id:'run-2',pid:process.pid,phase:'review',running:[]})}]}},
     review:{result:{content:[{text:JSON.stringify({id:'run-1',pid:process.pid,phase:'review',running:[]})}]}},
     ok:{result:{content:[{text:String(process.pid)}]}}}
   console.log(JSON.stringify({id,...replies[params.arguments.mode||'ok']}))
 })
 `)
 const {apply}=await import(pathToFileURL(join(dir,'index.js')))
 apply({tools:{register(t){tools.set(t.name,t)}},webServer:{register(r){route=r;return ()=>{}}},
   effect(fn){dispose=fn()}})
 await assert.rejects(open('a','bad'),/MCP 响应格式无效/)
 for(const mode of ['error','failed'])await assert.rejects(open('a',mode),/MCP 错误/)
 const first=Number(await open('a')),second=Number(await open('b'))
 for(const id of 'cdefgh')await open(id)
 assert.equal(await panel('a'),first)
 await open('i')
 assert.equal(await panel('a'),first)
 assert.notEqual(await panel('b'),second)
 // A session with active running workers must not be evicted by LRU trim,
 // even after inspecting a different finished run in the same session.
 const activeSession=JSON.parse(await open('busy','running')).pid
 assert.equal(JSON.parse(await open('busy','review_other')).pid,activeSession)
 for(const id of 'jklmnopqrs')await open(id)
 assert.equal(JSON.parse(await open('busy','review')).pid,activeSession)
 // Once run-1 itself returns to review (idle), it becomes eligible for eviction again.
 for(const id of 'tuvwxyz01')await open(id)
 assert.notEqual(Number(await open('busy')),activeSession)
 console.log('DSH host passed: malformed responses, LRU eviction, active-run protection and sidebar reconnect')
}finally{
 dispose?.()
 rmSync(dir,{recursive:true,force:true,maxRetries:5})
}

// Run the registered component with persistent hook slots and effect cleanup.
let App,cursor,requests=0
const hooks=[],effects=[],frame=new EventTarget()
const React={
 createElement:(type,props,...children)=>({type,props,children}),
 useRef(){return hooks[cursor++]??={current:frame}},
 useState(initial){
   const i=cursor++
   return [hooks[i]??=initial,v=>{hooks[i]=typeof v==='function'?v(hooks[i]):v}]
 },
 useEffect(fn,deps){
   const i=cursor++,prev=effects[i]
   if(prev&&deps.every((d,j)=>d===prev.deps[j]))return
   prev?.cleanup()
   effects[i]={deps,cleanup:fn()}
 }
}
const window=Object.assign(new EventTarget(),{setInterval:()=>0,__ModuleLoader__:{load({factory}){
 factory(()=>React).apply({effect:fn=>fn(),get:()=>undefined,on:()=>()=>{},sidebarRightTabs:{register(){}},
   sidebarRight:{commandTarget:()=>({sessionId:'a'})},
   slots:{inject:(_,fn)=>fn(),register:({name},component)=>{if(name==='sidebar.right.pane.tab')App=component}}})
}}})
runInNewContext(readFileSync(new URL('client.js',source),'utf8'),{
 window,AbortController,clearInterval,location:{protocol:'dsh-app:'},
 async fetch(){
   const ok=++requests===2
   return {ok,status:ok?200:403,json:async()=>ok?{html:'<head></head>'}:{error:'请先在此会话调用 taskflow_open'}}
 }
})
function render(){
 cursor=0
 return App({getSession:()=>'a'}).children[0]
}
try{
 render()
 await tick()
 const {children:[message,button]}=render()
 assert.match(message,/taskflow_open/)
 assert.equal(button.type,'button')
 assert.equal(button.children[0],'重新加载')
 button.props.onClick()
 render()
 await tick()
 assert.equal(render(),'')
 assert.equal(requests,2)
 assert.equal(frame.srcdoc,'<head><meta name="taskflow-dsh"></head>')
 console.log('DSH sidebar passed: 403, retry and iframe load')
}finally{effects.forEach(e=>e.cleanup())}

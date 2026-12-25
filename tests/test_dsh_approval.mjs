import {runInNewContext} from 'node:vm'
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {copyFileSync,cpSync,existsSync,mkdirSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {Readable} from 'node:stream'
import {fileURLToPath,pathToFileURL} from 'node:url'

const repo=fileURLToPath(new URL('../',import.meta.url))
const src=join(repo,'p1/codex/plugins/taskflow/src')
const temp=mkdtempSync(join(tmpdir(),'taskflow-cache-'))
const cache=join(temp,'dsh'),root=join(temp,'workspace'),id='offline'
const tools=new Map()
let route,dispose
async function board(query,session=id,watch=false){
 const req=Object.assign(Readable.from([JSON.stringify({id:session,query,watch})]),{
   method:'POST',socket:{remoteAddress:'127.0.0.1'},
   headers:{host:'localhost',origin:'dsh-app://app','content-type':'application/json','x-tf':'sidebar'}
 })
 const res={statusCode:200,setHeader(){},end(body){this.body=body}}
 await route.handler(req,res)
 assert.equal(res.statusCode,200,res.body)
 return JSON.parse(res.body)
}
try{
 mkdirSync(root)
 cpSync(join(repo,'windows/pack/dsh'),cache,{recursive:true})
 copyFileSync(join(src,'board.html'),join(cache,'board.html'))
 const command=execFileSync('python',['-B','-X','utf8','-c','import sys;print(sys.executable)'],{encoding:'utf8'}).trim()
 const args=['-I','-B','-X','utf8',join(src,'server.py'),'--root',root,'--store',join(temp,'store')]
 writeFileSync(join(cache,'runtime.json'),JSON.stringify({command,args}))
 for(const name of ['bundle.json','src'])assert.equal(existsSync(join(temp,name)),false)
 const {apply}=await import(pathToFileURL(join(cache,'index.js')).href)
 apply({tools:{register(t){tools.set(t.name,t)}},webServer:{register(r){route=r;return ()=>{}}},
        effect(fn){dispose=fn()}})
 assert.equal(route.path,'/taskflow-local/board')
 assert.equal(await tools.get('taskflow_open').execute({},{agent:{session:{id,header:{}}}}),'当前会话任务拓扑')
 assert.equal((await board(null)).html,readFileSync(join(src,'board.html'),'utf8'))
 assert.deepEqual(await board({op:'history'}),[])

 assert(tools.has('taskflow_approve')&&tools.has('taskflow_pm_start')&&!tools.has('taskflow_panel'))
 const call=async(name,args)=>JSON.parse(await tools.get('taskflow_'+name).execute(args,{agent:{session:{id,header:{}}}}))
 const plan={nodes:[{id:'a',who:'manager',seconds:1,action:1},{id:'b',needs:['a'],who:'manager',seconds:1,action:1}]}
 const proposal=await call('pm_propose',{plan,confirm:true})
 assert.equal(proposal.phase,'approval')
 assert.equal(proposal.attempts.length,0)
 assert.deepEqual(proposal.running,[])
 assert.equal((await board(null,id,true)).run,proposal.id)
 assert.deepEqual(await board(null,'other',true),{})
 const doc=new EventTarget(), opens=[], clean=[]
 let tick,active='other',factory
 const window={setInterval(f){tick=f},clearInterval(){},__ModuleLoader__:{load(x){factory=x.factory}}}
 runInNewContext(readFileSync(join(cache,'client.js'),'utf8'),{window,document:doc,location:{protocol:'dsh-app:'},AbortController,console,fetch:async(_,opts)=>{
   const q=JSON.parse(opts.body)
   const data=await board(null,q.id,q.watch)
   return {ok:true,json:async()=>data}
 }})
 factory(()=>({})).apply({effect(f){clean.push(f())},sidebarRight:{commandTarget:()=>({sessionId:active}),openTab:k=>opens.push(k)},sidebarRightTabs:{register(){}},slots:{inject:()=>{}}})
 await tick()
 assert.deepEqual(opens,[])
 active=id
 const pending=tick();active='other';await pending
 assert.deepEqual(opens,[])
 active=id;await tick();await tick()
 assert.deepEqual(opens,['taskflow-local'])
 const v1={id:proposal.id,v:proposal.v}
 const revision=await call('revise',{...v1,plan,confirm:true})
 assert.equal(revision.phase,'approval')
 await tick();await tick()
 assert.equal(opens.length,2)
 await assert.rejects(board({op:'approve',...v1}),/stale/)
 assert.equal((await board({op:'status',id:proposal.id})).attempts.length,0)
 const approved=await board({op:'approve',id:proposal.id,v:revision.v})
 assert.equal(approved.phase,'running')
 const start=await call('pm_start',{plan})
 assert.equal(start.phase,'running')
 await tick()
 assert.equal(opens.length,3)
 const wait=await call('pm_start',{plan,confirm:true})
 assert.equal(wait.phase,'approval')
 assert.equal(wait.attempts.length,0)
 await assert.rejects(call('approve',{id:wait.id,v:wait.v+1}),/stale/)
 const manager=await call('approve',{id:wait.id,v:wait.v})
 assert.equal(manager.phase,'running')
 console.log('PASS direct start, confirm flag, stale manager approval rejected, manager approval')
 const auto=await call('pm_propose',{plan})
 assert.equal(auto.phase,'running')
 assert.equal(auto.autoReview.source,'rules')
 const revised=await call('revise',{id:auto.id,v:auto.v,plan})
 assert.equal(revised.phase,'running')
 const joint={...plan,required:['sum'],tests:[{id:'sum',checks:[{
   expr:{op:'add',args:[{op:'read',key:'a'},{op:'read',key:'b'}]},expected:2
 }]}]}
 const integrated=await call('pm_propose',{plan:joint})
 assert.equal(integrated.autoReview.source,'rules')
 let final
 for(let i=0;i<60;i++){
    final=await call('status',{id:integrated.id})
    if(final.phase!=='running')break
    await new Promise(resolve=>setTimeout(resolve,50))
 }
 assert.equal(final.phase,'review')
 assert.equal(final.checks[0].ok,true)
 assert.equal((await call('merge',{id:final.id,v:final.v,revision:final.revision})).phase,'delivered')
 const complex={nodes:[plan.nodes[0],{id:'review',who:'manager',seconds:1,task:'inspect',needs:['a']}]}
 const missing=await call('pm_propose',{plan:complex})
 assert.equal(missing.phase,'running')
 assert.equal(missing.v,2)
 assert.equal(missing.plan.nodes[0].id,'replan')
 assert.equal(missing.plan.nodes[0].provider,undefined)
 assert.equal(missing.recovery.originalPlan.nodes[1].id,'review')
 assert.equal(missing.autoReview.decision,'unavailable')
 assert.deepEqual(missing.recovery.independent,['a'])
 const testModule=join(cache,'review-test.mjs')
 writeFileSync(testModule,readFileSync(join(cache,'index.js'),'utf8')+'\nexport {advance}')
 const {advance}=await import(pathToFileURL(testModule).href)
 const candidate=await call('revise',{id:missing.id,v:missing.v,confirm:true,plan:complex})
 const responses=[],requests=[],invocations=[]
 const ctx={llm:{async *stream(opts){
   requests.push(opts)
   yield {type:'block-end',block:{type:'text',text:responses.shift()}}
   yield {type:'finish',reason:{kind:'stop'}}
 }}}
 const ids=[]
 const entry={models:['mock/a'],async withReviewer(key,signal,read){
   const id='test-review-'+ids.length
   ids.push(id)
   return {...await read(id),reviewSession:id}
 },async invoke(name,args){
   invocations.push(name)
   return JSON.stringify(await call('approve',args))
 }}
 const review=async run=>JSON.parse(await advance(ctx,entry,{...run,plan:{...run.plan,confirm:false}},{},null))
 responses.push('','')
 assert.equal((await review(candidate)).autoReview.decision,'unavailable')
 responses.push('{"decision":"reject","reason":"scope"}')
 const denied=await review(candidate)
 assert.equal(denied.autoReview.decision,'reject')
 assert.equal(denied.recovery.action,'taskflow_revise')
 assert.equal(invocations.length,0)
 assert.equal(requests.length,3)
 const fresh=await call('revise',{id:candidate.id,v:candidate.v,confirm:true,plan:{nodes:[{...complex.nodes[1],needs:[],task:'read only'}]}})
 responses.push('','{"decision":"approve","reason":"safe"}')
 const accepted=await review(fresh)
 assert.equal(accepted.phase,'running')
 assert.equal(accepted.autoReview.attempt,2);assert.equal(accepted.autoReview.reviewSession,'test-review-4')
 assert.equal(new Set(requests.map(r=>r.sessionId)).size,5)
 assert(requests.every(r=>r.tools.length===0))
 assert.deepEqual(invocations,['taskflow_approve'])
 console.log('PASS automatic proposal, revision, reviewer isolation, empty retries, rejection, alternative approval')
 clean.forEach(f=>f?.())
 console.log('PASS proposal, no auto-run, scoped sidebar, deduplication, revision, stale rejection, panel confirmation')
}finally{
 dispose?.()
 rmSync(temp,{recursive:true,force:true,maxRetries:5})
}

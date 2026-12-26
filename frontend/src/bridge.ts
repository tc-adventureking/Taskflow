import type { Budget } from './budget'
export type Task={id:string,title:string,task:string,needs:string[],role?:string,mode?:string,model?:string,effort?:string,[k:string]:any}
export type Plan={nodes:Task[],limit?:number,name?:string,targetCredits?:number,[k:string]:any}
export type Row={status:string,attempt:number,budget?:Budget,[k:string]:any}
export type Run={plan:Plan,tasks:Record<string,Row>,sessionModel?:string}
export type State={id:string,v:number,revision?:string,phase:string,plan:Plan,attempts:any[],usage:any[],events:any[],mail:any[],[k:string]:any}
export type CanvasSeat={vertical:boolean,width:number,height:number}
export type View={x:number,y:number,z:number,canvas?:CanvasSeat,scroll:number,selected:string,expanded:boolean[],xy:Record<string,number[]>,tab?:string,detail?:boolean,all?:boolean}
export const titles:Record<string,string>={approval:'等待确认',preview:'等待交互核验',review:'待验收',running:'执行中',held:'已挂起',paused:'已暂停',repair:'需要返修',rejected:'已拒绝',stopped:'已停止',budget:'预算受限',blocked:'能力或材料不足',conflict:'集成冲突',interrupted:'写入中断',drift:'目标变化',delivered:'已交付',rolled_back:'已回滚',applying:'写入中'}
export const json=(x:unknown)=>JSON.stringify(x,null,2)
export const clock=(at:number)=>new Date(at*1000).toLocaleTimeString('zh-CN',{hour12:false})
export const host=typeof document!=='undefined'&&document.querySelector('meta[name=taskflow-dsh]')?'DSH':'Codex'
export type NativeUsage={
 uncachedInputTokens:number,outputTokens:number,cacheReadTokens:number,cacheWriteTokens:number
}
const usageKeys=['uncachedInputTokens','outputTokens','cacheReadTokens','cacheWriteTokens'] as const
function readNativeUsage(value:any):NativeUsage|undefined{
 if(!value||typeof value!=='object'||!usageKeys.every(key=>Number.isSafeInteger(value[key])&&value[key]>=0))return
 const usage=Object.fromEntries(usageKeys.map(key=>[key,value[key]])) as NativeUsage
 if(Number.isSafeInteger(usageKeys.reduce((sum,key)=>sum+usage[key],0)))return usage
}
export type HostContext={theme?:'light'|'dark',sessionModel?:string,nativeUsage?:NativeUsage}
let context:HostContext={}
const contextListeners=new Set<(value:HostContext)=>void>()
export function watchHostContext(listener:(value:HostContext)=>void){
 contextListeners.add(listener)
 listener(context)
 return ()=>{contextListeners.delete(listener)}
}
function hostContext(value:any){
 if(!value||typeof value!=='object')return
 const next={...context}
 if(Object.hasOwn(value,'theme'))next.theme=value.theme==='dark'||value.theme==='light'?value.theme:undefined
 if(host==='DSH'&&Object.hasOwn(value,'taskflowSessionModel'))
   next.sessionModel=typeof value.taskflowSessionModel==='string'?value.taskflowSessionModel.slice(0,160).trim()||undefined:undefined
 if(host==='DSH'&&Object.hasOwn(value,'taskflowTokenUsage'))
   next.nativeUsage=readNativeUsage(value.taskflowTokenUsage)
 if(next.theme===context.theme&&next.sessionModel===context.sessionModel&&
    usageKeys.every(key=>next.nativeUsage?.[key]===context.nativeUsage?.[key]))return
 context=next
 contextListeners.forEach(listener=>listener(next))
}
let seq=0
const pending=new Map<number,{resolve:(x:any)=>void,reject:(e:Error)=>void}>()
function post(method:string,params:any) {
 const id=++seq
 return new Promise<any>((resolve,reject)=>{
   pending.set(id,{resolve,reject})
   parent.postMessage({jsonrpc:'2.0',id,method,params},'*')
   setTimeout(()=>{if(pending.delete(id))reject(Error('宿主响应超时，请刷新核实执行结果'))},30000)
 })
}
export async function init(){
 window.addEventListener('message',({source,data})=>{
   if(source!==parent||!data)return
   if(data.method==='ui/notifications/host-context-changed')hostContext(data.params)
   const q=pending.get(data.id)
   if(q){pending.delete(data.id);if(data.error)q.reject(Error(data.error.message));else q.resolve(data.result)}
 })
 const opened=await post('ui/initialize',{appInfo:{name:'Taskflow',version:'1.1.5'},appCapabilities:{},protocolVersion:'2026-01-26'})
 hostContext(opened?.hostContext)
 parent.postMessage({jsonrpc:'2.0',method:'ui/notifications/initialized',params:{}},'*')
}
export async function call(op:string,args:object={}){
 const result=await post('tools/call',{name:'taskflow_panel',arguments:{op,...args}})
 if(result.isError)throw Error(result.content[0].text)
 return JSON.parse(result.content[0].text)
}
export function cmd(s:State){return {id:s.id,v:s.v,...(s.revision?{revision:s.revision}:{})}}
export function present(s:State,plan=s.plan,editing=false,sessionModel?:string):Run{
 const tasks:Record<string,Row>=Object.create(null)
 const nodes=plan.nodes.map(n=>{
    const id=n.id,needs=n.needs||[],done=Object.hasOwn(s.done,id)?s.done[id]:undefined
    const attempts=s.attempts.filter(a=>a.node===id),a=attempts.filter(a=>a.v===s.v).at(-1)
    const manual=!n.provider&&!n.workspace&&!('action' in n)
    const role=({verify:'核验',research:'调研',integrate:'集成',implement:'执行'} as Record<string,string>)[n.kind]||'执行'
    const status=editing?'draft':done?'done':s.held?.includes(id)?'held':s.running.includes(id)?'running':
      s.phase==='stopped'||s.phase==='rejected'?'cancelled':a?.error?'failed':
      ['paused','approval','budget','blocked','repair'].includes(s.phase)?({budget:'blocked',repair:'blocked',approval:'draft'} as any)[s.phase]||s.phase:
      needs.some(k=>!Object.hasOwn(s.done,k))?'waiting':'ready'
    const rows=s.usage.filter(x=>x.attempt&&attempts.some(a=>a.id===x.attempt))
    const counted=rows.filter(x=>x.input!=null&&x.output!=null)
    const sum=(k:string)=>rows.every(x=>x[k]!=null)?rows.reduce((a,b)=>a+b[k],0):null
    const budget=counted.length?{attempts:attempts.length,partial:Number(counted.length<attempts.filter(x=>x.provider).length||counted.length<rows.length),missing:0,tokens:counted.reduce((t,x)=>t+x.input+x.output,0),credits:sum('credits'),usd:null}:undefined
    const route=editing?undefined:a||attempts.find(x=>x.id===done?.attempt)
    const fallback=n.provider==='codex'?s.workerDefaults?.codex:undefined
    const resolvedModel=route?.observedModel||route?.model||(n.model||fallback?.model||undefined)
    const resolvedEffort=route?.observedEffort||route?.effort||n.effort||fallback?.effort||undefined
    tasks[id]={status,attempt:attempts.length,local:!n.provider&&!manual,reused:done&&done.v!==s.v,needsRecovery:Object.hasOwn(s.refresh,id),provider:n.provider,pid:a?.pid??a?.workerPid,threadId:a?.threadId??a?.workerMeta?.threadId,turnId:a?.turnId??a?.workerMeta?.turnId,startedAt:a?.start,endedAt:a?.end,workerMeta:a?.workerMeta,tokens:budget?undefined:a?.workerMeta?.tokensUsed,error:a?.error,budget,model:route?.observedModel||route?.model,effort:route?.observedEffort||route?.effort,defaultModel:fallback?.model,defaultEffort:fallback?.effort,displayModel:resolvedModel,displayEffort:resolvedEffort}
    return {...n,systemReview:false,needs,title:String(n.title||n.id),task:String(n.task||''),role,mode:manual?'pm':n.provider==='codex'?'codex':n.provider==='agent'?'agent':n.provider?'text':'local',model:typeof n.model==='string'?n.model:''}
 })
 const stage=s.reviewNode
 if(stage&&!editing){
   const status=stage.status||(s.phase==='approval'?'draft':s.phase==='stopped'||s.phase==='rejected'?'cancelled':'waiting')
   tasks[stage.id]={status,local:true,attempt:stage.attempts||0,error:stage.error,startedAt:stage.start,endedAt:stage.end}
   nodes.push({...stage,role:'审核',mode:'local',model:''})
 }
 return {plan:{...plan,nodes},tasks,sessionModel}
}
// A single serial writer per graph. A stale writer cannot overwrite a later window.
let generation=0
function equivalent(a:View,b:View){
  return (['x','y','z','selected','scroll','tab','detail','all'] as const).every(k=>a[k]===b[k]) &&
    (['vertical','width','height'] as const).every(k=>a.canvas?.[k]===b.canvas?.[k]) &&
    a.expanded.every((x,i)=>b.expanded[i]===x) &&
    Object.keys(a.xy).length===Object.keys(b.xy).length &&
    Object.entries(a.xy).every(([id,xy])=>xy[0]===b.xy[id]?.[0]&&xy[1]===b.xy[id]?.[1])
}
export function checkpoint(s:State,initial:any,fail:(msg:string)=>void){
 let view=initial.position as View|null,sequence=initial.sequence,timer=0,sending=false,disabled=false,queued:View|null=null
 const key={id:s.id,v:s.v}
 async function flush(){
   if(sending||disabled)return
   sending=true
   try{
    while(queued){
      const position=queued;queued=null
      // The canvas dimensions are per-window. Keep the on-disk view
      // compatible with previous plugin versions and rollback.
      const {canvas:_,...stored}=position
      sequence=(await call('view_save',{...key,sequence,position:stored})).sequence
    }
   }catch(e:any){disabled=true;fail(e.message)}finally{sending=false}
 }
 return {generation:++generation,get current(){return view?.xy?view:null},flush,update(change:Partial<View>){
    if(disabled)return
    const next={expanded:[false,false,false,false],scroll:0,selected:s.plan.nodes[0].id,...view,...change} as View
    if(view?.xy && equivalent(view,next))return
    view=next
    if(!view.xy)return
    queued=view;clearTimeout(timer);timer=window.setTimeout(flush,130)
 }}
}

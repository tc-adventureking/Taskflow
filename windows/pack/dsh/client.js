window.__ModuleLoader__.load({id:'dsh-taskflow-local',factory(require){
 const React=require('react'),h=React.createElement,id='taskflow-local'
 function apply(ctx){
   function App({getSession}){
     const tid=getSession(),frame=React.useRef(null),[issue,setIssue]=React.useState('')
     React.useEffect(()=>{
       const controller=new AbortController()
       const same=()=>!controller.signal.aborted&&ctx.sidebarRight.commandTarget(null)?.sessionId===tid
       async function api(query){
          if(!same())throw Error('会话已变更')
          const r=await fetch('/taskflow-local/board',{method:'POST',headers:{'Content-Type':'application/json','X-TF':'sidebar','X-TF-Desktop':location.protocol==='dsh-app:'?'1':'0'},body:JSON.stringify({id:tid,query}),signal:controller.signal})
          const v=await r.json();if(!r.ok)throw Error(v.error)
          return v
       }
       const receive=async e=>{
          if(!same()||e.source!==frame.current?.contentWindow||!e.data?.id)return
          const {id,method,params}=e.data
          try{
             let result={}
             if(method==='tools/call'&&params.name==='taskflow_panel')result={content:[{type:'text',text:JSON.stringify(await api(params.arguments))}]}
             if(same())e.source.postMessage({jsonrpc:'2.0',id,result},'*')
          }catch(err){if(same())e.source.postMessage({jsonrpc:'2.0',id,error:{message:err.message}},'*')}
       }
        window.addEventListener('message',receive)
        api(null).then(x=>{if(same()){setIssue('');frame.current.srcdoc=x.html.replace('<head>','<head><meta name="taskflow-dsh">')}}).catch(err=>setIssue(err.message))
        return ()=>{controller.abort();window.removeEventListener('message',receive)}
      },[tid])
      React.useEffect(()=>{
       let alive=true,unsubscribe=()=>{},release=null
       // DSH native usage is read-only telemetry for the current conversation.
       // It is sent to the iframe as a notification and never written to TaskFlow's
       // worker ledger or treated as priced credits.
       const nativeUsage=()=>{
        const win=ctx.sessions?.binding(tid)?.eventSource.getSnapshot()
        let calls=0,input=0,output=0,cachedRead=0,cachedWrite=0,total=0,model=''
        for(const entry of win?.entries||[]){
         if(entry?.type!=='event')continue
         const e=entry.event
         if(e?.type==='assistant/message'&&e.data?.usage){
          const u=e.data.usage
          calls++;input+=u.inputTokens||0;output+=u.outputTokens||0
          cachedRead+=u.cacheReadTokens||0;cachedWrite+=u.cacheWriteTokens||0
          total+=u.totalTokens??((u.inputTokens||0)+(u.outputTokens||0)+(u.cacheReadTokens||0)+(u.cacheWriteTokens||0))
          model=e.data.message?.source?.model||model
         }else if(e?.type==='request/context'&&e.data?.model)model=e.data.model
        }
        return calls?{calls,input,output,cachedRead,cachedWrite,total,model:model||undefined}:undefined
       }
       const send=()=>{if(!alive)return;frame.current?.contentWindow?.postMessage({jsonrpc:'2.0',method:'host/update',params:{appearance:'light',usage:nativeUsage()}}, '*')}
       const initialized=e=>{if(e.source===frame.current?.contentWindow&&e.data?.method==='ui/notifications/initialized')send()}
       window.addEventListener('message',initialized)
       try{
        release=ctx.sessions?.retain(tid,{source:'controllerOperation'})
        if(release?.ready)release.ready.then(()=>{if(!alive)return;unsubscribe=release.binding.eventSource.subscribe(send);send()}).catch(()=>{})
       }catch(_){/* older DSH: TaskFlow remains usable, native usage is simply unavailable */}
       const timer=window.setInterval(send,2400)
       frame.current?.addEventListener('load',send)
       return ()=>{alive=false;clearInterval(timer);window.removeEventListener('message',initialized);frame.current?.removeEventListener('load',send);unsubscribe();try{release?.release()}catch(_){}}
      },[tid])
     return h(React.Fragment,null,issue,h('iframe',{ref:frame,sandbox:'allow-scripts',title:'任务拓扑',style:{width:'100%',height:'100%',border:0}}))
   }
   ctx.effect(()=>ctx.sidebarRightTabs.register({id,kind:id,title:()=>'任务拓扑',guide:[{id,order:21,title:()=>'任务拓扑',description:()=>'当前会话的依赖、核验和交付',icon:()=>h('span',null,'◩')}]}),'Taskflow')
   for(const [name,component] of [['sidebar.right.pane.tab',App],['sidebar.right.pane.tab.title',()=>h('span',null,'任务拓扑')]]){
     ctx.effect(()=>ctx.slots.inject(name,()=>ctx.slots.register({name,key:id,inject:session=>({getSession:()=>session})},component)),'Taskflow '+name)
   }
 }
  return {inject:['slots','sidebarRight','sidebarRightTabs','sessions'],apply}
}})

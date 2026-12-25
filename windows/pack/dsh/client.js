window.__ModuleLoader__.load({id:'dsh-taskflow-local',factory(require){
 const React=require('react'),h=React.createElement,id='taskflow-local'
 function apply(ctx){
   // Check only the visible session. No Python process or ledger read on watch.
   const prefKey='taskflow-local.appearance.v1'
   let appearance='auto'
   try{
     const saved=window.localStorage.getItem(prefKey)
     if(saved==='light'||saved==='dark')appearance=saved
   }catch{}
   function hostTheme(){
     const value=ctx.get?.('theme')?.getTheme?.()?.active?.colorScheme
     if(value==='dark'||value==='light')return value
     if(typeof document==='undefined')return null
     const scheme=getComputedStyle(document.documentElement).colorScheme
     if(scheme==='dark'||scheme==='light')return scheme
     return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches?'dark':'light'
   }
   const focus=new Map(), listeners=new Set()
   ctx.effect(()=>{
     if(typeof ctx.sidebarRight.openTab!=='function')return ()=>{}
     const controller=new AbortController()
     const active=()=>ctx.sidebarRight.commandTarget(null)?.sessionId
     let pending=false
     async function check(){
       if(pending||controller.signal.aborted||document.hidden)return
       const tid=active()
       if(!tid)return
       pending=true
       try{
         const r=await fetch('/taskflow-local/board',{method:'POST',headers:{'Content-Type':'application/json','X-TF':'sidebar','X-TF-Desktop':location.protocol==='dsh-app:'?'1':'0'},body:JSON.stringify({id:tid,watch:true}),signal:controller.signal})
         if(!r.ok)return
         const event=await r.json()
         if(!event.token||controller.signal.aborted||document.hidden||tid!==active()||focus.get(tid)?.token===event.token)return
         const previous=focus.get(tid)
         focus.set(tid,event)
         try{await ctx.sidebarRight.openTab(id)}
         catch(err){if(previous)focus.set(tid,previous);else focus.delete(tid);throw err}
         if(!controller.signal.aborted&&tid===active())for(const fn of listeners)fn(tid,event)
       }catch(err){if(!controller.signal.aborted)console.warn('Taskflow sidebar',err.message)}
       finally{pending=false}
     }
     const timer=window.setInterval(check,2000)
     document.addEventListener('visibilitychange',check)
     return ()=>{controller.abort();window.clearInterval(timer);document.removeEventListener('visibilitychange',check)}
   },'Taskflow proposals')
   function App({getSession}){
     const tid=getSession(),frame=React.useRef(null),[issue,setIssue]=React.useState('')
     const [attempt, setAttempt] = React.useState(0)
     React.useEffect(()=>{
       const controller=new AbortController()
       const current=focus.get(tid)
       const reopen=(session,event)=>{if(session===tid&&event.token!==current?.token&&(event.run||!frame.current?.srcdoc))setAttempt(n=>n+1)}
       listeners.add(reopen)
       const same=()=>!controller.signal.aborted&&ctx.sidebarRight.commandTarget(null)?.sessionId===tid
       async function api(query){
          if(!same())throw Error('会话已变更')
          const r=await fetch('/taskflow-local/board',{method:'POST',headers:{'Content-Type':'application/json','X-TF':'sidebar','X-TF-Desktop':location.protocol==='dsh-app:'?'1':'0'},body:JSON.stringify({id:tid,query}),signal:controller.signal})
          const v=await r.json();if(!r.ok)throw Error(v.error)
          if(query?.op==='history'&&current?.run&&Array.isArray(v)){
             const i=v.findIndex(entry=>entry.id===current.run)
             if(i>0)v.unshift(...v.splice(i,1))
          }
          return v
       }
       // rc.3: modelSelection.lastUsed is independent of the next request route;
       // tokenUsage is the complete durable-log projection, not a paged event window.
       // Borrow the existing session only. Never retain/activate it or scan its events.
       setIssue('')
       let selection,usage,offModel,offUsage,initialized=false
       function context(){
          const theme=hostTheme()
          const model=selection?.getSnapshot()?.lastUsed?.model
          const snapshot=usage?.getSnapshot()
          const keys=['uncachedInputTokens','outputTokens','cacheReadTokens','cacheWriteTokens']
          const buckets=snapshot&&keys.every(k=>Number.isSafeInteger(snapshot[k])&&snapshot[k]>=0)
            ?Object.fromEntries(keys.map(k=>[k,snapshot[k]])):null
          return {
             theme:theme==='light'||theme==='dark'?theme:null,
             taskflowSessionModel:typeof model==='string'?model.slice(0,160):null,
             taskflowTokenUsage:buckets,
          }
       }
       let lastContext=''
       const notify=()=>{
          if(!initialized||!same())return
          const value=context(),key=JSON.stringify(value)
          if(key===lastContext)return
          lastContext=key
          frame.current?.contentWindow?.postMessage({
             jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:value,
          },'*')
       }
       function bind(){
          if(!same())return
          const projections=ctx.get?.('sessions')?.binding(tid)?.session?.projections
          const nextSelection=projections?.faceOf('modelSelection')
          const nextUsage=projections?.faceOf('tokenUsage')
          if(nextSelection!==selection){
             offModel?.();selection=nextSelection;offModel=selection?.subscribe(notify)
          }
          if(nextUsage!==usage){
             offUsage?.();usage=nextUsage;offUsage=usage?.subscribe(notify)
          }
          notify()
       }
       const offTheme=ctx.on('theme/change',notify)
       // An already-bound generation may become available after this tab mounts.
       // retainInfo observes existence without retaining it or doing history I/O.
       const offBinding=ctx.get?.('sessions')?.retainInfo?.(tid)?.subscribe(bind)
       bind()
       const receive=async e=>{
          if(!same()||!frame.current?.contentWindow||e.source!==frame.current.contentWindow)return
          if(e.data?.method==='taskflow/appearance'){
             const next=e.data.params?.value
             if(['auto','dark','light'].includes(next)){
                appearance=next
                try{window.localStorage.setItem(prefKey,next)}catch{}
             }
             return
          }
          if(!e.data?.id)return
          const {id,method,params}=e.data
          try{
             let result={}
             if(method==='ui/initialize'){
                bind()
                initialized=true
                const value=context();lastContext=JSON.stringify(value)
                result={hostContext:value}
             }
             if(method==='tools/call'&&params?.name==='taskflow_panel')result={content:[{type:'text',text:JSON.stringify(await api(params.arguments))}]}
             if(same())e.source.postMessage({jsonrpc:'2.0',id,result},'*')
          }catch(err){if(same())e.source.postMessage({jsonrpc:'2.0',id,error:{message:err.message}},'*')}
       }
       window.addEventListener('message',receive)
       api(null).then(x=>{if (same() && frame.current) {setIssue('');const theme=hostTheme()
          const meta='<meta name="taskflow-dsh">'+(theme?'<meta name="taskflow-host-theme" content="'+theme+'">':'')+(appearance!=='auto'?'<meta name="taskflow-appearance" content="'+appearance+'">':'')
          frame.current.srcdoc=x.html.replace('<head>','<head>'+meta)}}).catch(err=>{if(same())setIssue(err.message)})
       return ()=>{listeners.delete(reopen);controller.abort();offTheme?.();offBinding?.();offModel?.();offUsage?.();window.removeEventListener('message',receive)}
     },[tid, attempt])
     return h(React.Fragment,null,
       issue && h('div', null, issue, h('button', { type: 'button', onClick: () => setAttempt(n => n + 1) }, '重新加载')),
       h('iframe',{key:tid,ref:frame,sandbox:'allow-scripts',title:'任务拓扑',style:{width:'100%',height:'100%',border:0}}))
   }
   ctx.effect(()=>ctx.sidebarRightTabs.register({id,kind:id,title:()=>'任务拓扑',guide:[{id,order:21,title:()=>'任务拓扑',description:()=>'当前会话的依赖、核验和交付',icon:()=>h('span',null,'◩')}]}),'Taskflow')
   for(const [name,component] of [['sidebar.right.pane.tab',App],['sidebar.right.pane.tab.title',()=>h('span',null,'任务拓扑')]]){
     ctx.effect(()=>ctx.slots.inject(name,()=>ctx.slots.register({name,key:id,inject:session=>({getSession:()=>session})},component)),'Taskflow '+name)
   }
 }
 return {inject:['slots','sidebarRight','sidebarRightTabs'],apply}
}})

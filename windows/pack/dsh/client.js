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
     return h(React.Fragment,null,issue,h('iframe',{ref:frame,sandbox:'allow-scripts',title:'任务拓扑',style:{width:'100%',height:'100%',border:0}}))
   }
   ctx.effect(()=>ctx.sidebarRightTabs.register({id,kind:id,title:()=>'任务拓扑',guide:[{id,order:21,title:()=>'任务拓扑',description:()=>'当前会话的依赖、核验和交付',icon:()=>h('span',null,'◩')}]}),'Taskflow')
   for(const [name,component] of [['sidebar.right.pane.tab',App],['sidebar.right.pane.tab.title',()=>h('span',null,'任务拓扑')]]){
     ctx.effect(()=>ctx.slots.inject(name,()=>ctx.slots.register({name,key:id,inject:session=>({getSession:()=>session})},component)),'Taskflow '+name)
   }
 }
 return {inject:['slots','sidebarRight','sidebarRightTabs'],apply}
}})

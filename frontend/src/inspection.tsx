import { useRef,useEffect } from 'react'
import { call,cmd,type State } from './bridge'
import { buildInspectionDoc } from './inspection-doc'
export function Inspection({s,refresh,warn}:{s:State,refresh:()=>void,warn:(x:string)=>void}) {
 const page=useRef<HTMLDivElement>(null),cleanup=useRef(()=>{})
 useEffect(()=>()=>cleanup.current(),[])
 const spec=s.plan.visible
 async function open(){
 try{
 const key=cmd(s),obj=await call('prepare_view',key)
 if(!page.current||document.hidden)return
 cleanup.current()
 const frame=document.createElement('iframe'),nonce=crypto.randomUUID()
 frame.title='候选交互核验';frame.setAttribute('sandbox','allow-scripts');frame.style='width:100%;height:280px;border:1px solid #7894'
 frame.srcdoc=buildInspectionDoc(obj.html,nonce,obj.spec.button,obj.spec.watch)

 const listener=async(e:MessageEvent)=>{
   if(e.source!==frame.contentWindow||e.data?.nonce!==nonce||document.hidden||!page.current)return
   try{
     await call('observe_view',{...key,token:obj.token,button:e.data.button,before:e.data.before,after:e.data.after})
     cleanup.current();refresh()
   }catch(err:any){warn(err.message)}
 }
 window.addEventListener('message',listener)
 cleanup.current=()=>window.removeEventListener('message',listener)
 page.current.replaceChildren(frame)
 }catch(e:any){warn(e.message)}
 }
 return <section><p>只打开已审阅的候选。点击「{spec.button}」，核对 {spec.watch} → {spec.expected}</p>
 <button onClick={open}>打开交互核验</button><div ref={page}/></section>
}

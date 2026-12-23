import { useRef,useEffect } from 'react'
import { call,cmd,type State } from './bridge'
// Keep the trusted input listener in the nested opaque-origin frame.
const probe="function innerProbe(nonce,button,watch){\n const send=parent.postMessage.bind(parent),read=()=>document.querySelector(watch)?.innerText?.trim()\n addEventListener('click',e=>{\n   const b=e.target.closest('button,[role=button]')\n   if(!e.isTrusted||document.hidden||!b||b.innerText.trim()!==button)return\n   const before=read()\n   if(before===undefined)return\n   setTimeout(()=>{if(!document.hidden)send({nonce,before,after:read(),button},'*')},300)\n },true)\n}"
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
 const args=JSON.stringify([nonce,obj.spec.button,obj.spec.watch]).replaceAll('<','\\u003c')
 frame.srcdoc='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; base-uri \'none\'; form-action \'none\'; style-src \'unsafe-inline\'; img-src data:; script-src \'unsafe-inline\'"><scr'+'ipt>('+probe+')(...'+args+');document.currentScript.remove()<\/script>'+obj.html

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

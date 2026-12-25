// Runs before candidate scripts in the nested opaque-origin frame.
export const probe = `function innerProbe(nonce,button,watch){
 "use strict"
 const send=parent.postMessage.bind(parent), delay=window.setTimeout.bind(window)
 const call=Function.prototype.call.bind(Function.prototype.call)
 const query=Document.prototype.querySelector, closest=Element.prototype.closest
 const trim=String.prototype.trim, listen=EventTarget.prototype.addEventListener
 const getter=(proto,key)=>Object.getOwnPropertyDescriptor(proto,key)?.get
 const getInnerText=getter(HTMLElement.prototype,'innerText')
 const getTextContent=getter(Node.prototype,'textContent')
 const getHidden=getter(Document.prototype,'hidden')
 const getTrusted=getter(Event.prototype,'isTrusted')
 const getTarget=getter(Event.prototype,'target')
 const getParent=getter(Node.prototype,'parentElement')
 const isInstance=Function.prototype[Symbol.hasInstance]
 const node=Node, element=Element, htmlElement=HTMLElement, doc=document
 const text=el=>{
   if(!el)return
   const get=getInnerText && call(isInstance,htmlElement,el) ? getInnerText : getTextContent
   const value=call(get,el)
   if(typeof value==='string')return call(trim,value)
 }
 const read=()=>text(call(query,doc,watch))
 call(listen,window,'click',e=>{
   // Browsers commonly expose isTrusted as an unforgeable own property.
   if(!(getTrusted ? call(getTrusted,e) : e.isTrusted) || call(getHidden,doc))return
   const raw=call(getTarget,e)
   if(!call(isInstance,node,raw))return
   const el=call(isInstance,element,raw) ? raw : call(getParent,raw)
   if(!el || text(call(closest,el,'button,[role=button]'))!==button)return
   const before=read()
   if(before===undefined)return
   delay(()=>{
     if(!call(getHidden,doc))send({nonce,before,after:read(),button},'*')
   },300)
 },true)
}`

export function buildInspectionDoc(html:string, nonce:string, button:string, watch:string):string {
 const leading=/^\s*(<!doctype\b[^>]*>)/i.exec(html)
 const args=JSON.stringify([nonce,button,watch]).replaceAll('<','\\u003c')
 const csp='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; base-uri \'none\'; form-action \'none\'; style-src \'unsafe-inline\'; img-src data:; script-src \'unsafe-inline\'">'
 const script='<scr'+'ipt>('+probe+')(...'+args+');document.currentScript.remove()<\/script>'
 return (leading?.[1] ?? '')+csp+script+html.slice(leading?.[0].length ?? 0)
}

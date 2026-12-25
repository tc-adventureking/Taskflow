import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {createContext,runInContext} from 'node:vm'

const code=readFileSync(new URL('../frontend/src/inspection-doc.ts',import.meta.url),'utf8')
const {buildInspectionDoc,probe}=await import('data:text/javascript;base64,'+Buffer.from(stripTypeScriptTypes(code)).toString('base64'))
const candidate='<html><head><script>candidate()</script></head></html>'
for(const [prefix,doctype] of [['',''],['','<!DOCTYPE html>'],['\uFEFF \n','<!DOCTYPE HTML>'],[' \t','<!doctype html>']]){
 const doc=buildInspectionDoc(prefix+doctype+candidate,'id','</script><script>evil()','#out')
 assert.ok(doc.startsWith(doctype+'<meta http-equiv="Content-Security-Policy"'))
 assert.ok(doc.slice(doc.indexOf('>',doctype.length)+1).startsWith('<script>('+probe+')'))
 assert.equal(doc.slice(doc.indexOf('</script>')+9),candidate)
 assert.ok(doc.includes('\\u003c/script>'))
}

for(const ownTrusted of [true,false]){
 const context=createContext({ownTrusted})
 const run=source=>runInContext(source,context)
 run(`
   let click, timer, hidden=false, messages=[]
   class EventTarget {
     addEventListener(type,fn,capture){
       if(this!==window || type!=='click' || !capture)throw Error('listener')
       click=fn
     }
   }
   class Node extends EventTarget {
     get parentElement(){return this.container}
     get textContent(){return this.value}
   }
   class Element extends Node {
     closest(selector){return selector==='button,[role=button]' && this===btn ? btn : null}
   }
   class HTMLElement extends Element {get innerText(){return this.value}}
   class Document extends Node {
     get hidden(){return hidden}
     querySelector(sel){return sel==='#out' ? watched : null}
   }
   class Event {
     get target(){return this.raw}
     get isTrusted(){return this.trusted}
     constructor(raw,trusted=true){
       this.raw=raw
       this.trusted=trusted
       if(ownTrusted)Object.defineProperty(this,'isTrusted',{value:trusted})
     }
   }
   if(ownTrusted)delete Event.prototype.isTrusted
   const window=globalThis, document=new Document(), parent={postMessage:m=>messages.push(m)}
   document.currentScript={remove(){}}
   window.setTimeout=(fn,ms)=>{if(ms!==300)throw Error('delay');timer=fn}
   const btn=new HTMLElement(), child=new Node()
   let watched=new HTMLElement()
   btn.value=' Go '
   child.container=btn
   watched.value=' before '
 `)
 const doc=buildInspectionDoc('','id','Go','#out')
 run(doc.split('<script>')[1].split('</script>')[0])
 run(`
   const trap=()=>{throw Error('patched API')}
   window.setTimeout=document.querySelector=Document.prototype.querySelector=trap
   Element.prototype.closest=String.prototype.trim=parent.postMessage=trap
   Object.defineProperty(watched,'innerText',{value:'SPOOFED'})
   Object.defineProperty(document,'hidden',{value:true})
   for(const [proto,key] of [[Event.prototype,'target'],[Event.prototype,'isTrusted'],
     [Node.prototype,'parentElement'],[Node.prototype,'textContent'],[HTMLElement.prototype,'innerText'],
     [Document.prototype,'hidden']])Object.defineProperty(proto,key,{get:trap})
   click(new Event(window))
   click(new Event(child,false))
   hidden=true
   click(new Event(btn))
   hidden=false
 `)
 assert.equal(run('timer'),undefined)
 run('click(new Event(child))')
 assert.equal(run('messages.length'),0)
 run("watched.value=' after ';timer()")
 assert.deepEqual(JSON.parse(run('JSON.stringify(messages)')),[{nonce:'id',button:'Go',before:'before',after:'after'}])
 run("watched=new Element();watched.value='svg';click(new Event(btn));timer()")
 assert.equal(run('messages[1].before'),'svg')
 run('click(new Event(btn));hidden=true;timer()')
 assert.equal(run('messages.length'),2)
}
console.log('Inspection P0 passed')

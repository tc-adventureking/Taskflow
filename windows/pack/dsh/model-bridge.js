import {createServer} from 'node:http'
import {randomBytes,randomUUID} from 'node:crypto'
import {once} from 'node:events'

export async function discover(llm) {
 const routes=new Map()
 const groups=await Promise.allSettled(llm.listProviders().map(async ({id:provider})=>{
   const models=await llm.listModels(provider)
   return models.filter(m=>m.available!==false && m.supportsTools!==false && m.capabilities?.tools!==false)
     .map(m=>({provider,model:m.id}))
 }))
 for(const group of groups) if(group.status==='fulfilled') for(const route of group.value){
   const {provider,model}=route
   if(!provider||!model)continue
   const key=encodeURIComponent(provider)+'/'+model
   if(key.length<=256 && !/[\x00-\x1f]/.test(key) && key.trim()===key)routes.set(key,route)
 }
 return routes
}

async function generate(llm,route,sessionId,body,signal){
 const [system,...history]=body.messages
 const messages=history.map(m=>{
   if(m.role==='assistant'){
     if(!m.dsh)throw Error('missing replay')
     return m.dsh
   }
   const content=[{type:'text',text:m.content}]
   if(m.role==='tool')return {role:'tool',toolCallId:m.tool_call_id,content}
   if(m.role!=='user')throw Error('invalid role')
   return {role:'user',content}
 })
 const tools=body.tools.map(t=>({description:t.function.name,...t.function}))
 const options={...route,system:system.content,messages,tools,signal,sessionId,purpose:'agent'}
 const content=[],calls=[]
 let usage,finish
 for await(const event of llm.stream(options)){
   if(finish)throw Error('invalid stream')
   if(event.type==='block-end')content[event.index]=event.block
   if(event.type==='usage')usage=event.usage
   if(event.type==='finish')finish=event
 }
 if(!finish || !['stop','tool-call','tool-calls','tool-use'].includes(finish.reason.kind))throw Error('incomplete stream')
 let text=''
 for(const block of content){
   if(block.type==='text')text+=block.text
   if(block.type==='tool-call'){
     if(!tools.some(t=>t.name===block.name))throw Error('unknown tool')
     calls.push({type:'function',id:block.id,function:{name:block.name,arguments:typeof block.arguments==='string'?block.arguments:JSON.stringify(block.arguments)}})
   }
 }
 if(!calls.length && !text)throw Error('empty response')
 const source={kind:'model',...route,replayState:finish.replayState}
 const message={role:'assistant',content:text,tool_calls:calls,dsh:{role:'assistant',source,content}}
 return {model:body.model,choices:[{message,finish_reason:calls.length?'tool_calls':'stop'}],
   usage:usage&&{prompt_tokens:usage.inputTokens,completion_tokens:usage.outputTokens}}
}


// Each allocation owns one new top-level DSH Agent. Only the Taskflow
// sandbox executes tools. Never enqueue an additional autonomous prompt.
export async function createBridge(llm,agents,workspace){
 if(!agents?.create)return
 const routes=await discover(llm)
 if(!routes.size)return
 const key=randomBytes(32).toString('hex')
 const active=new Map()
 let stopped=false
 async function release(slot,ok=false){
   if(!active.delete(slot.id))return
   clearTimeout(slot.timer)
   slot.abort.abort()
   try{
     slot.session.append('turn/end',{turn:1,reason:{kind:ok?'completed':'blocked'}})
     await slot.handle.agent.ctx.sessions.flush(slot.session)
   }finally{await slot.handle.dispose()}
 }
 function expire(slot){
   slot.timer=setTimeout(()=>release(slot).catch(()=>{}),90000)
   slot.timer.unref()
 }
 async function open(body,route,signal){
   const id=randomUUID()
   const handle=await agents.create({
     sessionId:id,meta:{cwd:workspace},agentOptions:{...route},signal,
     setup:async (_,agent)=>{
       agent.session.append('model/selection',{...route})
       agent.session.append('session/title',{title:('Taskflow · '+body.node+' · '+id.slice(0,8)).slice(0,100),messageSeqs:[],source:{kind:'user'}})
     }
   })
   const session=handle.agent.session
   try{
     if(stopped||signal.aborted||session.id!==id||session.header.parentSession!=null||session.header.isSeeded)throw Error('independent session unavailable')
     session.append('turn/start',{turn:1})
     session.append('user/message',{id:randomUUID(),role:'user',source:{kind:'user'},content:[{type:'text',text:body.task}]},{surfaceOp:'append'})
     await handle.agent.ctx.sessions.flush(session)
     if(stopped||signal.aborted)throw Error('closed')
     const slot={id,handle,session,route,step:0,abort:new AbortController()}
     active.set(id,slot)
     expire(slot)
     return id
   }catch(e){await handle.dispose();throw e}
 }
 const server=createServer(async(req,res)=>{
   const fail=status=>{res.writeHead(status);res.end('{}')}
   if(req.method!=='POST'||req.url!=='/worker'||req.headers.authorization!=='Bearer '+key)return fail(403)
   const abort=new AbortController()
   res.once('close',()=>{if(!res.writableFinished)abort.abort()})
   try{
     const chunks=[]
     let size=0
     for await(const chunk of req){
       if((size+=chunk.length)>8000000)return fail(413)
       chunks.push(chunk)
     }
     const body=JSON.parse(Buffer.concat(chunks))
     const route=routes.get(body.model)
     if(!route||body.reasoning_effort||stopped)return fail(400)
     if(body.op==='open'){
       if(typeof body.task!=='string'||typeof body.node!=='string')return fail(400)
       const threadId=await open(body,route,abort.signal)
       return res.end(JSON.stringify({threadId}))
     }
     const slot=active.get(body.threadId)
     if(!slot||slot.route!==route)return fail(409)
     if(body.op==='close'){
       await release(slot,body.ok===true)
       return res.end('{}')
     }
     if(slot.busy||slot.step>=24||body.step!==slot.step+1)return fail(409)
     clearTimeout(slot.timer)
     slot.busy=true
     const step=++slot.step
     try{
       const signal=AbortSignal.any([abort.signal,slot.abort.signal,AbortSignal.timeout(65000)])
       const result=await generate(llm,route,slot.id,body,signal)
       signal.throwIfAborted()
       const msg=result.choices[0].message
       // Persist a readable transcript without file snapshots, tool arguments or hidden reasoning.
       const text=msg.content||msg.tool_calls.map(c=>c.function.name==='finish'?JSON.parse(c.function.arguments).summary:'['+c.function.name+']').join('\n')
       const message={id:randomUUID(),role:'assistant',source:{kind:'model',...route},content:[{type:'text',text:String(text)}]}
       slot.session.append('step/start',{turn:1,step})
       try{
         slot.session.append('assistant/message',{turn:1,step,message,stream:[],...(result.usage?{usage:{inputTokens:result.usage.prompt_tokens,outputTokens:result.usage.completion_tokens}}:{})},{surfaceOp:'append'})
       }finally{slot.session.append('step/end',{turn:1,step})}
       res.end(JSON.stringify(result))
     }finally{
       slot.busy=false
       if(active.has(slot.id))expire(slot)
     }
   }catch{if(!res.destroyed)fail(502)}
 })
 server.listen(0,'127.0.0.1')
 await once(server,'listening')
 server.unref()
 const models=[...routes.keys()]
 async function withReviewer(key,signal,read){
   const route=routes.get(key)
   if(!route||stopped)throw Error('review model unavailable')
   const id=await open({node:'审查',task:'独立审查任务计划，禁止执行计划或调用工具。'},route,signal)
   const slot=active.get(id)
   let ok=false
   try{
     const reply=await read(id)
     signal.throwIfAborted()
     ok=['approve','reject'].includes(reply?.decision)
     if(ok){
       const message={id:randomUUID(),role:'assistant',source:{kind:'model',...route},content:[{type:'text',text:reply.decision}]}
       slot.session.append('step/start',{turn:1,step:1})
       try{slot.session.append('assistant/message',{turn:1,step:1,message,stream:[]},{surfaceOp:'append'})}
       finally{slot.session.append('step/end',{turn:1,step:1})}
     }
     return {...reply,reviewSession:id}
   }finally{await release(slot,ok)}
 }
 return {models,withReviewer,close(){
   stopped=true
   server.close();server.closeAllConnections()
   return Promise.allSettled([...active.values()].map(s=>release(s)))
 },env:{
   TF_DSH_SESSION:'1',TF_AGENT_ENDPOINT:'http://127.0.0.1:'+server.address().port+'/worker',
   TF_AGENT_API_KEY:key,TF_ENABLE_AGENT_WORKER:'1',
   TF_AGENT_MODELS:JSON.stringify(models.map(model=>({model,efforts:[]})))
 }}
}

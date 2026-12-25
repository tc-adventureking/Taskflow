import {createBridge} from '../windows/pack/dsh/model-bridge.js'
import assert from 'node:assert/strict'
import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
const seen=[]
const llm={
 listProviders:()=>['a','b','offline'].map(id=>({id})),
 async listModels(id){if(id==='offline')throw Error();return [{id:'same'},{id:'no-tools',supportsTools:false}]},
 async *stream(o){
   seen.push([o.provider,o.model])
   assert.ok(o.sessionId)
   if(!created.has(o.sessionId))created.set(o.sessionId,{calls:[]})
   created.get(o.sessionId).calls.push(o.provider)
   const second=o.messages.length>1
   if(second){
     assert.equal(o.messages[1].source.replayState.token,'signature')
     assert.equal(o.messages[2].toolCallId,'x')
   }
   yield {type:'block-end',index:0,block:{type:'tool-call',id:'x',name:second?'finish':'list_files',arguments:second?'{"summary":"done"}':'{}'}}
   yield {type:'usage',usage:{inputTokens:10,outputTokens:5}}
   yield {type:'finish',reason:{kind:'tool-calls'},replayState:{token:'signature'}}
 }
}
const created=new Map()
let registered=0
const agents={create(){registered++;throw Error('desktop chat must stay silent')}}
const b=await createBridge(llm,agents,'project')
try{
 assert.deepEqual(b.models,['a/same','b/same'])
 const url=b.env.TF_AGENT_ENDPOINT
 assert.equal((await fetch(url,{method:'POST'})).status,403)
 assert.equal((await fetch(url,{method:'POST',headers:{authorization:'Bearer '+b.env.TF_AGENT_API_KEY},body:'{"model":"bad"}'})).status,400)
 await promisify(execFile)('python.exe',['-B','-c',`
import sys,threading,tempfile,pathlib
sys.path.insert(0,'p1/codex/plugins/taskflow/src')
import agent_worker
with tempfile.TemporaryDirectory() as temp:
 root=pathlib.Path(temp)/'root'
 root.mkdir()
 from concurrent.futures import ThreadPoolExecutor
 def run(i):
  model=['b/same','a/same','b/same'][i]
  n=dict(id='node'+str(i%2),model=model,task='test',files=[],provider='agent')
  updates=[]
  r=agent_worker.run_agent_task(root,root.parent/'data','run','try'+str(i),n,{}, {},threading.Event(),on_update=updates.append)
  assert r.get('message')=='done' and updates[0]['threadId']==r['threadId'],r
  return r['threadId']
 with ThreadPoolExecutor(2) as pool:
  ids=list(pool.map(run,[0,1]))
 ids.append(run(2))
 assert len(set(ids))==3
`],{env:{...process.env,...b.env}})
 assert.equal(created.size,3)
 assert.deepEqual([...created.values()].map(s=>s.calls.join('')).sort(),['aa','bb','bb'])
 const post=async data=>fetch(url,{method:'POST',headers:{authorization:'Bearer '+b.env.TF_AGENT_API_KEY},body:JSON.stringify(data)})
 const {threadId}=await (await post({model:'a/same',op:'open',node:'x',task:'cancel'})).json()
 assert.equal((await post({model:'b/same',threadId,step:1})).status,409)
 assert.equal((await post({model:'a/same',threadId,op:'close',ok:false})).status,200)
 assert.equal((await post({model:'a/same',threadId,step:1})).status,409)
 assert.ok(!created.has(threadId))
 const review=await b.withReviewer('a/same',new AbortController().signal,async id=>({decision:'approve'}))
 assert.ok(review.reviewSession&&!created.has(review.reviewSession))
 assert.equal(registered,0)
 console.log('Silent independent DSH sessions: concurrency, retry, replay, cancellation, isolation OK')
}finally{b.close()}

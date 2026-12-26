/** Browser regression against the built board and actual DSH client adapter.
 * Run after frontend npm ci + build + inline: CHROMIUM=/usr/bin/chromium node tests/appearance27.mjs
 * Hosts and tasks are fixtures. No credentials, model requests, or task mutations.
 */
import assert from 'node:assert/strict'
import http from 'node:http'
import {readFileSync} from 'node:fs'
import {createRequire,stripTypeScriptTypes} from 'node:module'
import {dirname} from 'node:path'

const require=createRequire(new URL('../frontend/package.json',import.meta.url))
const {chromium}=require('playwright-core')
const {build}=require('esbuild')
const read=(path)=>readFileSync(new URL(path,import.meta.url),'utf8')
const {arrange}=await import('data:text/javascript;base64,'+Buffer.from(
  stripTypeScriptTypes(read('../frontend/src/topology.ts'))).toString('base64'))
const board=read('../p1/codex/plugins/taskflow/src/board.html')
const client=read('../windows/pack/dsh/client.js')
const nodes=[
  {id:'source_audit_with_an_extremely_long_internal_identifier', title:'核对导入数据', kind:'verify', who:'manager'},
  {id:'extract_invoices', title:'提取单据数据', kind:'research', who:'manager'},
  {id:'check_inventory', title:'核对库存记录', kind:'research', who:'manager'},
  {id:'format_summary', title:'整理差异报表', kind:'research', who:'worker', provider:'chat', model:'gpt-plan'},
  {id:'merge_records', title:'汇总核验结果', kind:'integrate', who:'worker', action:[]},
  {id:'deliver_report', title:'生成报告', kind:'verify', who:'manager'},
].map(n=>({...n,task:'fixture',needs:[]}))
nodes[4].needs=nodes.slice(0,4).map(n=>n.id)
nodes[5].needs=[nodes[4].id]
const state={id:'fixture',v:1,phase:'running',plan:{name:'库存核对演示',nodes,limit:4},
  done:{},refresh:{},awaiting:{},attempts:[{id:'a1',node:nodes[3].id,v:1,model:'gpt-6.2-sol',provider:'chat',effort:'high'}],
  running:[nodes[3].id],
  usage:[{key:'m1',role:'manager',input:1000,cached:700,output:200,credits:1},
    {key:'a1',attempt:'a1',role:'node',input:4000,cached:1000,output:500,credits:2,final:true},
    {key:'r1',role:'route',input:33,cached:null,output:null,credits:null}],
  events:[],mail:[],decision:{},
  meter:{reported:{input:5033,cached:1700,output:700,credits:3},
    byRole:{manager:{input:1000,cached:700,output:200,credits:1},node:{input:4000,cached:1000,output:500,credits:2},
      route:{input:33,cached:null,output:null,credits:null}},
    missing:['pending-worker'],unknownCredits:['r1']},progress:[0,6]}
const stateB={...state,id:'other-fixture',plan:{...state.plan,name:'另一会话示例'},
  usage:[],meter:{reported:{},byRole:{node:{input:null,output:null,credits:null}},missing:['a1']}}
const oldView={x:-5000,y:4000,z:1.1,scroll:0,selected:nodes[0].id,expanded:[false,false,false,false],
  xy:Object.fromEntries([...arrange(nodes,false,()=>false)].map(([id,{x,y}])=>[id,[x,y]]))}
function result(op,id) {
  const active=id==='other-session'?stateB:state
  if(op==='history')return [{id:active.id,v:active.v,phase:active.phase,name:active.plan.name}]
  if(op==='status')return active
  if(op==='view_load')return {sequence:0,position:oldView}
  if(op==='view_save')return {sequence:1}
  throw Error('Unexpected mutation: '+op)
}
const dshStub=(await build({stdin:{contents:`
import React from 'react'
import {createRoot} from 'react-dom/client'
let theme='light',tid='test-session',next={model:'gpt-never-used'}
const slots=new Map(),themeListeners=new Set()
function observable(value){
 const listeners=new Set()
 return {getSnapshot:()=>value,subscribe(fn){listeners.add(fn);return ()=>listeners.delete(fn)},set(v){value=v;listeners.forEach(fn=>fn())},count:()=>listeners.size}
}
const durable={uncachedInputTokens:50000,outputTokens:4100,cacheReadTokens:22000,cacheWriteTokens:3000}
const makeSession=(model,buckets,isBound)=>({
 bound:isBound,retains:observable(1),selection:observable({lastUsed:model?{model}:null,next}),usage:observable(buckets),
})
const sessions=new Map([['test-session',makeSession('deepseek-v4-pro',durable,true)],['other-session',makeSession(null,null,false)]])
window.tailReads=0
const services={
 theme:{getTheme:()=>({active:{colorScheme:theme}})},
 sessions:{
  binding(id){const s=sessions.get(id);return s?.bound?{eventSource:{getSnapshot(){window.tailReads++;return {entries:[{type:'event',event:{type:'assistant/message',data:{usage:{inputTokens:1,outputTokens:1}}}}]}}},
   session:{projections:{faceOf:key=>key==='modelSelection'?s.selection:key==='tokenUsage'?s.usage:undefined}}}:undefined},
  retainInfo:id=>sessions.get(id)?.retains,
  retain(){throw Error('unexpected retain: telemetry must borrow only')},
 }
}
window.setTheme=value=>{theme=value;themeListeners.forEach(fn=>fn())}
window.setModel=(value,id=tid)=>sessions.get(id).selection.set({lastUsed:value?{model:value}:null,next})
window.setNextModel=value=>{next={model:value};const s=sessions.get(tid);s.selection.set({...s.selection.getSnapshot(),next})}
window.setUsage=(value,id=tid)=>sessions.get(id).usage.set(value)
window.setBound=value=>{const s=sessions.get(tid);s.bound=value;s.retains.set(value?1:0)}
window.subscribers=id=>{const s=sessions.get(id);return s.selection.count()+s.usage.count()+s.retains.count()}
let root,App
function render(){root.render(React.createElement(App,{getSession:()=>tid}))}
window.switchSession=id=>{tid=id;render()}
const ctx={
  get:name=>services[name],
  on(name,fn){if(name!=='theme/change')throw Error(name);themeListeners.add(fn);return ()=>themeListeners.delete(fn)},
  effect:fn=>fn(),
  sidebarRightTabs:{register(){}},
  sidebarRight:{commandTarget:()=>({sessionId:tid})},
  slots:{inject:(name,fn)=>fn(),register({name},component){slots.set(name,component)}},
}
window.__ModuleLoader__={load({factory}){factory(name=>{if(name==='react')return React;throw Error(name)}).apply(ctx)
  root=createRoot(document.getElementById('host'));App=slots.get('sidebar.right.pane.tab');render()
}}
`,resolveDir:dirname(require.resolve('react/package.json'))},bundle:true,write:false,platform:'browser'})).outputFiles[0].text
const codexStub=`
const f=document.createElement('iframe')
f.title='任务拓扑';f.sandbox='allow-scripts'
document.querySelector('#host').append(f)
window.setTheme=theme=>f.contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:{theme}},'*')
window.addEventListener('message',async({source,data})=>{
 if(source!==f.contentWindow||!data?.id)return
 let result={}
 if(data.method==='ui/initialize')result={hostContext:{theme:'dark',taskflowSessionModel:'must-not-be-used',taskflowTokenUsage:{uncachedInputTokens:1,outputTokens:2,cacheReadTokens:3,cacheWriteTokens:4}}}
 if(data.method==='tools/call'){
   const resp=await fetch('/mock',{method:'POST',body:JSON.stringify(data.params.arguments)})
   result={content:[{type:'text',text:await resp.text()}]}
 }
 source.postMessage({jsonrpc:'2.0',id:data.id,result},'*')
})
fetch('/board').then(r=>r.text()).then(html=>{f.srcdoc=html})
`
const hostHtml=kind=>`<!doctype html><meta charset=utf-8><style>body{margin:0}#host{width:819px;height:920px}iframe{border:0;width:100%;height:100%}</style><div id="host"></div><script src="/${kind}-stub"></script>${kind==='dsh'?'<script src="/client"></script>':''}`
const saves=[]
const errors=[]
const server=http.createServer(async(req,res)=>{
  try {
    const assets={
      '/dsh':['text/html',hostHtml('dsh')], '/codex':['text/html',hostHtml('codex')],
      '/dsh-stub':['text/javascript',dshStub], '/codex-stub':['text/javascript',codexStub],
      '/client':['text/javascript',client], '/board':['text/html',board],
    }
    if(assets[req.url]){const [type,body]=assets[req.url];res.setHeader('Content-Type',type+'; charset=utf-8');return res.end(body)}
    if(req.url==='/taskflow-local/board'||req.url==='/mock'){
      let body='';for await(const c of req)body+=c
      const x=JSON.parse(body)
      const query=req.url==='/mock'?x:x.query
      if(req.url!=='/mock'){assert.ok(['test-session','other-session'].includes(x.id));assert.equal(req.headers['x-tf'],'sidebar')}
      if(query?.op==='view_save')saves.push(query.position)
      res.setHeader('Content-Type','application/json; charset=utf-8')
      return res.end(JSON.stringify(query===null?{html:board}:result(query.op,x.id)))
    }
    res.statusCode=404;res.end()
  }catch(e){errors.push(e.message);res.statusCode=500;res.end(JSON.stringify({error:e.message}))}
})
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
let browser
try {
  browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',args:['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking']})
  const page=await browser.newPage({viewport:{width:1440,height:960},colorScheme:'dark',deviceScaleFactor:Number(process.env.TASKFLOW_TEST_DPR||1)})
  page.on('pageerror',e=>errors.push(e.message))
  const url=kind=>'http://127.0.0.1:'+server.address().port+'/'+kind
  await page.goto(url('dsh'))
  const frame=page.frameLocator('iframe[title="任务拓扑"]')
  const card=id=>frame.locator('[data-node="'+id+'"]')
  await card(nodes[0].id).waitFor()
  async function theme(name) {
    await frame.locator('html[data-taskflow-theme="'+name+'"]').waitFor()
    assert.equal(await frame.locator('body').evaluate(el=>getComputedStyle(el).backgroundColor),
      name==='dark'?'rgb(16, 22, 32)':'rgb(244, 246, 250)')
  }
  async function graph(width,orientation) {
    await page.locator('#host').evaluate((el,w)=>{el.style.width=w+'px'},width)
    // Some Windows Chrome builds scale a sandboxed frame twice at emulated DPR 2.
    // Set the frame's actual CSS viewport before checking the layout breakpoint.
    const viewport=frame.locator('body')
    await viewport.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))))
    const measured=await viewport.evaluate(()=>innerWidth)
    if(Math.abs(measured-width)>1)await page.locator('#host').evaluate((el,w)=>{el.style.width=w+'px'},Math.round(width*width/measured))
    const pane=frame.locator('.board[data-layout="'+orientation+'"]')
    await pane.waitFor()
    assert.ok(Math.abs((await viewport.evaluate(()=>innerWidth))-width)<=1,'unexpected iframe viewport')
    const h=await pane.elementHandle()
    const fh=await h.ownerFrame()
    await fh.waitForFunction(()=>{
      const b=document.querySelector('.board').getBoundingClientRect()
      const cards=Array.from(document.querySelectorAll('[data-node]'))
      return cards.length===6 && cards.every(el=>{
        const r=el.getBoundingClientRect()
        return r.width>0&&r.x>=b.x-3&&r.y>=b.y-3&&r.right<=b.right+3&&r.bottom<=b.bottom+3
      })
    },null,{timeout:5000}).catch(async e=>{
      const geom=await pane.evaluate(el=>({width:el.clientWidth,board:el.getBoundingClientRect().toJSON(),
        cards:Array.from(el.querySelectorAll('[data-node]')).map(x=>x.getBoundingClientRect().toJSON())}))
      throw Error('Unfitted '+width+' '+orientation+' '+JSON.stringify(geom),{cause:e})
    })
    const actual=await pane.evaluate(el=>{
      const ns=Array.from(el.querySelectorAll('[data-node]')).map(e=>e.getBoundingClientRect())
      return {firstX:ns[0].x,firstY:ns[0].y,lastX:ns.at(-1).x,lastY:ns.at(-1).y}
    })
    assert.ok(orientation==='vertical'?actual.firstY+10<actual.lastY:actual.firstX+10<actual.lastX,JSON.stringify(actual))
    assert.equal(await pane.locator('path[data-from][d]:not([d=""])').count(),5)
    console.log('fit',width,orientation)
  }
  const showUsage=async()=>{await frame.locator('.budget-total').click();await frame.locator('.usage-dialog[open]').waitFor()}
  const closeUsage=async()=>frame.locator('.usage-dialog').getByRole('button',{name:'关闭'}).click()
  const waitText=async(sel,re)=>{
    await frame.locator(sel).filter({hasText:re}).first().waitFor()
  }
  async function checkLedger(){
    await waitText('[data-role=aggregate]',/5,733 Tokens/)
    await waitText('[data-role=node]',/4,500 Tokens/)
    await waitText('[data-role=manager]',/1,200 Tokens/)
    await waitText('[data-role=route]',/部分上报/)
    await waitText('[data-role=route]',/输入 33/)
    await waitText('[data-role=route]',/输出 未上报/)
    await waitText('.usage-workers',/尚缺 1 个节点尝试/)
    assert.match(await frame.locator('[data-role=node]').innerText(),/缓存读 1,000/)
  }
  async function nativeTotal(n){
    await frame.locator('.usage-dialog [data-total="'+n+'"]').waitFor()
  }
  await theme('light') // Explicit DSH light beats OS-dark.
  await graph(819,'vertical')
  const bank=card(nodes[0].id)
  assert.equal(await bank.locator('.member-name b').innerText(),'核对导入数据')
  assert.equal(await bank.locator('.member-name small').innerText(),'核验 · 主会话')
  assert.equal(await bank.locator('.member-name small').evaluate(el=>el.scrollWidth<=el.clientWidth+1),true)
  assert.equal(await bank.locator('em').count(),0)
  assert.equal(await bank.locator('.face').getAttribute('data-family'),'deepseek')
  assert.equal(await bank.locator('.node-identity').innerText(),'主会话最近使用 · deepseek-v4-pro')
  assert.equal(await frame.locator('.stack .face[data-lane=host]').count(),1)
  assert.equal(await card(nodes[3].id).locator('.node-identity').innerText(),'节点路由 · gpt-6.2-sol · high')
  assert.equal(await card(nodes[4].id).locator('.face').getAttribute('data-lane'),'local')
  await page.evaluate(()=>setNextModel('gpt-never-used'))
  assert.match(await bank.locator('.node-identity').innerText(),/deepseek-v4-pro/)
  await showUsage()
  await nativeTotal(79100)
  await checkLedger()
  assert.equal(await page.evaluate(()=>tailReads),0)
  assert.match(await frame.locator('[data-bucket=cached]').innerText(),/29.3%/)
  assert.match(await frame.locator('[data-bucket=written]').innerText(),/3,000/)
  await page.evaluate(()=>setUsage({uncachedInputTokens:60000,outputTokens:5000,cacheReadTokens:32000,cacheWriteTokens:2000}))
  await nativeTotal(99000)
  await checkLedger()
  await closeUsage()
  // Reopen: the complete durable projection remains 79,100 even with only a 2-token tail.
  await page.reload()
  await card(nodes[0].id).waitFor()
  await showUsage()
  await nativeTotal(79100)
  await checkLedger()
  await closeUsage()
  // Switching to a different session destroys the old iframe and subscribes only to the new binding.
  await page.evaluate(()=>switchSession('other-session'))
  await frame.getByRole('heading',{name:'另一会话示例'}).waitFor()
  await showUsage()
  await waitText('[data-usage-scope=dsh]',/用量暂未知/)
  await waitText('[data-role=node]',/未上报/)
  await page.evaluate(()=>setUsage({uncachedInputTokens:9,outputTokens:11,cacheReadTokens:8,cacheWriteTokens:7},'test-session'))
  assert.equal(await page.evaluate(()=>subscribers('test-session')),0)
  assert.equal(await frame.locator('[data-total]').count(),0)
  await page.evaluate(()=>{setBound(true);setUsage({uncachedInputTokens:70,outputTokens:5,cacheReadTokens:20,cacheWriteTokens:5})})
  await nativeTotal(100)
  assert.match(await bank.locator('.node-identity').innerText(),/模型未上报/)
  await page.evaluate(()=>setUsage({uncachedInputTokens:70,outputTokens:5,cacheReadTokens:20}))
  await waitText('[data-usage-scope=dsh]',/用量暂未知/)
  await closeUsage()
  // Rebind the original session: its own changed projection is visible, never the other session's.
  await page.evaluate(()=>switchSession('test-session'))
  await frame.getByRole('heading',{name:'库存核对演示'}).waitFor()
  await showUsage()
  await nativeTotal(35)
  assert.equal(await page.evaluate(()=>subscribers('other-session')),0)
  await page.evaluate(()=>setUsage({uncachedInputTokens:50000,outputTokens:4100,cacheReadTokens:22000,cacheWriteTokens:3000}))
  await nativeTotal(79100)
  await closeUsage()
  await page.evaluate(()=>{setTheme('dark');setModel('gpt-test')})
  await theme('dark')
  await bank.locator('.face[data-family=gpt]').waitFor()
  await showUsage()
  assert.equal(await frame.locator('.usage-hero').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(24, 34, 49)')
  await closeUsage()
  await page.evaluate(()=>setModel('fixture-unknown-provider-model'))
  await bank.locator('.face[data-family=neutral][data-lane=host]').waitFor()
  assert.match(await bank.locator('.node-identity').innerText(),/fixture-unknown-provider-model/)
  await page.evaluate(()=>setModel(null))
  await bank.locator('.face[data-family=neutral][data-lane=host]').waitFor()
  assert.match(await bank.locator('.node-identity').innerText(),/模型未上报/)
  await frame.getByRole('button',{name:'主题：跟随宿主；点击切换'}).click()
  await theme('light')
  await frame.getByRole('button',{name:'主题：浅色；点击切换'}).click()
  await theme('dark')
  await page.evaluate(()=>setTheme('light'))
  await theme('dark') // Override should remain in place.
  await frame.getByRole('button',{name:'主题：深色；点击切换'}).click()
  await theme('light')
  await graph(1250,'horizontal')
  await graph(520,'vertical')
  await graph(1250,'horizontal')
  await graph(360,'vertical')
  await showUsage()
  assert.equal(await frame.locator('.usage-dialog').evaluate(el=>el.scrollWidth<=el.clientWidth+2),true)
  await closeUsage()
  assert.equal(await bank.locator('.cb b').innerText(),'就绪')
  assert.match(await bank.getAttribute('class'),/selected/)
  await frame.getByTitle('适配画布').click()
  await page.waitForTimeout(350)
  assert.ok(saves.length)
  assert.ok(saves.every(view=>!Object.hasOwn(view,'canvas')&&Object.keys(view.xy).length===6))
  if(process.env.TASKFLOW_USAGE_SCREENSHOT){
    await page.locator('#host').evaluate(el=>{el.style.width='819px';el.style.height='1280px'})
    await page.setViewportSize({width:1440,height:1340})
    await page.evaluate(()=>setModel('deepseek-v4-pro'))
    await showUsage()
    await nativeTotal(79100)
    await page.locator('#host').screenshot({path:process.env.TASKFLOW_USAGE_SCREENSHOT})
    await closeUsage()
  }
  await page.goto(url('codex'))
  await card(nodes[0].id).waitFor()
  await theme('dark')
  await showUsage()
  await waitText('[data-usage-scope=codex]',/未获得 Codex 原生会话用量/)
  assert.equal(await frame.locator('[data-total]').count(),0)
  await checkLedger()
  await closeUsage()
  assert.match(await card(nodes[0].id).locator('.node-identity').innerText(),/模型未上报/)
  assert.equal(await card(nodes[3].id).locator('.face').getAttribute('data-family'),'gpt')
  await graph(1000,'horizontal')
  await graph(819,'vertical')
  await page.evaluate(()=>setTheme('light'))
  await theme('light')
  assert.deepEqual(errors,[])
  console.log('Both host adapters passed live/overridden themes, six-node responsive fit, complete-projection usage, role partitions, session switch/reopen and missing identity/usage checks.')
} finally {
  await browser?.close()
  await new Promise(resolve=>server.close(resolve))
}

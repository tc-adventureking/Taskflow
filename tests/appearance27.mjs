/** Browser regression against the built board and actual DSH client adapter.
 * Run after frontend npm ci + build + inline: CHROMIUM=/usr/bin/chromium node tests/appearance27.mjs
 * Hosts and tasks are fixtures. No credentials, model requests, or task mutations.
 */
import assert from 'node:assert/strict'
import http from 'node:http'
import {readFileSync} from 'node:fs'
import {createRequire,stripTypeScriptTypes} from 'node:module'
import {fileURLToPath} from 'node:url'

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
  done:{},refresh:{},awaiting:{},attempts:[{id:'a1',node:nodes[3].id,v:1,model:'gpt-observed',provider:'chat',effort:'high'}],
  running:[nodes[3].id],usage:[],events:[],mail:[],decision:{},meter:{reported:{}},progress:[0,6]}
const oldView={x:-5000,y:4000,z:1.1,scroll:0,selected:nodes[0].id,expanded:[false,false,false,false],
  xy:Object.fromEntries([...arrange(nodes,false,()=>false)].map(([id,{x,y}])=>[id,[x,y]]))}
function result(op) {
  if(op==='history')return [{id:state.id,v:state.v,phase:state.phase,name:state.plan.name}]
  if(op==='status')return state
  if(op==='view_load')return {sequence:0,position:oldView}
  if(op==='view_save')return {sequence:1}
  throw Error('Unexpected mutation: '+op)
}
const dshStub=(await build({stdin:{contents:`
import React from 'react'
import {createRoot} from 'react-dom/client'
let theme='light',lastUsed={model:'deepseek-v4-pro'}
const slots=new Map(), themeListeners=new Set(), modelListeners=new Set()
const selection={getSnapshot:()=>({lastUsed}),subscribe(fn){modelListeners.add(fn);return ()=>modelListeners.delete(fn)}}
const services={
  theme:{getTheme:()=>({active:{colorScheme:theme}})},
  sessions:{binding:id=>id==='test-session'?{session:{projections:{faceOf:key=>key==='modelSelection'?selection:null}}}:undefined}
}
window.setTheme=value=>{theme=value;themeListeners.forEach(fn=>fn())}
window.setModel=value=>{lastUsed=value?{model:value}:null;modelListeners.forEach(fn=>fn())}
const ctx={
  get:name=>services[name],
  on(name,fn){if(name!=='theme/change')throw Error(name);themeListeners.add(fn);return ()=>themeListeners.delete(fn)},
  effect:fn=>fn(),
  sidebarRightTabs:{register(){}},
  sidebarRight:{commandTarget:()=>({sessionId:'test-session'})},
  slots:{inject:(name,fn)=>fn(),register({name},component){slots.set(name,component)}},
}
window.__ModuleLoader__={load({factory}){factory(name=>{if(name==='react')return React;throw Error(name)}).apply(ctx)
  createRoot(document.getElementById('host')).render(React.createElement(slots.get('sidebar.right.pane.tab'),{getSession:()=>'test-session'}))
}}
`,resolveDir:fileURLToPath(new URL('../frontend/',import.meta.url))},bundle:true,write:false,platform:'browser'})).outputFiles[0].text
const codexStub=`
const f=document.createElement('iframe')
f.title='任务拓扑';f.sandbox='allow-scripts'
document.querySelector('#host').append(f)
window.setTheme=theme=>f.contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/host-context-changed',params:{theme}},'*')
window.addEventListener('message',async({source,data})=>{
 if(source!==f.contentWindow||!data?.id)return
 let result={}
 if(data.method==='ui/initialize')result={hostContext:{theme:'dark',taskflowSessionModel:'must-not-be-used'}}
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
      if(req.url!=='/mock'){assert.equal(x.id,'test-session');assert.equal(req.headers['x-tf'],'sidebar')}
      if(query?.op==='view_save')saves.push(query.position)
      res.setHeader('Content-Type','application/json; charset=utf-8')
      return res.end(JSON.stringify(query===null?{html:board}:result(query.op)))
    }
    res.statusCode=404;res.end()
  }catch(e){errors.push(e.message);res.statusCode=500;res.end(JSON.stringify({error:e.message}))}
})
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
let browser
try {
  browser=await chromium.launch({executablePath:process.env.CHROMIUM||'/usr/bin/chromium',args:['--no-sandbox','--disable-dev-shm-usage','--disable-background-networking']})
  const page=await browser.newPage({viewport:{width:1440,height:960},colorScheme:'dark'})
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
    const pane=frame.locator('.board[data-layout="'+orientation+'"]')
    await pane.waitFor()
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
  assert.equal(await card(nodes[3].id).locator('.node-identity').innerText(),'节点路由 · gpt-observed · high')
  assert.equal(await card(nodes[4].id).locator('.face').getAttribute('data-lane'),'local')
  await page.evaluate(()=>{setTheme('dark');setModel('gpt-test')})
  await theme('dark')
  await bank.locator('.face[data-family=gpt]').waitFor()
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
  assert.equal(await bank.locator('.cb b').innerText(),'就绪')
  assert.match(await bank.getAttribute('class'),/selected/)
  await frame.getByTitle('适配画布').click()
  await page.waitForTimeout(350)
  assert.ok(saves.length)
  assert.ok(saves.every(view=>!Object.hasOwn(view,'canvas')&&Object.keys(view.xy).length===6))
  await page.goto(url('codex'))
  await card(nodes[0].id).waitFor()
  await theme('dark')
  assert.match(await card(nodes[0].id).locator('.node-identity').innerText(),/模型未上报/)
  assert.equal(await card(nodes[3].id).locator('.face').getAttribute('data-family'),'gpt')
  await graph(1000,'horizontal')
  await graph(819,'vertical')
  await page.evaluate(()=>setTheme('light'))
  await theme('light')
  assert.deepEqual(errors,[])
  console.log('Both host adapters, live/overridden themes, identity, and six-node responsive fit passed.')
} finally {
  await browser?.close()
  await new Promise(resolve=>server.close(resolve))
}

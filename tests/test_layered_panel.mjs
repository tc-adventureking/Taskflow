import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {readFileSync,existsSync} from 'node:fs'
import {join} from 'node:path'
const require=createRequire(new URL('../work/ui22/package.json',import.meta.url))
const {chromium}=require('playwright-core')
const executablePath=process.env.CHROMIUM||[process.env.ProgramFiles,process.env['ProgramFiles(x86)'],process.env.LOCALAPPDATA].filter(Boolean).flatMap(d=>['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'].map(p=>join(d,p))).find(existsSync)
const browser=await chromium.launch({executablePath,args:['--disable-background-networking']})
const plugin=process.env.DSH_TF_PLUGIN
const legacy=process.argv.includes('--legacy')
const file='p1/codex/plugins/taskflow/src/board.html'
const board=readFileSync(plugin?join(plugin,file):new URL('../'+file,import.meta.url),'utf8')
const client=plugin?readFileSync(join(plugin,'windows/pack/dsh/client.js'),'utf8'):null
try{
for(const width of [1240,425]){
 const page=await browser.newPage({viewport:{width,height:840}})
 const errors=[]
 page.setDefaultTimeout(10000)
 page.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
 await page.route('**/*',r=>r.abort())
 await page.route('http://fixture.test/',r=>r.fulfill({contentType:'text/html',body:'<style>body{margin:0}iframe{width:100vw;height:100vh;border:none}</style><iframe sandbox="allow-scripts"></iframe>'}));await page.goto('http://fixture.test/')
 await page.evaluate(({html,client})=>{
   const nodes=[['a'],['b','a'],['c','a'],['d','b','c'],['e','d','a']].map(([id,...needs])=>({id,needs,title:'任务 '+id,task:id,who:'manager'}))
   const s=window.run={id:'mock',v:1,phase:'running',plan:{nodes,name:'布局回归'},running:['a'],done:{},refresh:{},awaiting:{},attempts:[],events:[],mail:[],usage:[],progress:[0,5],meter:{reported:{}},decision:{}}
   const f=document.querySelector('iframe')
   if(client){
     let App
     window.fetch=async(_,options)=>{
       const {query}=JSON.parse(options.body)
       if(query?.op==='view_save')window.saved=query.position
       const replies={history:[{id:s.id,v:s.v,phase:s.phase}],status:s,view_load:{sequence:0,position:window.saved||null},view_save:{sequence:1},dsh_models:[]}
       return {ok:true,json:async()=>query===null?{html}:replies[query.op]}
     }
     const React={createElement(){},useState:v=>[v,()=>{}],useRef:()=>({current:f}),useEffect(fn){window.cleanup=fn()}}
     window.__ModuleLoader__={load({factory}){factory(()=>React).apply({
       get:()=>undefined,effect:fn=>fn(),on:()=>()=>{},
       sidebarRightTabs:{register(){}},sidebarRight:{commandTarget:()=>({sessionId:'a'})},
       slots:{inject:(_,fn)=>fn(),register:({name},component)=>{if(name==='sidebar.right.pane.tab')App=component}}
     })}}
     Function(client)()
     App({getSession:()=>'a'})
     return
   }
   window.addEventListener('message',({source,data})=>{
     if(!data.id||source!==f.contentWindow)return
     const arg=data.params.arguments
     if(arg?.op==='view_save')window.saved=arg.position
     const value={history:{entries:[{id:s.id,v:1,phase:s.phase}],root:'D:\\测试\\demo'},status:s,view_save:{sequence:1},view_load:{sequence:0,position:window.saved||null}}[arg?.op]
     source.postMessage({jsonrpc:'2.0',id:data.id,result:arg?{content:[{text:JSON.stringify(value)}]}:{hostContext:{}}},'*')
   })
   f.srcdoc=html
 },{html:board,client})
 const f=page.frameLocator('iframe')
 if(!legacy)await f.locator('.board[data-engine="elk-layered"]').waitFor()
 await f.locator('.edges path[data-from][d]').first().waitFor({state:'attached'})
 await page.waitForTimeout(450)
 if(client)assert.equal(await f.locator('meta[name=taskflow-dsh]').count(),1)
 else assert.match(await f.locator('.tf-workspace').textContent(),/测试/)
 const node=f.locator('[data-node="b"]')
 const detail=f.locator('button[title="关闭详情"]')
 const positions=()=>f.locator('[data-node]').evaluateAll(els=>els.map(el=>{const b=el.getBoundingClientRect();return [b.x,b.y]}))
 const check=async()=>{
   const paths=await f.locator('.edges path[data-from]').evaluateAll(els=>els.map(el=>el.getAttribute('d')))
   assert.equal(paths.length,6)
   for(const line of paths){
     assert.match(line,/^M[^A-KM-Z]+L[^A-KM-Z]+$/)
     const nums=line.match(/-?\d+(\.\d+)?/g).map(Number)
     for(let k=2;k<nums.length;k+=2)assert.ok(nums[k]===nums[k-2]||nums[k+1]===nums[k-1],line)
   }
 }
 if(!legacy)await check()
 const original=await positions()
 const b=await node.boundingBox()
 const x=b.x+b.width/2,y=b.y+b.height/2
 await page.mouse.move(x,y);await page.mouse.down()
 await page.mouse.move(x+27,y+22,{steps:10});await page.mouse.up()
 await page.waitForTimeout(350)
 if(legacy){
   console.log(width,'legacy drag opened detail:',await f.locator('main.inspect').count()===1)
   await page.close()
   continue
 }
 assert.equal(await f.locator('main.inspect').count(),0,'drag opened detail')
 const moved=await positions()
 assert.ok(Math.abs(moved[1][0]-original[1][0])>10,'node should move')
 await check()
 await page.evaluate(()=>{Object.assign(window.run,{done:{a:{v:1}},running:['b'],progress:[1,5]})})
 await f.locator('[data-node="b"].running').waitFor()
 assert.deepEqual(await positions(),moved)
 await node.click()
 await detail.waitFor()
 await detail.click()
 await node.focus();await node.press('Enter')
 await detail.waitFor()
 await detail.click()
 const preZoom=(await node.boundingBox()).width
 await f.getByTitle('放大',{exact:true}).click()
 await page.waitForTimeout(320)
 assert.ok((await node.boundingBox()).width>preZoom,'zoom did not increase')
 await check()
 await f.getByTitle('适配画布',{exact:true}).click()
 await page.waitForTimeout(320)
 await check()
 await f.getByTitle('自动排布').click()
 await page.waitForTimeout(450)
 await check()
 await f.getByTitle('撤销排布').click()
 await page.waitForTimeout(450)
 await check()
 assert.deepEqual(errors,[])
 console.log(width,'ELK, orthogonal paths, drag, poll, click, keyboard, reset/undo passed')
 await page.close()
}
}finally{await browser.close()}

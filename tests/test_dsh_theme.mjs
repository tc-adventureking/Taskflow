import assert from 'node:assert/strict'
import {readFileSync, existsSync} from 'node:fs'
import {createRequire} from 'node:module'
import {join} from 'node:path'

const read = path => readFileSync(new URL('../'+path, import.meta.url),'utf8')
const plugin = 'p1/codex/plugins/taskflow/'
const required = 'TF_ENABLE_CODEX_WORKER TF_CODEX_BIN CODEX_HOME TF_ENABLE_AGENT_WORKER TF_AGENT_ENDPOINT TF_AGENT_MODEL TF_AGENT_MODELS TF_AGENT_API_KEY HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY SSL_CERT_FILE'.split(' ')
const mcp = JSON.parse(read(plugin+'.mcp.json')).mcpServers.taskflow.env_vars
const offline = read('windows/install.py').match(/env_vars=\[([^\]]+)\]/)[1].replace(/['"\s]/g,'').split(',')
const dsh = read('windows/pack/dsh/index.js').match(/const allowed=new Set\('([^']+)'/)[1].split(' ')
for (const [host,vars] of Object.entries({mcp,offline,dsh})) {
  for (const key of required) assert.ok(vars.includes(key),host+' missing '+key)
}
for (const key of ['HOMEDRIVE','HOMEPATH','PROGRAMFILES(X86)']) assert.ok(dsh.includes(key))
const board = read(plugin+'src/board.html')
for (const label of ['并行会话状态','模型节点','独立会话并行','多轮工具代理']) assert.ok(board.includes(label),label)
assert.ok(!board.includes('Codex 会话') && !board.includes('Codex 独立会话'),'card must show model+effort, not Codex session branding')

const require = createRequire(new URL('../frontend/package.json',import.meta.url))
const {chromium} = require('playwright-core')
const roots = [process.env.ProgramFiles,process.env['ProgramFiles(x86)'],process.env.LOCALAPPDATA].filter(Boolean)
const executablePath = process.env.CHROMIUM || roots.flatMap(root =>
  ['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe'].map(p=>join(root,p))
).find(p=>existsSync(p))
assert.ok(executablePath,'Set CHROMIUM to a Chrome or Edge executable')
const nodes = [
  {id:'cli',provider:'codex',effort:'high'},
  {id:'api',provider:'agent',model:'deepseek-v4-pro',effort:'medium'},
  {id:'paid',provider:'agent',model:'gpt-6.3-astra'},
  {id:'total',provider:'codex',needs:['paid']},
  {id:'turns',provider:'agent',model:'deepseek-chat',needs:['paid']},
  {id:'merge',who:'manager',needs:['cli','api','total','turns']},
].map(n=>({who:'worker',task:'fixture',needs:[],...n}))
const browser = await chromium.launch({executablePath,args:['--disable-background-networking']})
try {
  for (const theme of ['light','dark']) {
    const page = await browser.newPage({viewport:{width:1440,height:960}})
    page.setDefaultTimeout(8000)
    const errors = []
    page.on('pageerror',e=>errors.push(e.message))
    const start = Date.now()/1000-125
    const state = {id:'fixture',v:1,phase:'running',plan:{name:'并行验收',limit:4,nodes},
      running:['cli','api'],done:{paid:{v:1},total:{v:1},turns:{v:1}},refresh:{},awaiting:{},events:[],mail:[],decision:{},
      workerDefaults:{codex:{model:'gpt-6.3-astra',effort:'low'}},
      progress:[3,6],meter:{reported:{},byRole:{},missing:[]},
      attempts:[
        {node:'cli',id:'c',v:1,start,provider:'codex',pid:1234,workerPid:999,threadId:'01a2-thread-fixture',turnId:'turn-1',observedModel:'gpt-6.3-astra',observedEffort:'high'},
        {node:'api',id:'a',v:1,start,provider:'agent',model:'deepseek-v4-pro',effort:'medium',workerPid:4321,
          workerMeta:{turns:3,toolCalls:7,ignoredChanges:['tmp.log'],blockedWrites:['secret.txt']}},
        {node:'total',id:'t',v:1,start,end:start+12,provider:'codex',observedModel:'gpt-6.3-astra',observedEffort:'low',workerMeta:{tokensUsed:345}},
        {node:'turns',id:'r',v:1,start,end:start+12,provider:'agent',model:'deepseek-chat',workerMeta:{turns:4}},
        {node:'paid',id:'p',v:1,start,end:start+12,provider:'agent',model:'gpt-6.3-astra',workerMeta:{tokensUsed:999}},
      ],usage:[{attempt:'p',key:'p',role:'node',input:100,output:20,credits:1}]}
    await page.route('http://fixture.test/',route=>route.fulfill({contentType:'text/html',body:'<style>body{margin:0}iframe{width:100%;height:100vh;border:none;display:block}</style><iframe sandbox="allow-scripts"></iframe>'}))
    await page.goto('http://fixture.test/')

    const client=read('windows/pack/dsh/client.js')
    const mount=async()=>page.evaluate(({board,state,theme,client})=>{
      window.cleanup?.()
      let App,notify,selected=theme
      const old=document.querySelector('iframe'),f=document.createElement('iframe')
      f.setAttribute('sandbox','allow-scripts');old.replaceWith(f)
      const replies={history:[{id:state.id,v:1,phase:state.phase,name:state.plan.name}],status:state,view_load:{sequence:0,position:null},view_save:{sequence:1},dsh_models:[]}
      window.fetch=async(_,opt)=>{
        const {query}=JSON.parse(opt.body)
        return {ok:true,json:async()=>query===null?{html:board}:replies[query.op]}
      }
      const React={createElement(){},useState:v=>[v,()=>{}],useRef:()=>({current:f}),useEffect(fn){window.cleanup=fn()}}
      window.__ModuleLoader__={load({factory}){factory(()=>React).apply({
        get:name=>name==='theme'?{getTheme:()=>({active:{colorScheme:selected}})}:undefined,
        effect:fn=>fn(),on:(name,fn)=>{notify=fn;return ()=>{}},
        sidebarRightTabs:{register(){}},sidebarRight:{commandTarget:()=>({sessionId:'a'})},
        slots:{inject:(_,fn)=>fn(),register:({name},component)=>{if(name==='sidebar.right.pane.tab')App=component}}
      })}}
      Function(client)()
      App({getSession:()=>'a'})
      window.changeTheme=value=>{selected=value;notify()}
    },{board,state,theme,client})
    const frame=page.frameLocator('iframe')
    const check=async(value,label)=>{
      await frame.locator('html[data-taskflow-theme="'+value+'"] .appearance[title*="'+label+'"]').waitFor()
    }
    const click=async value=>{
      await frame.locator('.appearance').click()
      await page.waitForFunction(v=>localStorage.getItem('taskflow-local.appearance.v1')===v,value)
    }
    await page.emulateMedia({colorScheme:theme==='light'?'dark':'light'})
    await mount();await check(theme,'跟随宿主')
    await click('light')
    await mount();await check('light','浅色')
    await page.evaluate(()=>window.changeTheme('dark'))
    await check('light','浅色')
    await click('dark')
    await mount();await check('dark','深色')
    await click('auto')
    await mount();await check(theme,'跟随宿主')
    await page.evaluate(()=>window.changeTheme('light'));await check('light','跟随宿主')
    await page.evaluate(()=>window.changeTheme('dark'));await check('dark','跟随宿主')
    assert.deepEqual(errors,[])
    console.log('PASS host',theme,'manual light/dark remount, auto follow and opposite OS')
    await page.close()
  }
} finally {await browser.close()}

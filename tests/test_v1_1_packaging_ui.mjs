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
    await page.evaluate(({board,state,theme})=>{
      const f=document.querySelector('iframe')
      const replies={history:[{id:state.id,v:1,phase:state.phase,name:state.plan.name}],status:state,
        view_load:{sequence:0,position:null},view_save:{sequence:1}}
      addEventListener('message',({source,data})=>{
        if(source!==f.contentWindow || !data?.id)return
        let result={}
        if(data.method==='ui/initialize')result={hostContext:{theme}}
        if(data.method==='tools/call')result={content:[{type:'text',text:JSON.stringify(replies[data.params.arguments.op])}]}
        source.postMessage({jsonrpc:'2.0',id:data.id,result},'*')
      })
      f.srcdoc=board
    },{board,state,theme})
    const frame=page.frameLocator('iframe')
    const card=id=>frame.locator('[data-node="'+id+'"]')
    await frame.locator('html[data-taskflow-theme="'+theme+'"]').waitFor()
    for(const {id} of nodes){
      const el=card(id)
      assert.deepEqual(await el.evaluate(e=>[e.offsetWidth,e.offsetHeight,e.scrollWidth-e.clientWidth]),
        [212,147,0],id) // Reserve the usage row so live status changes never shift ports.
      const badge=el.locator('.member-name small')
      assert.ok((await badge.innerText()).includes(id==='merge'?'主会话':'模型节点'))
      assert.ok(await badge.evaluate(e=>e.scrollWidth<=e.clientWidth))
    }
    // Custom dragon (gpt) and whale (deepseek) avatars must render for model-identified parallel workers
    assert.equal(await card('cli').locator('.face').getAttribute('data-family'),'gpt')
    assert.equal(await card('cli').locator('.face img').count(),1)
    assert.equal(await card('api').locator('.face').getAttribute('data-family'),'deepseek')
    assert.equal(await card('api').locator('.face img').count(),1)
    assert.match(await card('cli').locator('.node-identity').innerText(),/gpt-6\.3-astra · high/)
    assert.match(await card('api').locator('.node-identity').innerText(),/deepseek-v4-pro · medium/)
    assert.match(await card('total').innerText(),/345 Tokens/)
    assert.match(await card('turns').innerText(),/4 轮/)
    assert.match(await card('paid').innerText(),/120 Tokens/)
    const elapsed=card('cli').locator('.cb span')
    const first=await elapsed.innerText()
    assert.match(first,/^2m \d\ds$/)
    assert.match(await card('api').locator('.cb span').innerText(),/^2m \d\ds$/)
    await card('cli').getByText(first,{exact:true}).waitFor({state:'hidden'})
    assert.notEqual(await elapsed.innerText(),first)
    const summary=frame.locator('.worker-summary')
    await card('cli').click()
    assert.match(await summary.innerText(),/gpt-6\.3-astra · high/)
    assert.match(await summary.innerText(),/进程 PID\s*1234/)
    assert.match(await summary.innerText(),/会话线程\s*01a2-thread-fixtur/)
    assert.match(await summary.innerText(),/轮次标识\s*turn-1/)
    await card('api').click()
    await summary.getByText('多轮工具代理').waitFor()
    const body=await summary.innerText()
    for(const part of ['并行会话状态','deepseek-v4-pro · medium','4321','3 轮','7 次工具','忽略 1 项','拦截 1 次写入','tmp.log','secret.txt'])assert.ok(body.includes(part),part)
    assert.ok(await summary.evaluate(e=>e.scrollWidth<=e.clientWidth && document.documentElement.scrollWidth<=innerWidth))
    await page.close()
    assert.deepEqual(errors,[])
    console.log(theme,'worker UI passed')
  }
} finally {await browser.close()}

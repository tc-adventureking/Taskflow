// Offline contract fixtures only. Never connect to a host, browser profile, or provider.
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { createHash } from 'node:crypto'
const [board, out, executablePath] = process.argv.slice(2)
const html = fs.readFileSync(board, 'utf8')
fs.mkdirSync(out, { recursive: true })
const evidence = { fixture: true, sha256: createHash('sha256').update(html).digest('hex'), cases: [] }
for (const image of ['dragon', 'whale'])
  assert(html.includes(fs.readFileSync('src/avatars/' + image + '.png').toString('base64')))
// Load the real DSH plugin in a clean local copy. Capture its authenticated route
// and CSP without starting an HTTP listener, host application or user session.
const lab = fs.mkdtempSync(path.join(path.dirname(path.resolve(board)), 'test-'))
const root = path.join(lab, 'p1')
process.env.CODEX_HOME = lab
process.env.TASKFLOW_NO_PRICING_SYNC = '1'
fs.mkdirSync(path.join(root, 'view'), { recursive: true })
fs.copyFileSync(board, path.join(root, 'view/board.html'))
for (const dir of ['runtime', 'dsh']) {
  const target = path.join(root, dir)
  fs.mkdirSync(target)
  for (const item of fs.readdirSync('../' + dir)) {
    if (/^[a-z_]+\.(py|js|json)$/.test(item))
      fs.copyFileSync('../' + dir + '/' + item, path.join(target, item))
  }
}
const plugin = await import(pathToFileURL(path.join(root, 'dsh/index.js')))
const routes = {},
  headers = {},
  names = []
plugin.apply({
  on() {},
  tools: { register: (spec) => names.push(spec.name) },
  effect() {},
  webServer: {
    register: (spec) => {
      routes[spec.path] = spec
      return () => {}
    },
  },
})
const view = routes['/taskflow-local/view']
assert.equal(view.auth, 'required')
assert(names.includes('taskflow_pm_start'))
let dshHtml = ''
await view.handler(
  { socket: { remoteAddress: '127.0.0.1' }, method: 'GET', headers: { host: 'localhost:7800' } },
  {
    setHeader: (k, v) => (headers[k] = v),
    writeHead(n) {
      assert.equal(n, 200)
    },
    end: (s) => (dshHtml = s),
  },
)
const csp = headers['Content-Security-Policy']
assert(csp.includes('img-src data:'))
assert(dshHtml.includes('taskflow-dsh'))
evidence.dshRoute = { auth: view.auth, csp, tools: names.length }
const latest = '20261221-132731-db8342',
  old = '20261220-171500-ce9211'
const b = {
  attempts: 1,
  partial: 0,
  missing: 0,
  tokens: 4276,
  input: 1500,
  cached: 2112,
  output: 664,
  credits: 0.29,
  usd: 0.017,
}
const plan = {
  name: '订单中心 · 库存同步',
  limit: 2,
  requirements: '失败订单不得重复扣减库存',
  nodes: [
    {
      id: 'T1',
      title: '定义库存事件契约',
      role: '接口设计',
      model: 'gpt-6',
      needs: [],
      task: '定义库存事件结构和消费规则。',
      required: ['eventId'],
    },
    {
      id: 'T2',
      title: '实现幂等写入',
      role: '后端开发',
      model: 'dsh:team:deepseek-v4',
      delivery: 'source',
      needs: ['T1'],
      task: '按事件编号去重，保证重复投递不会重复扣库存。',
      required: [],
      mode: 'codex',
    },
    {
      id: 'T3',
      title: '回放重复订单',
      role: '回归测试',
      model: 'gpt-6',
      needs: [],
      required: [],
      task: '准备重放用例。',
    },
    {
      id: 'T4',
      title: '验收库存变化',
      role: '项目经理',
      mode: 'pm',
      needs: ['T2', 'T3'],
      required: [],
      task: '集成验证。',
    },
  ],
}
const tasks = {
  T1: {
    status: 'done',
    attempt: 1,
    model: 'gpt-6',
    effort: 'high',
    budget: b,
    output: '库存事件 eventId\n'.repeat(130),
    validation: [{ revision: 0, ok: true, tests: 6, checked: ['events.py'], deferred: [], errors: {} }],
  },
  T2: { status: 'running', attempt: 1, model: 'dsh:team:deepseek-v4', effort: 'medium' },
  T3: { status: 'done', attempt: 1, model: 'gpt-6', effort: 'low' },
  T4: { status: 'waiting', attempt: 0 },
}
const at = Date.parse('2026-12-21T13:27:31Z')
const run = {
  id: latest,
  plan,
  tasks,
  status: 'running',
  started: at,
  final: 'T4',
  events: [{ kind: 'accepted', node: 'T1', at, seq: 1 }],
  budget:b, charges:{known:8.79,reportedManager:8.5,managerKnown:8.5,complete:false,forecast:999},
  estimate: { primary:'gpt-6',worker:'gpt-6',target:12.34777,solo:12.34777,stress:500, total:401, perNode: { T2: { credits: 123.456 } } },
  dialogue: [
    { seq: 1, at, kind: 'assignment', sender: '项目经理', target: 'T1', text: '明确消费者如何判重。' },
    {
      seq: 2,
      at: at + 3000,
      kind: 'peer',
      messageId: 17,
      sender: 'T3',
      target: 'T1',
      attempt: 1,
      recipientAttempt: 1,
      received: true,
      via: 'tool',
      text: '重复下单的用例应该用哪个字段判重？',
    },
    {
      seq: 3,
      at: at + 18000,
      kind: 'peer',
      messageId: 22,
      replyTo: 17,
      sender: 'T1',
      target: 'T3',
      attempt: 1,
      recipientAttempt: 1,
      received: true,
      via: 'tool',
      text: '按 eventId 判重。重放同一事件时，库存只能扣一次。',
    },
    {
      seq: 4,
      at: at + 20000,
      kind: 'peer',
      messageId: 25,
      sender: 'T1',
      target: 'T2',
      attempt: 1,
      recipientAttempt: 1,
      received: true,
      via: 'prompt',
      text: '事件契约已统一，入库逻辑请沿用 eventId。',
    },
  ],
}
const errors = [],
  external = []
const browser = await chromium.launch({
  executablePath,
  headless: true,
  chromiumSandbox: true,
  args: ['--no-first-run', '--disable-background-networking', '--disable-sync'],
})
try {
  for (const [host, width, colorScheme] of [
    ['Codex', 1160, 'light'],
    ['DSH', 390, 'dark'],
    ['Codex', 340, 'light'],
    ['DSH', 1120, 'dark'],
  ]) {
    const page = await browser.newPage({ viewport: { width, height: 850 }, colorScheme })
    page.setDefaultTimeout(5500)
    page.on('pageerror', (e) => {
      errors.push(e.message)
      console.error(e.message)
    })
    await page.route(/^https?:/, (r) => {
      external.push(r.request().url().slice(0, 80))
      return r.abort()
    })
    const origin = 'http://127.0.0.1:18974/'
    await page.route(origin, (r) =>
      r.fulfill({
        contentType: 'text/html',
        body: '<body style="margin:0"><iframe sandbox="allow-scripts allow-downloads" style="width:100%;height:100vh;border:0;display:block"></iframe>',
      }),
    )
    await page.goto(origin)
    const dsh = host === 'DSH'
    const code = (dsh ? dshHtml : html).replace(
      '<head>',
      '<head><meta http-equiv="Content-Security-Policy" content="' + csp.split('; frame-ancestors')[0] + '">',
    )
    await page.evaluate(
      ({ code, latest, old, run, dsh }) => {
        const frame = document.querySelector('iframe')
        const historyRun = structuredClone(run)
        historyRun.id = old
        historyRun.plan.name = '历史 · 接口基线'
        historyRun.tasks.T1.model = 'unknown'
        historyRun.status = 'delivered'
        addEventListener('message', (e) => {
          const { id, method, params } = e.data || {}
          if (!id || !method || e.source !== frame.contentWindow) return
          let result = {}
          if (method !== 'ui/initialize') {
            const q = dsh ? params : JSON.parse(params.arguments.payload)
            window.pollCount = (window.pollCount || 0) + 1
            run.tasks.T2.tokens = window.pollCount
            const answer = {
              ok: true,
              data: {
                scope: 'a'.repeat(32),
                manager: { seq: 0, messages: [], memory: '' },
                latest,
                history: [latest, old],
                run: q.id === old ? historyRun : run,
              },
            }
            result = dsh ? answer : { _meta: { snapshot: answer } }
          }
          e.source.postMessage({ jsonrpc: '2.0', id, result }, '*')
        })
        frame.srcdoc = code
      },
      { code, latest, old, run, dsh },
    )
    const f = page.frameLocator('iframe')
    const find = (s) => f.locator(s)
    const name = host + '-' + width + '-' + colorScheme
    const shot = async (suffix) => {
      await page.waitForTimeout(310)
      await page.screenshot({ path: path.join(out, name + '-' + suffix + '.png') })
    }
    await find('[data-node=T1]').waitFor()
    assert.equal(await find('[data-node=T2] .face').getAttribute('data-family'), 'deepseek')
    assert.equal(await find('[data-node=T1] .face').getAttribute('data-family'), 'gpt')
    assert.equal(await find('[data-node=T4] .face').getAttribute('data-family'), 'neutral')
    assert.match(await find('[data-node=T4]').innerText(), /等待 T2/)
    assert.match(await find('[data-node=T3]').innerText(), /用量未上报/)
    await page.waitForTimeout(410)
    assert(
      await find('[data-from=T3][data-to=T4]').evaluate((path) => {
        const rect = path.ownerDocument.querySelector('[data-node=T2]').getBoundingClientRect()
        for (let i = 0; i <= 100; i++) {
          const p = path
            .getPointAtLength((path.getTotalLength() * i) / 100)
            .matrixTransform(path.getScreenCTM())
          if (p.x > rect.left && p.x < rect.right && p.y > rect.top && p.y < rect.bottom) return false
        }
        return true
      }),
      'long edge intersects T2',
    )
    const usage=find('.budget-total')
    await usage.click()
    const usageText=await find('.budget-box[open]').innerText()
    assert(!/12\.35|预计完成|启动估价|用量上浮|999\.00|预估积分/.test(usageText))
    assert.match(usageText,/8\.79/)
    await page.keyboard.press('Escape')
    await shot('board')
    await find('.roster summary').click()
    await find('.roster button').first().waitFor()
    assert.equal(await find('.roster button').count(), 4)
    const noOverflow = async () =>
      assert(
        await find('body').evaluate((b) => b.scrollWidth <= b.clientWidth + 1),
        'horizontal overflow ' + name,
      )
    await noOverflow()
    if (width !== 340) await shot('roster')
    await find('.roster summary').click()
    await find('[data-node=T1]').click()
    await find('aside .head').waitFor()
    const sizes = await find('.face').evaluateAll((xs) =>
      [...new Set(xs.filter((x) => x.querySelector('img')).map((x) => x.offsetWidth))].sort(),
    )
    assert.deepEqual(sizes, [24, 32, 48])
    assert(
      await find('.face img').evaluateAll((xs) =>
        xs.every((x) => x.complete && x.naturalWidth > 0 && x.src.startsWith('data:image/png;')),
      ),
    )
    const tab = async (s) => ['任务','交流','产物'].includes(s)
      ? find('.tabs').getByText(s, { exact: true }).click()
      : find('.tabs select').selectOption({label:s})
    const back = find('.node-nav button')
    const visibleBack = async () => {
      assert.equal(await back.innerText(), '返回拓扑')
      assert(await back.evaluate(el => {
        const r = el.getBoundingClientRect()
        return r.top >= 0 && r.bottom < innerHeight && el.contains(document.elementFromPoint(r.left+6,r.top+6))
      }))
    }
    assert.equal(await find('.tabs button').count(),3)
    await visibleBack()
    await tab('交流')
    await find('.journal-controls button').last().click()
    assert.equal(await find('.journal-item').count(), 3)
    assert.match(await find('blockquote').innerText(), /回复 #17/)
    assert.match(await find('.journal-list').innerText(), /启动已取件/)
    await noOverflow()
    await shot('messages')
    await tab('用量')
    assert.match(await find('.node-usage').innerText(), /4,276/)
    await tab('产物')
    assert.match(await find('aside pre').innerText(), /eventId/)
    await tab('验收')
    assert.match(await find('.verification').innerText(), /已通过/)
    await tab('记录')
    await tab('事件')
    await visibleBack()
    await back.click()
    await find('aside').waitFor({state:'hidden'})
    await find('.roster summary').click()
    await find('.roster button').nth(1).click()
    assert.match(await find('aside .head').innerText(), /deepseek-v4/)
    if (colorScheme === 'dark') {
      for (const sel of ['aside .dep', 'aside .role-summary p']) {
        const ratio = await find(sel)
          .first()
          .evaluate((el) => {
            const lum = (c) =>
              c
                .match(/\d+/g)
                .slice(0, 3)
                .map((x) => Number(x) / 255)
                .map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
                .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0)
            const fg = lum(getComputedStyle(el).color)
            const bg = lum(getComputedStyle(el.closest('.dep,.role-summary')).backgroundColor)
            return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05)
          })
        assert(ratio >= 4.5, sel + ' contrast ' + ratio)
      }
    }
    await find('body').evaluate((b) => b.ownerDocument.defaultView.scrollTo(0, 0))
    await shot('developer')
    assert.equal(((await find('aside').innerText()).match(/deepseek-v4/g)||[]).length,1)
    if (width >= 860) {
      await find('[data-node=T3]').click()
      assert.match(await find('aside .head').innerText(),/回放重复订单/)
    }
    await back.focus()
    await page.keyboard.press('Escape')
    await find('aside').waitFor({state:'hidden'})
    await find('.roster[open] summary').click()
    await page.waitForTimeout(320)
    const geometry = () => find('[data-node=T1]').evaluate(el => {
      const {left,top,width,height} = el.getBoundingClientRect()
      return [left,top,width,height,window.scrollY]
    })
    const initial = await geometry()
    await find('[title=缩小]').click()
    await page.waitForTimeout(160)
    const scaled = await geometry()
    assert(Math.abs(scaled[2]-initial[2])>1, 'zoom not changed')
    const box=await find('.board').boundingBox()
    await page.mouse.move(box.x+15,box.y+35)
    await page.mouse.wheel(0,-100)
    await page.waitForTimeout(220)
    const zoomed=await geometry()
    assert(zoomed[2]>scaled[2]+1 && zoomed[4]===scaled[4], 'wheel zoom '+JSON.stringify({scaled,zoomed}))
    const ratio=zoomed[2]/scaled[2]
    assert(Math.abs(zoomed[0]-(15+(scaled[0]-15)*ratio))<6, 'pointer anchor '+JSON.stringify({box,scaled,zoomed}))
    await find('.board').focus()
    await page.keyboard.press('ArrowDown')
    await page.waitForTimeout(120)
    const moved=await geometry()
    assert(Math.abs(moved[1]-zoomed[1]+64)<2 && moved[2]===zoomed[2], 'arrow down '+JSON.stringify({zoomed,moved}))
    await page.keyboard.press('ArrowUp')
    await page.waitForTimeout(120)
    const before=await geometry()
    assert(Math.abs(zoomed[1]-before[1])<2 && before[4]===scaled[4], 'arrow up')
    const rail=find('.board-rail')
    const bounds=await rail.boundingBox()
    assert(bounds?.height>80)
    const pos=await rail.evaluate(el=>(el.valueAsNumber-Number(el.min))/(Number(el.max)-Number(el.min)))
    const x=bounds.x+bounds.width/2, y=bounds.y+16+(bounds.height-32)*pos
    await page.mouse.move(x,y)
    await page.mouse.down()
    await page.mouse.move(x,y+(pos>.5?-22:22),{steps:6})
    await page.mouse.up()
    await page.waitForTimeout(100)
    const dragged=await geometry()
    assert(Math.abs(dragged[1]-before[1])>4 && dragged[2]===before[2], 'rail drag '+JSON.stringify({before,dragged,bounds,pos}))
    await rail.evaluate((el,p)=>{
      el.value = String(Number(el.min)+p*(Number(el.max)-Number(el.min)))
      el.dispatchEvent(new Event('input',{bubbles:true}))
    },pos)
    await page.waitForTimeout(100)
    console.log('PASS wheel, arrows, scrollbar', width)
    await shot('before')
    await find('[data-node=T1]').click()
    await tab('交流')
    const search=find('.journal-controls input')
    await search.focus()
    const left=await search.evaluate(el=>{
      const evt=new KeyboardEvent('keydown',{bubbles:true,cancelable:true,key:'ArrowDown'})
      el.dispatchEvent(evt)
      return evt.defaultPrevented
    })
    assert.equal(left,false)
    await page.keyboard.press('Escape')
    await visibleBack()
    await tab('产物')
    const scroll=find('aside .scroll')
    await scroll.evaluate(el=>{el.scrollTop=el.scrollHeight})
    const polls=await page.evaluate(()=>window.pollCount)
    await page.waitForFunction(n=>window.pollCount>n,polls)
    await page.waitForTimeout(120)
    assert(await scroll.evaluate(el=>el.scrollTop>100 && el.scrollTop+el.clientHeight>=el.scrollHeight-1))
    await visibleBack()
    await shot('scrolled')
    await back.click()
    await find('aside').waitFor({state:'hidden'})
    await page.waitForTimeout(260)
    const after=await geometry()
    assert(before.every((x,i)=>Math.abs(x-after[i])<1),'viewport '+JSON.stringify({name,before,after}))
    assert.equal(await find('[data-node=T1]').evaluate(el=>el.ownerDocument.activeElement===el),true)
    assert.equal(await find('[aria-label=选择运行或草稿]').inputValue(),latest)
    await shot('returned')
    await find('[aria-label=选择运行或草稿]').selectOption(old)
    await f.getByText('历史 · 接口基线', { exact: true }).waitFor()
    assert.equal(await find('[data-node=T1] .face').getAttribute('data-family'), 'neutral')
    await find('[aria-label=选择运行或草稿]').selectOption(latest)
    await f.getByText(run.plan.name, { exact: true }).waitFor()
    assert.equal(await find('[data-node=T1] .face').getAttribute('data-family'), 'gpt')
    evidence.cases.push({
      name,
      sizes,
      history: true,
      longEdgeClear: true,
      missingMeter: true,
      primaryTabs: 3, more: 4, before, after, focus: true, liveRefresh: true, escape: true,
      peerFilter: true,
    })
    if (width > 1000) {
      const sample = await find('body').evaluateHandle((b) => {
        const d = b.ownerDocument,
          box = d.createElement('div')
        box.id = 'avatar-check'
        box.style.cssText =
          'display:grid;grid-template-columns:repeat(3,80px);align-items:center;justify-items:center;padding:20px;gap:15px;position:fixed;left:0;top:0;background:inherit;z-index:99999'
        for (const n of [24, 32, 48]) {
          const label = d.createElement('b')
          label.textContent = n + ' px'
          box.append(label)
        }
        for (const key of ['gpt', 'deepseek', 'neutral']) {
          for (const size of [24, 32, 48]) {
            const face = d.querySelector('.face[data-family=' + key + ']').cloneNode(true)
            face.style.width = face.style.height = size + 'px'
            const svg = face.querySelector('svg')
            if (svg) {
              svg.setAttribute('width', size * 0.62)
              svg.setAttribute('height', size * 0.62)
            }
            box.append(face)
          }
        }
        b.append(box)
        return box
      })
      await sample.asElement().screenshot({ path: path.join(out, 'avatars-' + colorScheme + '.png') })
    }
    await page.close()
  }
  assert.deepEqual(errors, [])
  assert.deepEqual(external, [])
  fs.writeFileSync(path.join(out, 'render.json'), JSON.stringify({ ...evidence, errors, external }, null, 2))
  console.log(evidence)
} finally {
  await browser.close()
}

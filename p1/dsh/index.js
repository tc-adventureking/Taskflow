import { randomBytes } from 'node:crypto'
import { catalog, connect, turnUsage } from './host.js'
import { spawn, execFileSync } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import { readFileSync, realpathSync, existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

const home = resolve(realpathSync(fileURLToPath(new URL('.', import.meta.url))), '..')
const config = resolve(home, 'installation.json')
const python = existsSync(config) ? JSON.parse(readFileSync(config, 'utf8')).python : 'python.exe'
const argv = ['-I', '-B', '-X', 'utf8', resolve(home, 'runtime/dsh_bridge.py')]
// Use the target user's Codex profile, without forwarding DSH connection handles or secrets.
const allowed = new Set(
  'SYSTEMROOT WINDIR SYSTEMDRIVE PATH PATHEXT PROGRAMDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432 COMSPEC USERPROFILE USERNAME USERDOMAIN HOMEDRIVE HOMEPATH TEMP TMP LOCALAPPDATA APPDATA COMPUTERNAME PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS CODEX_HOME TASKFLOW_NO_PRICING_SYNC'.split(
    ' ',
  ),
)
const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => allowed.has(key.toUpperCase())))
const options = { cwd: home, windowsHide: true, env }
export const inject = ['webServer', 'tools', 'llm']
function sessionKey(session) {
  if (typeof session !== 'string' || !session.trim() || session.length > 512)
    throw Error('需要当前 DSH 主会话')
  return session
}
export function declarations() {
  const defs = JSON.parse(
    execFileSync(python, [...argv, '--list'], { ...options, timeout: 15000, encoding: 'utf8' }),
  )
  if (!Array.isArray(defs) || !defs.length) throw Error('未能加载 Taskflow 工具')
  return defs
}
export function invoke(session, name, args, signal, onPreview, cwd, host) {
  sessionKey(session)
  signal?.throwIfAborted()
  return new Promise((resolve, reject) => {
    const proc = spawn(python, argv, { ...options, stdio: ['pipe', 'pipe', 'ignore'] })
    const abort = () => {
      proc.kill()
      reject(Error('请求取消，请先检查拓扑状态'))
    }
    const timeout = setTimeout(abort, name === 'taskflow_panel' ? 12000 : 545000)
    signal?.addEventListener('abort', abort, { once: true })
    function clear() {
      clearTimeout(timeout)
      signal?.removeEventListener('abort', abort)
    }
    let output = '',
      ready = false
    proc.on('error', (e) => {
      clear()
      reject(e)
    })
    proc.stdin.on('error', reject)
    proc.stdout.setEncoding('utf8').on('data', (chunk) => {
      if (ready) {
        output += chunk
        while (output.includes('\n')) {
          const i = output.indexOf('\n'),
            msg = JSON.parse(output.slice(0, i))
          output = output.slice(i + 1)
          if (msg.loaded) proc.loaded = true
          if (msg.page) proc.page?.(msg.page)
        }
        return
      }
      output += chunk
      if (name !== 'taskflow_preview' || ready || !output.includes('\n')) return
      try {
        const info = JSON.parse(output)
        if (!info.url) return
        if (info.candidate !== args.digest || !onPreview) throw Error('预览与候选不匹配')
        clear()
        ready = true
        output = ''
        const previewId = randomBytes(16).toString('hex')
        onPreview(proc, { ...info, previewId })
        resolve({
          ok: true,
          state: 'pending',
          previewId,
          entry: args.files[0],
          candidate: info.candidate,
          verified: false,
          message: '预览已就绪，未开窗。仅用户主动点击当前拓扑的「查看候选预览」后才可交互，未操作不能通过。',
        })
      } catch (e) {
        proc.kill()
        reject(e)
      }
    })
    proc.on('close', (code) => {
      clear()
      if (ready) return
      try {
        if (code !== 0) throw Error('任务服务不可用，请检查插件配置。')
        resolve(JSON.parse(output))
      } catch (e) {
        reject(e)
      }
    })
    proc.stdin.write(JSON.stringify({ session, name, args, cwd, host }) + '\n')
    if (name !== 'taskflow_preview') proc.stdin.end()
  })
}
function local(req) {
  const addr = req.socket.remoteAddress
  return (
    ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(addr) &&
    /^(localhost|127\.0\.0\.1|\[::1\])(:[0-9]+)?$/i.test(req.headers.host || '')
  )
}
export function samePage(p, args) {
  const d = args.decision,
    obs = d?.dshObservation,
    r = p?.proof
  return !!(
    p &&
    p.proc.loaded &&
    p.state === 'requested' &&
    r &&
    p.run === args.run &&
    p.digest === d?.digest &&
    p.revision === args.revision &&
    p.previewId === obs?.previewId &&
    obs.source === 'host' &&
    ['before', 'steps', 'result'].every((k) => obs[k] === r[k])
  )
}
async function interact(p, args, signal) {
  if (
    !p ||
    p.run !== args.run ||
    p.previewId !== args.previewId ||
    p.digest !== args.digest ||
    p.revision !== args.revision ||
    p.state !== 'requested' ||
    !p.proc.loaded ||
    p.proc.exitCode !== null
  )
    return { ok: false, error: '候选已切换或页面未加载，请打开当前会话任务拓扑后查看右栏' }
  if (
    p.request ||
    !['click', 'observe'].includes(args.action) ||
    (args.action === 'click' && (!args.label?.trim() || args.label.length > 80))
  )
    return { ok: false, error: '请串行操作唯一可见按钮，传精确文字' }
  const id = randomBytes(16).toString('hex')
  if (args.action === 'click') p.proof = null
  const answer = await new Promise((resolve) => {
    const end = (value) => {
      clearTimeout(timer)
      p.request = null
      resolve(value)
    }
    const timer = setTimeout(() => end(null), 6800)
    p.request = { id, end }
    p.proc.stdin.write(JSON.stringify({ id, action: args.action, label: args.label }) + '\n')
  })
  if (signal.aborted || !answer || answer.error)
    return { ok: false, error: answer?.error || '未收到可见页面回执，不能验收' }
  if (args.action === 'observe')
    return { ok: true, before: answer.before, buttons: answer.buttons, verified: false }
  const { before, steps, result } = answer
  if (steps !== '点击 ' + args.label || !before || !result || before === result)
    return { ok: false, before, result, error: '未观察到可核对的文本变化，不能据此通过' }
  p.proof = { source: 'host', previewId: p.previewId, before, steps, result }
  return { ok: true, digest: p.digest, dshObservation: p.proof, verified: false }
}
export function apply(ctx) {
  const previews = new Map()
  const tools = declarations()
  const track = connect(ctx, invoke)
  for (const def of tools) {
    ctx.tools.register({
      ...def,
      host: 'independent',
      ...(def.name === 'taskflow_pm_context'
        ? {
            guidance: {
              section: 'taskflow.manager',
              order: 'TOOL_WORKFLOW',
              text: '用户要求 Taskflow、任务拓扑或明确指派并行开发时，由 DSH 主聊天担任项目经理，使用用户当前对话的语言回复。先用 taskflow_pm_context，按需用 pm_start、pm_commit 和 taskflow_delivery 推进到交付。经理负责规划、决策、集成和验收。并行开发优先 own=[] 将调查、开发和批量测试交给节点，等待统一摘要。需要命令用 Codex workspace，仅生成源码可用 source。仅用户明确给预算时传 targetCredits，按已上报用量核算。重大冲突登记 concerns 并复核真实调用方，未解决不得因测试通过而交付。默认仅经理对话可见。节点、调度与重试静默后台运行，勿拉起桌面、终端、其他聊天或浏览器。阻塞归纳给经理，不代点授权。仅用户明确要求可见验收时选 dsh: 目标，审阅静态候选后 taskflow_preview 仅准备预览，等用户在拓扑主动查看后，用 taskflow_interact 对同一右栏 observe 再 click，核对前后，原样提交 dshObservation；失败修复并重新预览，缺权限或无工具用 blocked，不可让人工或外部浏览器替代。dsh: 模型独立节点用 delivery=source。普通请求和明确子代理请求不触发。',
            },
          }
        : {}),
      timeoutMs: 550000,
      output: { schema: { type: 'string' }, render: (_args, text) => [{ type: 'text', text }] },
      async execute(args, exec) {
        const caller = exec.agent?.session
        if (!caller || caller.header?.parentSession) throw Error('仅当前 DSH 主对话可管理任务拓扑')
        const id = sessionKey(caller.id)
        const p = previews.get(id)
        const decision = args.decision
        if (def.name === 'taskflow_interact') {
          const check = await invoke(
            id,
            '__current',
            { run: args.run, revision: args.revision, digest: args.digest },
            exec.signal,
          )
          if (!check.ok || p !== previews.get(id))
            return JSON.stringify({ ok: false, error: '当前验收候选已变化' })
          return JSON.stringify(await interact(p, args, exec.signal))
        }
        if (decision?.dshObservation && !samePage(p, args))
          return JSON.stringify({
            ok: false,
            error: '需要本次右栏 taskflow_interact 返回的原始点击证据，观察或无关调用无效',
          })
        const main = turnUsage(caller).at(-1)
        const planning = ['taskflow_pm_context', 'taskflow_pm_start', 'taskflow_pm_propose'].includes(
          def.name,
        )
        const host = {
          models: planning ? await catalog(ctx.llm, exec.signal) : {},
          primary: main?.model || 'dsh:unknown',
          computerUse: ctx.tools.getAll().some((t) => t.name === 'cua_run_code'),
        }
        if (args.run && def.name !== 'taskflow_preview') await track(caller, args.run)
        const ans = await invoke(
          id,
          def.name,
          args,
          exec.signal,
          (proc, info) => {
            previews.get(id)?.proc.kill()
            const pending = {
              proc,
              previewId: info.previewId,

              run: args.run,
              revision: args.revision,
              url: info.url,
              digest: info.candidate,
              state: 'pending',
            }
            proc.page = (msg) => {
              if (pending.request?.id === msg.id) pending.request.end(msg)
            }
            previews.set(id, pending)
            proc.once('close', () => {
              if (previews.get(id) === pending) previews.delete(id)
            })
          },
          caller.header?.cwd,
          host,
        )
        const rid = ans.run || ans.data?.submitted?.run
        if (ans.ok && typeof rid === 'string') await track(caller, rid)
        if (
          ans.ok &&
          p &&
          p.run === args.run &&
          def.name === 'taskflow_pm_commit' &&
          (decision || args.files || args.route)
        )
          p.proc.kill()
        if (def.name === 'taskflow_delivery' && previews.get(id)?.run === args.run)
          ans.dshPreview = {
            state: previews.get(id).state,
            loaded: !!previews.get(id).proc.loaded,
            previewId: previews.get(id).previewId,
            verified: false,
          }
        return JSON.stringify(ans)
      },
    })
  }
  const route = (path, handler) =>
    ctx.webServer.register({
      kind: 'exact',
      auth: 'required',
      path,
      handler: async (req, res) => {
        res.setHeader('Cache-Control', 'no-store')
        res.setHeader('X-Content-Type-Options', 'nosniff')
        if (!local(req)) {
          res.writeHead(403)
          res.end()
          return
        }
        try {
          await handler(req, res)
        } catch {
          if (!res.headersSent) res.writeHead(500)
          res.end(JSON.stringify({ ok: false, error: 'DSH 会话或本机服务不可用' }))
        }
      },
    })
  const view = route('/taskflow-local/view', async (req, res) => {
    if (req.method !== 'GET') {
      res.writeHead(405)
      res.end()
      return
    }
    const html = await readFile(resolve(home, 'view/board.html'), 'utf8')
    res.setHeader('Content-Type', 'text/html;charset=utf-8')
    res.setHeader(
      'Content-Security-Policy',
      "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'",
    )
    res.end(html.replace('<head>', '<head><meta name="taskflow-dsh" content="1">'))
  })
  const rpc = route('/taskflow-local/request', async (req, res) => {
    res.setHeader('Content-Type', 'application/json')
    if (
      req.method !== 'POST' ||
      !req.headers['content-type']?.startsWith('application/json') ||
      req.headers['x-taskflow'] !== 'panel' ||
      (!(req.headers.origin === undefined && req.headers['x-taskflow-desktop'] === 'app') &&
        !['http://' + req.headers.host, 'https://' + req.headers.host].includes(req.headers.origin))
    ) {
      res.writeHead(403)
      res.end()
      return
    }
    const chunks = []
    let size = 0
    for await (const chunk of req) {
      size += chunk.length
      if (size > 480000) {
        res.writeHead(413)
        res.end()
        return
      }
      chunks.push(chunk)
    }
    const { session, query, ack } = JSON.parse(Buffer.concat(chunks).toString('utf8'))
    const id = sessionKey(session)
    const pending = previews.get(id)
    if (ack) {
      if (
        pending &&
        ack.previewId === pending.previewId &&
        ack.digest === pending.digest &&
        ack.run === pending.run &&
        ack.revision === pending.revision &&
        ['requested', 'unavailable'].includes(ack.state)
      )
        pending.state = ack.state
      res.end('{}')
      return
    }
    const result = await invoke(id, 'taskflow_panel', query)
    const run = result.data?.run
    if (
      query.op === 'status' &&
      pending &&
      pending === previews.get(id) &&
      pending.state === 'pending' &&
      run?.id === pending.run &&
      result.data.latest === pending.run &&
      run.status === 'running' &&
      run.tasks?.[run.final]?.awaitingValidation &&
      run.tasks[run.final].needsFix === pending.revision
    ) {
      const { url, digest, revision } = pending
      result.preview = { url, digest, revision, run: pending.run, previewId: pending.previewId }
    }
    res.end(JSON.stringify(result))
  })
  ctx.effect(
    () => () => {
      for (const p of previews.values()) p.proc.kill()
      previews.clear()
      view()
      rpc()
    },
    'taskflow host routes',
  )
}

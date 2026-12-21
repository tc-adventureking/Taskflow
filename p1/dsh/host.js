// The only provider boundary. No account material or host tools enter a node.
import { setTimeout as delay } from 'node:timers/promises'
const key = (p, m) => 'dsh:' + encodeURIComponent(p) + ':' + encodeURIComponent(m)
export async function catalog(llm, signal) {
  const result = {}
  if (!llm?.prepareCall) return result
  await Promise.all(
    llm.listProviders().map(async ({ id }) => {
      try {
        for (const row of await llm.listModels(id)) {
          const name = key(id, row.id)
          if (name.length >= 80 || row.provider !== id) continue
          const info = row.reasoning ? row : await llm.resolveModelInfo(id, row.id, signal)
          const efforts = info.reasoning?.efforts?.map((x) => x.id) || []
          result[name] = {
            efforts: efforts.length ? efforts : ['default'],
            delivery: 'source',
            provider: id,
            model: row.id,
          }
        }
      } catch {
        /* A provider without a usable catalog is not selectable. */
      }
    }),
  )
  return result
}
export function counts(u) {
  if (!u) return {}
  const {
    inputTokens: input,
    outputTokens: output,
    cacheReadTokens: cached,
    cacheWriteTokens: written = 0,
    totalTokens: total,
  } = u
  const ok = (n) => Number.isSafeInteger(n) && n >= 0
  if (![input, output, written].every(ok)) return {}
  if (cached == null)
    return ok(total) && total >= input + output + written
      ? { tokens: total, output, allInput: total - output }
      : { output }
  const tokens = input + output + cached + written
  return ok(cached) && (total == null || total === tokens)
    ? { tokens, input, output, cached, written, allInput: tokens - output }
    : {}
}
export function turnUsage(session) {
  const events = session.snapshotEvents?.() || []
  const start = events.findLastIndex((e) => e.type === 'turn/start')
  if (start < 0) return []
  let request = {}
  const rows = []
  for (const e of events.slice(start)) {
    const d = e.data || {}
    if (e.type === 'request/header') request = d.header?.config || d.config || d.request || d
    if (!['assistant/message', 'assistant/attempt'].includes(e.type)) continue
    const source = d.message?.source || d.source || {}
    const model = source.model || request.model,
      provider = source.provider || request.provider
    const streamUsage = (Array.isArray(d.stream) ? d.stream : d.stream?.records)?.findLast(
      (x) => x.chunk?.type === 'usage',
    )?.chunk?.usage
    rows.push({
      id: String(e.seq),
      requested: request.model,
      model,
      provider,
      failed: e.type === 'assistant/attempt',
      ...counts(d.usage || streamUsage),
    })
  }
  return rows
}
export async function generate(llm, job, signal) {
  const receipt = { id: job.id, requested: job.model, failed: true }
  let text = ''
  try {
    const [, provider, model] = job.model.split(':').map(decodeURIComponent)
    if (!(await llm.isModelInCatalog(provider, model))) return { receipt, error: 'DSH 型号不在当前目录' }
    const call = await llm.prepareCall(
      { provider, model, ...(job.effort === 'default' ? {} : { reasoningEffort: job.effort }) },
      signal,
    )
    const c = call.config
    Object.assign(receipt, {
      provider: c.provider,
      model: c.model,
      resolved: key(c.provider, c.model),
      effort: c.reasoningEffort || 'default',
    })
    if (receipt.resolved !== job.model || job.effort !== receipt.effort)
      return { receipt, error: 'DSH 路由型号或强度不符，未发送' }
    let finish
    for await (const chunk of call.stream({ ...c, signal, system: job.system, messages: job.messages })) {
      if (chunk.type === 'text-delta') text += chunk.text
      if (chunk.type === 'usage') Object.assign(receipt, counts(chunk.usage))
      if (chunk.type === 'finish') finish = chunk
      if (text.length > 400000) throw Error()
    }
    // DeepSeek replayState is a request echo, not independent server attestation.
    receipt.reported = finish?.responseModel ?? finish?.model ?? null
    const echo = finish?.replayState?.response?.model
    if ((receipt.reported && receipt.reported !== model) || (echo && echo !== model))
      return { receipt, error: 'DSH 模型回报不符，拒绝交付' }
    if (finish?.reason?.kind !== 'stop' || !text.trim())
      return { receipt, error: 'DSH 未正常完成，检查授权、额度和服务状态' }
    receipt.failed = false
    return { receipt, text }
  } catch {
    return { receipt, error: signal.aborted ? 'DSH 已取消' : 'DSH 调用失败，检查型号、授权和额度' }
  }
}
export function connect(ctx, invoke) {
  const sessions = new Map(),
    running = new Map()
  async function meter(session, run) {
    const rows = turnUsage(session)
    if (run && rows.length) await invoke(session.id, '__meter', { run, rows })
  }
  ctx.on('session/event', (session, event) => {
    const run = sessions.get(session.id)
    if (!run || event.type !== 'turn/end') return
    sessions.delete(session.id)
    void meter(session, run).catch(() => {})
  })
  async function pump(id, run, signal) {
    const send = (response) => invoke(id, '__jobs', { run, response }, signal)
    const tasks = new Map()
    try {
      while (!signal.aborted) {
        const info = await send()
        if (!info.active) break
        for (const job of info.jobs) {
          const controller = new AbortController()
          tasks.set(job.id, controller)
          void generate(
            ctx.llm,
            job,
            AbortSignal.any([controller.signal, signal, AbortSignal.timeout(480000)]),
          )
            .then(send)
            .catch(() => {})
            .finally(() => tasks.delete(job.id))
        }
        for (const [k, v] of tasks) if (!info.live.includes(k)) v.abort()
        await delay(650, undefined, { signal })
      }
    } finally {
      for (const v of tasks.values()) v.abort()
    }
  }
  ctx.effect(
    () => () => {
      for (const c of running.values()) c.abort()
      sessions.clear()
    },
    'taskflow isolated requests',
  )
  return async (session, run) => {
    if (!run) return
    sessions.set(session.id, run)
    if (!running.has(run)) {
      const controller = new AbortController()
      running.set(run, controller)
      void pump(session.id, run, controller.signal)
        .catch(() => {})
        .finally(() => running.delete(run))
    }
    await meter(session, run).catch(() => {})
  }
}

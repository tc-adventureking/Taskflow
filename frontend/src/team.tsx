import { Bot, ChevronDown } from 'lucide-react'
import type { Run, Task, Row } from './bridge'
import { hostInfo } from './bridge'

import dragon from './avatars/dragon.png?inline'
import whale from './avatars/whale.png?inline'
export const labels: Record<string, string> = {
  waiting: '等待前置',
  ready: '就绪',
  running: '执行中',
  review: '待验收',
  held: '已挂起',
  done: '已通过',
  failed: '失败',
  blocked: '已阻塞',
  paused: '已暂停',
  cancelled: '已停止',
  interrupted: '已中断',
  stopping: '停止中',
  delivered: '已交付',
  draft: '编辑中',
}

export function modelOf(n: Task, run?: Run | null) {
  if (n.mode === 'merge') return ''
  if (n.mode === 'pm')
    return (
      run?.charges?.pm?.model ||
      run?.unified?.rows
        .slice()
        .reverse()
        .find((x) => x.role === '经理' && x.model)?.model ||
      hostInfo.usage?.model ||
      ''
    )
  const t = run?.tasks[n.id]
  const r = run?.unified?.rows
    .slice()
    .reverse()
    .find((x) => x.role === n.id + ' · ' + t?.attempt)
  return r?.reported || r?.model || t?.model || n.model || ''
}
function family(model: string) {
  const name = model.toLowerCase().split(/[:/]/).at(-1) || ''
  if (/^gpt(?:$|[-._0-9])/.test(name)) return 'gpt'
  if (/^deepseek(?:$|[-._0-9])/.test(name)) return 'deepseek'
  return 'neutral'
}
export function Avatar({ model, size = 32 }: { model: string; size?: number }) {
  const kind = family(model)
  return (
    <span
      className="face"
      title={model || '未指定模型'}
      data-family={kind}
      style={{ width: size, height: size }}
    >
      {kind === 'neutral' ? (
        <Bot size={size * 0.62} />
      ) : (
        <img src={kind === 'gpt' ? dragon : whale} alt={kind === 'gpt' ? '龙娘' : '鲸娘'} draggable={false} />
      )}
    </span>
  )
}
export function role(n: Task) {
  return (
    n.role ||
    (n.mode === 'pm' ? '项目经理' : n.mode === 'merge' ? '本地合并' : n.mode === 'codex' ? '开发' : '执行')
  )
}
export function identity(n: Task, run?: Run | null) {
  const t = run?.tasks[n.id],
    m = modelOf(n, run)
  if (n.mode === 'merge') return '无模型调用'
  if (n.mode === 'pm') return m || '原生主会话'
  return m
    ? (!t?.attempt ? '计划 · ' : '') + m + (t?.effort || n.effort ? ' · ' + (t?.effort || n.effort) : '')
    : t?.local ? '本地执行' : '型号未知'
}
export function progress(n: Task, rows: Record<string, Row>) {
  const t = rows[n.id],
    s = t?.status || 'draft'
  if (t?.needsRecovery) return '待接管'
  if (t?.awaitingValidation) return '待经理验证'
  const pending = n.needs.filter((d) => rows[d]?.status !== 'done')
  if (pending.length && ['blocked', 'waiting'].includes(s))
    return (s === 'blocked' ? '阻塞 · ' : '等待 ') + pending.join('、')
  return labels[s] || s
}
export function Roster({ run, pick, selected }: { run: Run; pick: (id: string) => void; selected: string }) {
  const ns = run.plan.nodes,
    rows = run.tasks,
    active = ns.filter((n) => rows[n.id]?.status === 'running').length
  const blocked = ns.filter(
    (n) => ['failed', 'blocked'].includes(rows[n.id]?.status) || rows[n.id]?.needsRecovery,
  ).length
  return (
    <details className="roster" aria-label="并行 · 任务拓扑">
      <summary>
        <span className="stack">
          {ns.slice(0, 4).map((n) => (
            <Avatar key={n.id} model={modelOf(n, run)} size={24} />
          ))}
        </span>
        <strong>团队 · {ns.length} 节点</strong>
        <small>
          {active} 执行中{blocked > 0 && <em> · {blocked} 异常</em>}
        </small>
        <ChevronDown size={14} />
      </summary>
      <div>
        {ns.map((n) => (
          <button
            key={n.id}
            aria-current={n.id === selected}
            onClick={() => pick(n.id)}
            title={n.title + ' · ' + identity(n, run) + ' · ' + progress(n, rows)}
          >
            <Avatar model={modelOf(n, run)} />
            <span>
              <strong>
                {n.id} · {role(n)}
              </strong>
              <small>{identity(n, run)}</small>
            </span>
            <b className={'status ' + rows[n.id]?.status}>{progress(n, rows)}</b>
          </button>
        ))}
      </div>
    </details>
  )
}

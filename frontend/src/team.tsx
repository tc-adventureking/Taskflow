import { Bot, ChevronDown, Monitor, UserRound } from 'lucide-react'
import type { Run, Task, Row } from './bridge'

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
  if (n.mode === 'merge' || n.mode === 'local' || run?.tasks[n.id]?.local) return ''
  if (n.mode === 'pm') return run?.sessionModel || ''
  return run?.tasks[n.id]?.model || n.model || ''
}
function family(model: string) {
  const name = model.toLowerCase().split(/[:/]/).at(-1) || ''
  if (/^gpt(?:$|[-._0-9])/.test(name)) return 'gpt'
  if (/^deepseek(?:$|[-._0-9])/.test(name)) return 'deepseek'
  return 'neutral'
}
function Avatar({ model, lane, label, size = 32 }: { model: string; lane: 'host'|'local'|'worker'; label: string; size?: number }) {
  const kind = family(model)
  const Neutral = lane==='host'?UserRound:lane==='local'?Monitor:Bot
  return (
    <span
      className="face"
      title={label}
      data-lane={lane}
      data-family={kind}
      style={{ width: size, height: size }}
    >
      {kind === 'neutral' ? (
        <Neutral size={size * 0.62} aria-hidden />
      ) : (
        <img src={kind === 'gpt' ? dragon : whale} alt="" draggable={false} />
      )}
    </span>
  )
}
function laneOf(n: Task, run?: Run | null) {
  return n.mode==='pm'?'host':n.mode==='merge'||n.mode==='local'||run?.tasks[n.id]?.local?'local':'worker'
}
export function NodeAvatar({ node, run, size }: {node:Task;run?:Run|null;size?:number}) {
  return <Avatar model={modelOf(node, run)} label={identity(node, run)} lane={laneOf(node, run)} size={size}/>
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
  if (laneOf(n,run)==='host') return m ? '主会话最近使用 · '+m : '当前主会话 · 模型未上报'
  if (laneOf(n,run)==='local') return '本地执行 · 无独立模型'
  const effort=t?.model?t.effort:n.effort
  if (!m && n.provider==='codex') return 'Codex 独立会话'+(effort?' · '+effort:'')
  return m ? (t?.model?'节点路由 · ':'计划模型 · ')+m+(effort?' · '+effort:'') : '节点模型未上报'
}
export function executionLabel(n: Task, run?: Run | null) {
  const lane=laneOf(n,run)
  return lane==='host'?'主会话':lane==='local'?'本地执行':n.provider==='codex'?'Codex 会话':n.provider==='agent'?'多轮代理':'模型节点'
}
export function taskTitle(n:Task){return n.title?.trim()||n.id}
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
  // The main session is one actor even when many nodes are handled by it.
  const faces=ns.filter((n,i)=>laneOf(n,run)!=='host'||ns.findIndex(x=>laneOf(x,run)==='host')===i)
  return (
    <details className="roster" aria-label="并行 · 任务拓扑">
      <summary>
        <span className="stack">
          {faces.slice(0, 4).map((n) => (
            <NodeAvatar key={n.id} node={n} run={run} size={24} />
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
            title={taskTitle(n)+' · '+n.id+' · ' + identity(n, run) + ' · ' + progress(n, rows)}
          >
            <NodeAvatar node={n} run={run} />
            <span>
              <strong>
                {taskTitle(n)} · {role(n)}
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

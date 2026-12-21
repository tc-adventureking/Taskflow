import { useState } from 'react'
import { Avatar, modelOf } from './team'
import type { Run } from './bridge'

export type Entry = {
  seq: number
  at: number
  kind: string
  sender: string
  target: string
  text: string
  attempt?: number
  received?: boolean
  expired?: boolean
  via?: string
  receivedAt?: number
  recipientAttempt?: number
  replyTo?: number
  messageId?: number
  status?: string
  code?: number
}
const labels: Record<string, string> = {
  request: '项目需求',
  plan: '计划',
  assignment: '分派',
  progress: '进度',
  reply: '回复',
  peer: '消息',
  handoff: '前置交付',
  artifact: '提交',
  files: '文件变更',
  workspace: '工作区文件',
  command: '命令',
  stopped: '中止',
}

export function Journal({
  run,
  id,
  all,
  change,
}: {
  run: Run
  id: string
  all: boolean
  change: (x: boolean) => void
}) {
  const [filter, setFilter] = useState('')
  const [peers, onlyPeers] = useState(false)
  const messages = new Map((run.dialogue || []).filter((m) => m.messageId).map((m) => [m.messageId, m]))
  const items = (run.dialogue || []).filter(
    (m) =>
      (!peers || m.kind === 'peer') &&
      (all || m.sender === id || m.target === id) &&
      [m.sender, m.target, m.text].join(' ').toLowerCase().includes(filter.toLowerCase()),
  )
  return (
    <section className="journal-pane">
      <div className="journal-controls">
        <button aria-pressed={!all} onClick={() => change(false)}>
          {id} 交流
        </button>
        <button aria-pressed={all} onClick={() => change(true)}>
          全流程
        </button>
        <button aria-pressed={peers} onClick={() => onlyPeers(!peers)}>
          仅成员直信
        </button>
        <input
          type="search"
          aria-label="查找交流记录"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="搜索任务编号或回复"
        />
      </div>
      <div className="scroll journal-list">
        {peers && <small>节点按需取件。源码模式仅在启动时收件，无法回复。取件不代表采纳。</small>}
        {!items.length && <p>{filter ? '没有匹配记录' : '尚无公开交流。任务启动后会在这里显示。'}</p>}
        {items.map((m) => {
          const node = run.plan.nodes.find((n) => n.id === m.sender)
          const parent = m.replyTo ? messages.get(m.replyTo) : null
          const body = <p>{m.text}</p>
          const fold = ['artifact', 'handoff', 'command'].includes(m.kind) || m.text.length > 650
          return (
            <article key={m.seq} className={'journal-item ' + m.kind}>
              <div>
                {node && (
                  <Avatar
                    size={24}
                    model={
                      m.attempt && m.attempt !== run.tasks[node.id]?.attempt
                        ? run.tasks[node.id]?.previous?.find((t) => t.attempt === m.attempt)?.model || ''
                        : modelOf(node, run)
                    }
                  />
                )}
                <b>
                  {m.sender} → {m.target}
                </b>
                <time>{new Date(m.at).toLocaleTimeString('zh-CN', { hour12: false })}</time>
              </div>
              <small>
                {labels[m.kind] || m.kind}
                {m.attempt ? ' · 第 ' + m.attempt + ' 次' : ''}
                {m.kind === 'peer' && (
                  <>
                    {m.messageId ? ' #' + m.messageId : ''}
                    {m.recipientAttempt ? ' → 第 ' + m.recipientAttempt + ' 次' : ''}
                    {m.received
                      ? m.via === 'prompt'
                        ? ' · 启动已取件'
                        : ' · 已取件'
                      : m.expired
                        ? ' · 已失效'
                        : ' · 未取件'}
                    {m.receivedAt
                      ? ' ' + new Date(m.receivedAt).toLocaleTimeString('zh-CN', { hour12: false })
                      : ''}
                  </>
                )}
                {m.status === 'failed' ? ' · 失败' : m.status === 'completed' ? ' · 完成' : ''}
                {m.code != null ? ' · 退出码 ' + m.code : ''}
              </small>
              {m.replyTo && (
                <blockquote>
                  回复 #{m.replyTo} {parent?.sender} · {parent?.text.slice(0, 80) || '原消息不可用'}
                </blockquote>
              )}
              {fold ? (
                <details>
                  <summary>
                    {m.text.slice(0, 50)}
                    {m.text.length > 50 ? '…' : ''}
                  </summary>
                  {body}
                </details>
              ) : (
                body
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}

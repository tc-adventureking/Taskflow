import { useState } from 'react'
import { Activity, Check, ChevronRight, GitBranch, MessageCircle, Terminal, Workflow } from 'lucide-react'
import './session.css'
import { host } from './bridge'

type PublicEvent = { kind: string; at?: string; body: string; status?: string }
export type Native = {
  state: string
  model?: string
  turns?: number
  tools?: number
  turnTokens?: number
  tokens?: number
  question?: string
  updated?: string
  agents?: { label: string; status: string }[]
  events?: PublicEvent[]
}
const states: Record<string, string> = {
  active: '进行中',
  idle: '本轮已结束',
  stopped: '已停止',
  waiting: '等待消息',
  unavailable: '等待读取',
}
const kinds: Record<string, string> = {
  user: '你',
  reply: 'Codex 回复',
  progress: '进度',
  tool: '工具',
  files: '文件',
  agent: '原生子 Agent',
  plan: '计划',
  turn: '对话',
}
const stamp = (s?: string) => (s ? new Date(s).toLocaleTimeString('zh-CN', { hour12: false }) : '')
const number = (n?: number) => (n == null ? '—' : n.toLocaleString('en-US'))

export function SessionLine({ data, open }: { data: Native; open: () => void }) {
  const latest = data.events?.at(-1)
  return (
    <button className="live-line" onClick={open} aria-label="查看本会话动态">
      <span className={'live-state ' + data.state}>
        <i />
        {states[data.state]}
      </span>
      <span>{data.question || latest?.body || '当前 Codex 对话'}</span>
      {data.tools != null && <small>{number(data.tools)} 次工具调用</small>}
      <ChevronRight />
    </button>
  )
}
export function SessionView({
  data,
  scope,
  openGraph,
  hasOffer,
  hasRun,
  issue,
}: {
  data?: Native
  scope?: string
  openGraph: () => void
  hasOffer: boolean
  hasRun: boolean
  issue: string
}) {
  const [filter, change] = useState('全部')
  const events = (data?.events || [])
    .filter(
      (e) =>
        filter === '全部' ||
        (filter === '回复'
          ? ['progress', 'reply', 'user'].includes(e.kind)
          : ['files', 'tool', 'agent', 'plan'].includes(e.kind)),
    )
    .reverse()
  const agents = data?.agents || []
  const unavailable = !data || data.state === 'unavailable'
  return (
    <div className="session-view" data-scope={scope}>
      <section className="current-summary">
        <div className="session-line">
          <span className={'live-state ' + data?.state}>
            <i />
            {states[data?.state || 'waiting']}
          </span>
          <span>{data?.model || (host === 'DSH' ? 'DSH' : 'Codex')}</span>
          <small title="本机对话标识">{scope?.slice(0, 8)}</small>
        </div>
        <h1>{data?.question || (host === 'DSH' ? '当前 DSH 对话' : '当前 Codex 对话')}</h1>
        {!unavailable && (
          <div className="session-counts">
            <div>
              <small>对话轮次</small>
              <strong>{number(data?.turns)}</strong>
            </div>
            <div>
              <small>本轮工具</small>
              <strong>{number(data?.tools)}</strong>
            </div>
            <div title={'会话累计上报 ' + number(data?.tokens) + ' Tokens'}>
              <small>{data?.turnTokens != null ? '本轮' : '累计'} Tokens</small>
              <strong>{number(data?.turnTokens ?? data?.tokens)}</strong>
            </div>
          </div>
        )}
        {unavailable && <p>{host === 'DSH' ? '主聊天用量请在 DSH 查看。' : '暂时没有读到这条会话的本机活动。面板会自动重试。'}</p>}
        {issue && <p role="alert">{issue}</p>}
        <div className="session-line route-row">
          <Workflow />
          <span>{hasOffer ? '并行 · 计划待确认' : hasRun ? '并行 · 任务拓扑' : '并行 · 暂无任务图'}</span>
          {(hasOffer || hasRun) && (
            <button className="primary" onClick={openGraph}>
              {hasOffer ? '查看提案' : '查看拓扑'}
              <ChevronRight />
            </button>
          )}
        </div>
        {!hasOffer && !hasRun && (
          <small>{host === 'DSH' ? '在聊天中说「使用 Taskflow 并行处理」。' : '在聊天中说「并行处理」创建拓扑。'}</small>
        )}
      </section>
      <section className="session-stream">
        {agents.length > 0 && (
          <div className="session-agents">
            <b>
              <GitBranch /> 原生子 Agent · 本轮
            </b>
            {agents.map((a, i) => (
              <div key={i}>
                <span>{a.label}</span>
                <small>
                  {(
                    {
                      running: '运行中',
                      completed: '已完成',
                      failed: '失败',
                      pendingInit: '待启动',
                    } as Record<string, string>
                  )[a.status] || a.status}
                </small>
              </div>
            ))}
          </div>
        )}
        <div className="session-line stream-head">
          <Activity />
          <b>会话动态</b>
          <div>
            {['全部', '回复', '工具'].map((s) => (
              <button key={s} aria-pressed={s === filter} onClick={() => change(s)}>
                {s}
              </button>
            ))}
          </div>
        </div>
        <div className="session-feed">
          {!events.length && <p>暂无匹配的活动</p>}
          {events.map((e, i) => (
            <article key={(e.at || '') + i} className={'activity-' + e.kind}>
              <span>
                {e.kind === 'tool' || e.kind === 'files' ? (
                  <Terminal />
                ) : e.kind === 'turn' ? (
                  <Check />
                ) : (
                  <MessageCircle />
                )}
              </span>
              <div>
                <small>
                  {kinds[e.kind] || '消息'}
                  {e.status === 'failed' ? ' · 失败' : ''} <time>{stamp(e.at)}</time>
                </small>
                <p>{e.body}</p>
              </div>
            </article>
          ))}
        </div>
      </section>
    </div>
  )
}

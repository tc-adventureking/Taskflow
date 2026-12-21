import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp,
  Plus,
  MessageCircle,
  NotebookText,
  GitFork,
  ChevronRight,
  LoaderCircle,
  CornerDownRight,
  CheckCircle2,
  X,
} from 'lucide-react'
import type { Manager, Run, Proposal } from './bridge'
import './manager.css'
type Props = {
  manager: Manager
  run: Run | null
  live: boolean
  busy: boolean
  history: boolean
  quote: string
  clear: () => void
  send: (text: string) => Promise<boolean | undefined>
  reset: () => void
  preview: (q: Proposal) => void
  openNode: (id: string) => void
  hide: () => void
}
const suggestions = ['帮我拆解一个新项目', '汇报当前进度和阻塞', '整理交付验收清单']
export function ManagerChat({
  manager,
  run,
  live,
  busy,
  history,
  quote,
  clear,
  send,
  reset,
  preview,
  openNode,
  hide,
}: Props) {
  const [text, change] = useState(''),
    [notes, setNotes] = useState(false)
  const scroller = useRef<HTMLDivElement>(null),
    input = useRef<HTMLTextAreaElement>(null)
  const { pending, messages, memory, proposal: q } = manager
  const review = run?.plan.nodes.find((n) =>
    ['review', 'held', 'failed'].includes(run.tasks[n.id]?.status),
  )
  const valid = q && q.id !== run?.applied && q.run === (run?.id || null) && !history
  const blocked = !!pending || busy || history
  useEffect(() => {
    const box = scroller.current
    if (box) box.scrollTop = box.scrollHeight
  }, [manager.seq, pending?.id, notes, run?.status])
  useEffect(() => {
    if (quote) {
      setNotes(false)
      input.current?.focus()
    }
  }, [quote])
  async function submit() {
    const value = text.trim()
    if (!value || blocked) return
    const ok = await send((quote ? '关于 ' + quote + '，' : '') + value)
    if (ok) {
      clear()
      change('')
      setNotes(false)
    }
  }
  return (
    <section className="pm" aria-label="产品经理对话">
      <div className="pm-top">
        <span className="avatar">
          <MessageCircle />
        </span>
        <div>
          <strong>产品经理</strong>
          <small>{live ? '项目对话 · 本机保存' : '项目对话 · 实测回放'}</small>
        </div>
        <div className="grow" />
        <button title="项目备忘" aria-pressed={notes} onClick={() => setNotes(!notes)}>
          <NotebookText />
        </button>
        {live && (
          <button title="新建产品对话" disabled={blocked} onClick={reset}>
            <Plus />
          </button>
        )}
        <button title="收起产品经理" onClick={hide}>
          <X />
        </button>
      </div>
      {notes ? (
        <div className="pm-notes">
          <b>项目备忘</b>
          <p>{memory || '确认的目标、约束和重要决定会保存在这里。'}</p>
          <small>产品经理每次回复后更新。进度以当前任务图为准。</small>
          <button onClick={() => setNotes(false)}>返回对话</button>
        </div>
      ) : (
        <div className="pm-feed" ref={scroller} aria-live="polite">
          {!messages.length && (
            <div className="welcome">
              <h2>想交付什么？</h2>
              <p>告诉我目标和限制，我来拆分任务、安排依赖。你看过方案后再启动团队。</p>
              {suggestions.map((x) => (
                <button
                  key={x}
                  disabled={blocked}
                  onClick={() => {
                    change(x + (x === suggestions[0] ? '，目标是' : ''))
                    input.current?.focus()
                  }}
                >
                  {x}
                  <ChevronRight />
                </button>
              ))}
            </div>
          )}
          {messages.map((m, i) => (
            <div className={'bubble ' + (m.role === 'pm' ? 'frompm' : 'user')} key={m.at + '-' + i}>
              <span>
                {m.role === 'pm' ? '产品经理' : '你'} ·{' '}
                {new Date(m.at).toLocaleTimeString('zh-CN', {
                  hour: '2-digit',
                  minute: '2-digit',
                  hour12: false,
                })}
              </span>
              <p>{m.text}</p>
            </div>
          ))}
          {pending && (
            <div className="thinking">
              <LoaderCircle />
              正在梳理需求和任务依赖…
            </div>
          )}
          {valid && (
            <button className="proposal" onClick={() => preview(q)}>
              <GitFork />
              <div>
                <b>
                  {q.mode === 'new' ? '新流程提案' : '变更提案'} · {q.plan.nodes.length} 个任务
                </b>
                <small>{q.plan.name}</small>
              </div>
              <ChevronRight />
            </button>
          )}
          {!history && run && review && (
            <button className="pm-note" onClick={() => openNode(review.id)}>
              <CornerDownRight />
              {review.id} ·{' '}
              {run.tasks[review.id].status === 'review'
                ? '请验收'
                : run.tasks[review.id].status === 'held'
                  ? '已挂起'
                  : '需处理'}{' '}
              · {review.title}
            </button>
          )}
          {!history && run?.status === 'delivered' && messages.length > 0 && !valid && !pending && (
            <button className="pm-note complete" onClick={() => openNode(run.final)}>
              <CheckCircle2 />
              {run.plan.nodes.length} 个任务已通过 · 查看交付
            </button>
          )}
        </div>
      )}
      {live && (
        <div className="composer">
          {quote && (
            <button className="quoted" onClick={clear}>
              {quote}
              <X />
            </button>
          )}
          <textarea
            ref={input}
            aria-label="发给产品经理"
            maxLength={4600}
            placeholder={
              history
                ? '切回最近运行后可以对话'
                : quote
                  ? '请产品经理调整这个任务…'
                  : '说说你的需求，或询问进度…'
            }
            disabled={blocked}
            rows={3}
            value={text}
            onChange={(e) => change(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault()
                void submit()
              }
            }}
          />
          <div>
            <small>发送会使用 Codex 额度</small>
            <button
              className="primary"
              title="发送给产品经理"
              aria-label="发送给产品经理"
              disabled={blocked || !text.trim()}
              onClick={submit}
            >
              <ArrowUp />
            </button>
          </div>
        </div>
      )}
    </section>
  )
}

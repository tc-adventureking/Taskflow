import 'reflect-metadata'
import React, { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  EditorRenderer,
  FreeLayoutEditorProvider,
  WorkflowNodeRenderer,
  type FreeLayoutProps,
  type FreeLayoutPluginContext,
  type WorkflowNodeProps,
} from '@flowgram.ai/free-layout-editor'
import '@flowgram.ai/free-layout-editor/index.css'
import {
  ArrowLeft,
  Workflow,
  Play,
  Check,
  Clock,
  Pause,
  Lock,
  RefreshCw,
  Plus,
  Minus,
  Maximize2,
  FileText,
  CircleStop,
  Trash2,
  GitMerge,
  SquarePen,
  LoaderCircle,
  Download,
  Clipboard,
  RotateCcw,
  X,
  History,
  Box,
} from 'lucide-react'
import { Conversation, ConversationContent } from './elements/conversation'
import { host, request, type Row, type Run, type Plan, type Task, type Snapshot } from './bridge'
import { MessageCircle, ShieldCheck, CornerDownRight } from 'lucide-react'
import type { Proposal } from './bridge'
import template from './template.json'
import './style.css'
import { NodeCost, UsagePanel, CostLine, countTokens } from './budget'
import { ManagerChat } from './manager'
import { Journal } from './journal'
import { SessionLine, SessionView } from './session'

import { Avatar, Roster, identity, labels, modelOf, NodeUsage, progress, role } from './team'
import './team.css'
const live = host !== '离线查看'
const nativePM = host === 'Codex' || host === 'DSH'
const active = (s: string) => ['running', 'paused', 'review', 'held', 'stopping'].includes(s)
function time(t: number) {
  return new Date(t).toLocaleTimeString('zh-CN', { hour12: false })
}
function sec(t: number) {
  return (t / 1000).toFixed(1) + ' 秒'
}
function saveFile(name: string, text: string) {
  const u = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = u
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(u), 2000)
}
function ends(ns: Task[]) {
  return ns.filter((n) => !ns.some((d) => d.needs.includes(n.id)))
}
function levels(nodes: Task[]) {
  const rank = new Map<string, number>()
  for (let i = 0; i < nodes.length; i++)
    for (const n of nodes) {
      if (!rank.has(n.id) && n.needs.every((x) => rank.has(x)))
        rank.set(n.id, Math.max(0, ...n.needs.map((x) => rank.get(x)! + 1)))
    }
  return rank
}
function issue(p: Plan) {
  if (!p.name.trim() || !p.nodes.length || p.nodes.some((n) => !n.title.trim() || !n.task.trim()))
    return '请填好流程名称、任务标题和任务说明'
  if (levels(p.nodes).size !== p.nodes.length) return '依赖成环或缺失，请调整前置任务'
  if (ends(p.nodes).length !== 1) return '请将所有分支汇合到一个最终交付任务'
  return ''
}
const ui = createContext({
  run: null as Run | null,
  ns: [] as Task[],
  rows: {} as Record<string, Row>,
  pick: (x: string) => {},
  selected: '',
  final: '',
  edit: false,
})
function Card({ node }: WorkflowNodeProps) {
  const { ns, rows, pick, selected, run, edit } = useContext(ui)
  const n = ns.find((t) => t.id === node.id)
  if (!n) return null
  const model = modelOf(n, run)
  const t = rows[n.id],
    cost = !edit && t?.budget?.tokens != null ? t.budget : null,
    state = t?.status || 'draft',
    done = n.needs.filter((d) => rows[d]?.status === 'done').length
  const modelLabel = model
    ? (!t?.attempt && n.mode !== 'pm' ? '计划 · ' : '') + model.split(':').at(-1)
    : n.mode === 'pm'
      ? '当前会话'
      : n.mode === 'merge'
        ? '合并'
        : '型号未知'
  function detail() {
    if (n?.mode === 'pm') return '当前主会话'
    if (edit) return '新节点'
    if (t?.reused) return '复用交付'
    if (t?.local) return '本地执行'
    if (cost) return (cost.partial ? '≥ ' : '') + countTokens(cost.tokens) + ' Tokens'
    if (t?.tokens != null) return countTokens(t.tokens) + ' Tokens'
    if (state === 'done') return '用量未上报'
    if (t?.pid) return 'PID ' + t.pid
    if (t?.attempt) return '第 ' + t.attempt + ' 次'
    if (n?.needs.length) return done + ' / ' + n.needs.length
    return ['ready', 'waiting'].includes(state) ? '等待启动' : ''
  }
  const Icon =
    state === 'running'
      ? LoaderCircle
      : state === 'done'
        ? Check
        : state === 'blocked' || state === 'waiting'
          ? Lock
          : state === 'failed'
            ? X
            : n.needs.length > 1
              ? GitMerge
              : Box
  return (
    <WorkflowNodeRenderer node={node} className="wrap">
      <button
        data-node={n.id}
        className={'card ' + state + (cost ? ' has-cost' : '') + (selected === n.id ? ' selected' : '')}
        onClick={() => pick(n.id)}
      >
        <div className="ct">
          <Avatar model={model} />
          <span className="member-name" title={identity(n, run)}>
            <b>{role(n)}</b>
            <small>{modelLabel}</small>
          </span>
          <em>{n.id}</em>
          <i>
            <Icon size={15} />
          </i>
        </div>
        <strong title={n.title}>{n.title || '未命名'}</strong>
        <div className="cb">
          <b>{edit ? (n.needs.length ? n.needs.length + ' 个前置' : '可先执行') : progress(n, rows)}</b>
          <span>{detail()}</span>
        </div>
        {cost &&
          (n.mode === 'pm' ? (
            <div className="node-cost">
              <span>项目经理</span>
              <span>用量另计</span>
            </div>
          ) : (
            <NodeCost b={cost} />
          ))}
      </button>
    </WorkflowNodeRenderer>
  )
}
function Edges({ host }: { host: React.RefObject<HTMLDivElement | null> }) {
  const { ns, rows, selected, edit } = useContext(ui)
  const paths = useRef<SVGSVGElement>(null)
  useEffect(() => {
    const panel = host.current,
      svg = paths.current
    if (!panel || !svg) return
    let frame = 0
    const paint = () => {
      const base = panel.getBoundingClientRect()
      const map = new Map(
        Array.from(panel.querySelectorAll<HTMLElement>('[data-node]'), (e) => [
          e.dataset.node,
          e.getBoundingClientRect(),
        ]),
      )
      for (const path of svg.querySelectorAll<SVGPathElement>('[data-from]')) {
        const a = map.get(path.dataset.from),
          b = map.get(path.dataset.to)
        if (!a || !b) continue
        const dx = b.x - a.x,
          dy = b.y - a.y
        const across = Math.abs(dx) >= a.width * 0.88 || Math.abs(dy) < a.height
        const startX = a.x - base.x + a.width / 2 + (across ? (Math.sign(dx) * a.width) / 2 : 0)
        const ports = ns.find((n) => n.id === path.dataset.to)?.needs || []
        const shift =
          (ports.indexOf(path.dataset.from!) - (ports.length - 1) / 2) *
          Math.min(24, ((across ? b.height : b.width) * 0.7) / Math.max(1, ports.length))
        const endX =
          b.x - base.x + b.width / 2 + (across ? 0 : shift) - (across ? Math.sign(dx) * (b.width / 2 + 4) : 0)
        const startY = a.y - base.y + a.height / 2 + (across ? 0 : (Math.sign(dy) * a.height) / 2)
        const endY =
          b.y -
          base.y +
          b.height / 2 +
          (across ? shift : 0) -
          (across ? 0 : Math.sign(dy) * (b.height / 2 + 4))
        const cX = (endX + startX) / 2,
          cY = (endY + startY) / 2
        const curve = across
          ? 'M' +
            startX +
            ' ' +
            startY +
            ' C' +
            cX +
            ' ' +
            startY +
            ' ' +
            cX +
            ' ' +
            endY +
            ' ' +
            endX +
            ' ' +
            endY
          : 'M' +
            startX +
            ' ' +
            startY +
            ' C' +
            startX +
            ' ' +
            cY +
            ' ' +
            endX +
            ' ' +
            cY +
            ' ' +
            endX +
            ' ' +
            endY
        // Route long handoffs around intermediate ranks, leaving short links curved.
        const between = [...map.values()].filter(
          (r) =>
            r !== a &&
            r !== b &&
            (across ? r.left > a.right && r.right < b.left : r.top > a.bottom && r.bottom < b.top),
        )
        let d = curve
        if (between.length) {
          const left = Math.min(...between.map((r) => (across ? r.top - base.top : r.left - base.left))) - 13
          const right =
            Math.max(...between.map((r) => (across ? r.bottom - base.top : r.right - base.left))) + 13
          const lane = (across ? startY : startX) < (left + right) / 2 ? left : right
          const gap = Math.max(7, Math.min(16, a.width * 0.065))
          d = across
            ? `M${startX} ${startY} C${startX + gap} ${startY} ${startX + gap} ${lane} ${startX + 2 * gap} ${lane} H${endX - 2 * gap} Q${endX - gap} ${lane} ${endX - gap} ${lane + Math.sign(endY - lane) * gap} V${endY} H${endX}`
            : `M${startX} ${startY} C${startX} ${startY + gap} ${lane} ${startY + gap} ${lane} ${startY + 2 * gap} V${endY - gap} H${endX} V${endY}`
        }
        if (path.getAttribute('d') !== d) path.setAttribute('d', d)
      }
    }
    const update = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(paint)
    }
    const observer = new MutationObserver(update)
    observer.observe(panel.querySelector('.editor') || panel, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ['style', 'class'],
    })
    const ro = new ResizeObserver(update)
    ro.observe(panel)
    update()
    return () => {
      observer.disconnect()
      ro.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [host, ns])
  return (
    <svg className="edges" ref={paths}>
      {['#a3b4c5', '#0c9587', '#4263de'].map((c, i) => (
        <defs key={i}>
          <marker id={'arrow' + i} markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
            <path d="M0,0 L7,3.5 L0,7 L1.7,3.5Z" fill={c} />
          </marker>
        </defs>
      ))}
      {ns.flatMap((n) =>
        n.needs.map((k) => {
          const i = rows[k]?.status === 'done' ? 1 : edit && (n.id === selected || k === selected) ? 2 : 0
          return (
            <path
              key={k + '-' + n.id}
              data-from={k}
              data-to={n.id}
              fill="none"
              stroke={['#a3b4c5', '#0c9587', '#4263de'][i]}
              strokeWidth={selected === n.id || selected === k ? 2.4 : 1.7}
              strokeDasharray={i === 0 ? '5 4' : undefined}
              markerEnd={'url(#arrow' + i + ')'}
            />
          )
        }),
      )}
    </svg>
  )
}
function Canvas({ vertical, split }: { vertical: boolean; split: boolean }) {
  const { ns } = useContext(ui)
  const rail = useRef<HTMLInputElement>(null)
  const scrollListener = useRef<{ dispose(): void } | null>(null)
  const root = useRef<HTMLDivElement>(null),
    ctx = useRef<FreeLayoutPluginContext | null>(null)
  // The inspector resizes the wide canvas. Save the user's transform only
  // on entry, never on polling or while moving between team members.
  const saved = useRef<{ scrollX: number; scrollY: number; zoom: number } | null>(null)
  React.useLayoutEffect(() => {
    const config = ctx.current?.playground.config
    if (split && config) saved.current = { ...config.scrollData, zoom: config.zoom }
  }, [split])
  const props = useMemo<FreeLayoutProps>(() => {
    const ranks = levels(ns)
    const nodes = ns.map((n) => {
      const level = ranks.get(n.id) ?? 0
      const group = ns.filter((x) => ranks.get(x.id) === level)
      const offset = group.indexOf(n) - (group.length - 1) / 2
      return {
        id: n.id,
        type: 'task',
        meta: {
          position: vertical ? { x: offset * 235, y: level * 185 } : { x: level * 293, y: offset * 219 },
        },
        data: {},
      }
    })
    return {
      readonly: true,
      enableReadonlyNodeDragging: true,
      background: false,
      nodeRegistries: [
        {
          type: 'task',
          meta: { defaultExpanded: true, inputDisable: true, outputDisable: true, deleteDisable: true },
        },
      ],
      getNodeDefaultRegistry: (type) => ({ type, meta: { defaultExpanded: true } }),
      initialData: { nodes, edges: [] },
      materials: { renderDefaultNode: Card },
      canAddLine: () => false,
      canDeleteNode: () => false,
      onAllLayersRendered(c) {
        ctx.current = c
        const config = c.playground.config
        const syncRail = () => {
          if (!rail.current || !root.current) return
          const half = root.current.clientHeight / 2
          const distance = (ns.length * 220 + 180) * config.zoom
          const y = config.scrollData.scrollY
          rail.current.min = String(Math.min(y, -half - (vertical ? 150 * config.zoom : distance / 2)))
          rail.current.max = String(Math.max(y, -half + (vertical ? distance : distance / 2)))
          rail.current.value = String(y)
        }
        scrollListener.current?.dispose()
        scrollListener.current = config.onConfigChanged(syncRail)
        syncRail()
        requestAnimationFrame(() => c.document.fitView(false))
      },
    }
  }, [])
  useEffect(() => {
    const board = root.current!
    const outside = (e: Event) =>
      !(e.target instanceof Element) || !board.contains(e.target) ||
      !!e.target.closest('input, textarea, select, [contenteditable=true], dialog, [role=dialog], .zoom')
    const wheel = (e: WheelEvent) => {
      const config = ctx.current?.playground.config
      if (!config || outside(e) || e.defaultPrevented || e.ctrlKey || e.metaKey ||
          e.shiftKey || !e.deltaY || Math.abs(e.deltaX) > Math.abs(e.deltaY) || config.zoomDisable) return
      e.preventDefault()
      e.stopPropagation()
      const { zoom, minZoom, maxZoom, scrollX, scrollY } = config.config
      const pixels = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? board.clientHeight : 1)
      const scale = Math.min(maxZoom, Math.max(minZoom, zoom * Math.exp(-pixels * 0.0015)))
      const anchor = config.getPosFromMouseEvent(e, true)
      void config.scroll({
        zoom: scale,
        scrollX: scrollX + anchor.x * (scale - zoom),
        scrollY: scrollY + anchor.y * (scale - zoom),
      }, false)
    }
    const keys = (e: KeyboardEvent) => {
      const config = ctx.current?.playground.config
      if (!config || outside(e) || e.defaultPrevented || e.altKey || e.metaKey || e.ctrlKey ||
          e.shiftKey || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp')) return
      e.preventDefault()
      e.stopPropagation()
      void config.scroll({ scrollY: config.scrollData.scrollY + (e.key === 'ArrowUp' ? -64 : 64) }, false)
    }
    const focusCanvas = (e: PointerEvent) => {
      if (!outside(e) && !(e.target as Element).closest('button, a, [tabindex] *[role=button]'))
        board.focus({ preventScroll: true })
    }
    board.addEventListener('wheel', wheel, { capture: true, passive: false })
    board.addEventListener('keydown', keys, true)
    board.addEventListener('pointerdown', focusCanvas, true)
    return () => {
      board.removeEventListener('wheel', wheel, true)
      board.removeEventListener('keydown', keys, true)
      board.removeEventListener('pointerdown', focusCanvas, true)
      scrollListener.current?.dispose()
    }
  }, [])
  useEffect(() => {
    const ro = new ResizeObserver(() => {
      const c = ctx.current
      if (!c || !root.current?.clientWidth) return
      if (saved.current && !root.current.closest('main.inspect')) {
        void c.playground.config.scroll(saved.current, false)
        saved.current = null
      } else if (!root.current.closest('.node-overlay')) c.document.fitView(false)
    })
    ro.observe(root.current!)
    return () => ro.disconnect()
  }, [])
  return (
    <div ref={root} className="board" tabIndex={0} aria-label="任务拓扑，滚轮缩放，上下方向键移动">
      <FreeLayoutEditorProvider {...props}>
        <EditorRenderer className="editor" />
      </FreeLayoutEditorProvider>
      <Edges host={root} />
      <input ref={rail} className="board-rail" type="range" step="any" aria-label="上下移动画布"
        onInput={e => void ctx.current?.playground.config.scroll({ scrollY: e.currentTarget.valueAsNumber }, false)}
        onKeyDown={e => {
          if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
          e.preventDefault()
          e.stopPropagation()
          void ctx.current?.playground.config.scroll({ scrollY: e.currentTarget.valueAsNumber + (e.key === 'ArrowUp' ? -64 : 64) }, false)
        }} />
      <div className="zoom">
        <button title="缩小" onClick={() => ctx.current?.playground.config.zoomout(false)}>
          <Minus />
        </button>
        <button title="放大" onClick={() => ctx.current?.playground.config.zoomin(false)}>
          <Plus />
        </button>
        <button title="适配画布" onClick={() => ctx.current?.document.fitView(false)}>
          <Maximize2 />
        </button>
      </div>
    </div>
  )
}
const verbs: Record<string, string> = {
  start: '启动流程',
  ready: '全部前置满足',
  launch: '准备任务输入',
  process: '启动新 Agent',
  agent: '独立会话就绪',
  submitted: '提交产物',
  exit: 'Agent 退出',
  accepted: '验收通过',
  delivered: '完成交付',
  failed: '未通过',
  blocked: '上游未通过',
  halt: '调度中止',
  review: '等待人工验收',
  retry: '重试未完成任务',
  pause: '暂停调度',
  resume: '恢复调度',
  stopping: '正在停止',
  stopped: '流程已停止',
  rejected: '人工退回',
  interrupted: '执行中断',
  hold: '挂起节点',
  release: '继续节点',
  revised: '调整任务图',
  reused: '复用已校验交付',
  merged: '本地合并',
  title_aligned: '已补全首页标题',
  pm_files: '项目经理已提交代码',
  node_check: '节点自检',
  recovery_needed: '等待经理处理',
  manager_recovery: '经理处理',
  reassign: '改派配置',
  integration: '集成测试',
  history: '核对会话历史',
  warning: '指令未执行',
}
function Checks({ t, p }: { t?: Row; p: Plan }) {
  return (
    <>
      {t?.needsRecovery && <p role="status">复验未通过，等待经理决定是否接管或改派。</p>}
      {t?.recoveries?.map((r, i) => (
        <p key={'rescue-' + i}>
          {r.action === 'takeover' ? '经理接管' : r.action === 'upgrade' ? '切换配置' : '停止节点'} ·{' '}
          {r.model} {r.effort} {r.reason}
        </p>
      ))}
      {t?.validation?.map((v) => (
        <details key={v.revision} open={!v.ok && v === t.validation?.at(-1)}>
          <summary>
            节点{v.revision ? '复验' : '自检'} ·{' '}
            {v.ok
              ? v.deferred.length
                ? '部分待集成'
                : v.checked.length
                  ? '已通过'
                  : '仅文件检查'
              : '发现问题'}
          </summary>
          <p>
            {v.owner === 'pm' ? '经理接管后 · ' : ''}已检查 {v.checked.length} 个文件 · 运行 {v.tests} 项测试
          </p>
          {!!v.deferred.length && <p>待集成核验 {v.deferred.join('、')}</p>}
          {Object.entries(v.errors).map(([file, err]) => (
            <p key={file}>
              {file} · {err}
            </p>
          ))}
        </details>
      ))}
      {p.requirements && (
        <details>
          <summary>共享验收要求</summary>
          <p>{p.requirements}</p>
        </details>
      )}
      {p.contract && (
        <details>
          <summary>共享接口与约定</summary>
          <p>{p.contract}</p>
        </details>
      )}
      {t?.checkResult && (
        <details open={!t.checkResult.ok || t.awaitingValidation}>
          <summary>
            {t.awaitingValidation
              ? '等待经理验证'
              : t.checkResult.host?.action === 'blocked'
                ? '宿主能力受限 · 未验证'
                : (t.checkResult.host ? '经理验收' : t.checkResult.filesOnly ? '文件清单' : '集成测试') +
                  (t.checkResult.ok ? ' · 已通过' : ' · 未通过')}
          </summary>
          <p>{t.checkResult.summary}</p>
          {t.checkResult.host?.artifactSha256 && <p>交付包 SHA256 {t.checkResult.host.artifactSha256}</p>}
        </details>
      )}
    </>
  )
}
function Editor({
  p,
  k,
  change,
  select,
  notify,
}: {
  p: Plan
  k: string
  change: (p: Plan) => void
  select: (s: string) => void
  notify: (s: string) => void
}) {
  const n = p.nodes.find((x) => x.id === k)!
  function patch(fields: Partial<Task>) {
    const nodes = p.nodes.map((t) => (t.id === k ? { ...t, ...fields } : t))
    if (levels(nodes).size !== nodes.length) {
      notify('无法连接，这条前置依赖会形成循环。')
      return
    }
    change({ ...p, nodes })
  }
  function remove() {
    const nodes = p.nodes
      .filter((t) => t.id !== k)
      .map((t) => ({ ...t, needs: t.needs.filter((d) => d !== k) }))
    change({ ...p, nodes })
    select(nodes[0].id)
  }
  return (
    <div className="scroll fields">
      <label>
        流程名称
        <input
          data-field="name"
          maxLength={80}
          value={p.name}
          onChange={(e) => change({ ...p, name: e.target.value })}
        />
      </label>
      <label>
        任务标题 · {k}
        <input
          data-field="title"
          maxLength={48}
          value={n.title}
          onChange={(e) => patch({ title: e.target.value })}
        />
      </label>
      <label>
        {n.mode === 'merge' ? '合并说明（只拼接，不执行指令）' : '交给新 Agent 的任务'}
        <textarea
          data-field="task"
          rows={4}
          maxLength={5000}
          value={n.task}
          onChange={(e) => patch({ task: e.target.value })}
          placeholder="说明目标、范围和期望的输出"
        />
      </label>
      <div className="sub">
        前置任务 <span>全部通过后启动</span>
      </div>
      {p.nodes.length === 1 && <small>这是第一个任务。添加后续任务可形成依赖。</small>}
      {p.nodes
        .filter((x) => x !== n)
        .map((t) => (
          <label key={t.id} className="checkbox">
            <input
              type="checkbox"
              data-dep={t.id}
              checked={n.needs.includes(t.id)}
              onChange={(e) =>
                patch({
                  needs: e.target.checked ? [...n.needs, t.id] : n.needs.filter((x) => x !== t.id),
                })
              }
            />
            {t.id}　{t.title}
          </label>
        ))}
      <label>
        验收必含内容 · 每行一项
        <textarea
          data-field="required"
          rows={3}
          placeholder="留空时检查是否有非空结果"
          value={n.required.join('\n')}
          onChange={(e) => patch({ required: e.target.value.split('\n') })}
        />
      </label>
      <label className="checkbox">
        <input type="checkbox" checked={!!n.review} onChange={(e) => patch({ review: e.target.checked })} />
        通过自动检查后，还需我确认
      </label>
      <label>
        运行模式
        <select
          value={n.mode || 'text'}
          onChange={(e) => patch({ mode: e.target.value as Task['mode'], check: undefined })}
        >
          {n.mode === 'pm' && (
            <option value="pm" disabled>
              项目经理 · 由原生对话提交文件
            </option>
          )}
          <option value="text">文本与协作</option>
          <option value="merge" disabled={!n.needs.length}>
            本地合并 · 按前置顺序拼接和收集文件
          </option>
          <option value="codex">Codex 隔离工作区 · 文件与本地测试</option>
        </select>
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          checked={!!p.reuse}
          onChange={(e) => change({ ...p, reuse: e.target.checked })}
        />
        复用上次同名交付中未变的分支
      </label>
      <label>
        最大并发数
        <select
          aria-label="并发"
          value={p.limit}
          onChange={(e) => change({ ...p, limit: Number(e.target.value) })}
        >
          {[1, 2, 3, 4].map((i) => (
            <option key={i} value={i}>
              {i} 个 Agent
            </option>
          ))}
        </select>
      </label>
      <button disabled={p.nodes.length === 1} onClick={remove} className="danger">
        <Trash2 />
        移除此任务
      </button>
    </div>
  )
}
function clean(plan: Plan): Plan {
  return {
    ...plan,
    nodes: plan.nodes.map((n) => ({ ...n, required: n.required.map((x) => x.trim()).filter(Boolean) })),
  }
}
function Root() {
  const [route, setRoute] = useState({ key: 0, shared: '' })
  return (
    <App
      key={route.key}
      shared={route.shared}
      changeRoute={(shared: string) => setRoute((old) => ({ key: old.key + 1, shared }))}
    />
  )
}
function App({ shared, changeRoute }: { shared: string; changeRoute: (shared: string) => void }) {
  const [monitoring, watch] = useState(false)
  const [snap, set] = useState<Snapshot>({ latest: null, run: null, history: [] })
  const [plan, edit] = useState<Plan | null>(null),
    [chosen, pick] = useState(''),
    [tab, show] = useState('任务'),
    [error, notify] = useState('')
  const [busy, working] = useState(false),
    [action, ask] = useState(''),
    [vert, vertical] = useState(innerWidth < 860),
    [ready, connected] = useState(!live)
  const polling = useRef(false),
    selectedRun = useRef(''),
    seq = useRef(0),
    locked = useRef(false)
  const [wholeRun, setWholeRun] = useState(false)
  const [chat, setChat] = useState(!nativePM),
    [detail, setDetail] = useState(false),
    [quote, reference] = useState(''),
    [previewId, peek] = useState(''),
    [dialogId, remember] = useState('')
  const seen = useRef(''),
    pm = snap.manager,
    run = snap.run
  const historical = !!run && snap.latest !== run.id
  const offer =
    pm?.proposal && pm.proposal.id !== run?.applied && pm.proposal.run === snap.latest && !historical
      ? pm.proposal
      : null
  const preview = offer && offer.id === previewId && !plan ? offer : null
  const showSession = nativePM && (monitoring || (!run && !plan && !preview))
  const inspecting = detail || !!plan
  const p: Plan = preview?.plan || plan || run?.plan || template,
    rows: Record<string, Row> = plan || preview ? {} : run?.tasks || {}
  const final = ends(p.nodes).length === 1 ? ends(p.nodes)[0].id : ''
  const n =
    p.nodes.find((x) => x.id === chosen) ||
    p.nodes.find((x) => rows[x.id]?.status === 'review') ||
    p.nodes.find((x) => rows[x.id]?.status === 'running') ||
    p.nodes.find((x) => !plan && x.id === final) ||
    p.nodes[0]
  const t = rows[n.id],
    status = plan || preview || !run ? 'draft' : run?.status || 'draft'
  const count = p.nodes.filter((x) => rows[x.id]?.status === 'done').length
  const running = !!run && active(run.status),
    current = snap.latest === run?.id
  const editable = !!plan && live
  const check = issue(p)
  const back = useRef<HTMLButtonElement>(null)
  const overlay = vert && detail && !plan
  function closeNode() {
    setDetail(false)
    requestAnimationFrame(() => {
      const card = document.querySelector<HTMLButtonElement>('.board [data-node].selected')
      card?.focus({ preventScroll: true })
    })
  }
  React.useLayoutEffect(() => {
    if (overlay) back.current?.focus({ preventScroll: true })
  }, [overlay, n.id])
  const choose = (s: string) => {
    pick(s)
    setWholeRun(false)
    show('任务')
    setDetail(!!s)
    if (s && plan && innerWidth < 860)
      requestAnimationFrame(() => document.querySelector('aside')?.scrollIntoView({ block: 'nearest' }))
    notify('')
  }
  useEffect(() => {
    if (!plan && !preview) choose('')
  }, [run?.id])
  function previewPlan(q: Proposal) {
    watch(false)
    peek(q.id)
    edit(null)
    choose('')
  }
  function viewRun() {
    peek('')
    edit(null)
    choose('')
  }
  function viewNode(id: string) {
    viewRun()
    choose(id)
    if (id === run?.final && run.status === 'delivered') show('产物')
  }
  function confirm(op: string) {
    remember([run?.id, preview?.id, n.id, t?.attempt, t?.status].join('|'))
    ask(op)
  }
  useEffect(() => {
    if (offer && seen.current !== offer.id && !plan && !action && !historical) {
      seen.current = offer.id
      previewPlan(offer)
    }
  }, [offer?.id, !!plan, action, historical])
  async function update(q: any = { op: 'status' }, silent = false) {
    if (!live || locked.current || (silent && polling.current)) return
    if (silent) polling.current = true
    const ticket = ++seq.current
    if (!silent) {
      locked.current = true
      working(true)
      notify('')
    }
    try {
      const data = await request({ ...q, scope: snap.scope, selectedScope: shared })
      if (ticket !== seq.current) return
      if (nativePM && snap.scope && snap.scope !== data.scope) {
        changeRoute('')
        return
      }
      set(data)
      if (!ready) notify('')
      connected(true)
      if (['start', 'retry', 'revise', 'pm_dismiss', 'pm_reset'].includes(q.op)) {
        peek('')
        reference('')
        edit(null)
        choose('')
        selectedRun.current = ''
      }
      if (q.op === 'status' && !nativePM && !data.run && !ready && !data.manager) edit(data.draft || template)
      if (q.op === 'pm_say' && !run && !plan) edit(null)
      if (q.op === 'save') notify(nativePM ? '已保存到本会话草稿。' : '已保存到本机草稿。')
      return true
    } catch (e) {
      if (ticket !== seq.current) return
      const message = String(e instanceof Error ? e.message : e)
      if (nativePM && ready && /对话已变更|未收到有效会话标识|旧版服务/.test(message)) {
        changeRoute('')
        return
      }
      notify(message)
    } finally {
      if (silent) polling.current = false
      if (!silent) {
        locked.current = false
        working(false)
      }
    }
  }
  useEffect(() => {
    const resize = () => vertical(innerWidth < 860)
    addEventListener('resize', resize)
    if (live) void update()
    return () => removeEventListener('resize', resize)
  }, [])
  useEffect(() => {
    if (!live || (!ready && !(nativePM && error.includes('旧版服务')))) return
    const refresh = () => {
      if (!document.hidden) void update({ op: 'status', id: selectedRun.current }, true)
    }
    const handle = setInterval(refresh, !ready ? 8000 : pm?.pending || running || nativePM ? 1200 : 3500)
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener('focus', refresh)
    window.addEventListener('taskflow-context', refresh)
    return () => {
      clearInterval(handle)
      document.removeEventListener('visibilitychange', refresh)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('taskflow-context', refresh)
    }
  }, [ready, !!pm?.pending, running, snap.scope, error.includes('旧版服务')])
  function add() {
    if (!plan || p.nodes.length >= 24) return
    const id = 'T' + (Math.max(...p.nodes.map((x) => Number(x.id.slice(1)))) + 1)
    edit({ ...p, nodes: [...p.nodes, { id, title: '新任务', task: '', needs: [n.id], required: [] }] })
    choose(id)
  }
  function control(op: string) {
    ask('')
    if (dialogId && action && dialogId !== [run?.id, preview?.id, n.id, t?.attempt, t?.status].join('|')) {
      notify('任务状态已变化，请重新核对。')
      return
    }
    if (op === 'start')
      void update({
        op,
        plan: preview ? preview.plan : clean(p),
        expected: snap.latest,
        confirm: true,
        proposal: preview?.id,
      })
    else if (op === 'revise') void update({ op, confirm: true, id: run?.id, proposal: preview?.id })
    else if (op === 'pm_reset') void update({ op, confirm: true, seq: pm?.seq })
    else void update({ op, id: run?.id, node: n.id, confirm: true })
  }
  function draft(x: Plan) {
    watch(false)
    peek('')
    edit(structuredClone(x))
    choose(x.nodes[0].id)
  }
  const signature = (run?.id || '') + ':' + p.nodes.map((t) => t.id + '-' + t.needs.join('_')).join('.') + String(vert)
  const ctx = useMemo(
    () => ({
      run: plan || preview ? null : run,
      ns: p.nodes,
      rows,
      pick: choose,
      selected: n.id,
      final,
      edit: !!plan || !!preview || !run,
    }),
    [p.nodes, rows, n.id, final, plan, preview, run],
  )
  const readyControls = live && current && !plan && !preview && !busy
  const changed = (node: Task) => {
    const old = run?.plan.nodes.find((x) => x.id === node.id)
    if (!old || preview?.mode !== 'revise') return '新增'
    const repr = (x: Task) =>
      JSON.stringify([x.title, x.needs, x.task, x.required, !!x.review, x.mode || 'text'])
    return repr(old) === repr(node) ? '保留' : '修改'
  }
  return (
    <ui.Provider value={ctx}>
      <header>
        <span className="mark">
          <Workflow />
        </span>
        <b>任务拓扑</b>
        <small>{host}</small>
        {nativePM ? (
          <button
            className="native-pm"
            aria-pressed={showSession}
            title={'查看当前对话的活动和用量 · ' + (snap.scope?.slice(0, 8) || '连接中')}
            onClick={() => watch(!showSession)}
          >
            <MessageCircle size={14} />
            当前会话
          </button>
        ) : (
          <button
            className="pm-toggle"
            title="产品经理"
            aria-pressed={chat && !(inspecting && innerWidth <= 1170 && innerWidth >= 860)}
            onClick={() => {
              if (inspecting && !plan) {
                setDetail(false)
                setChat(true)
              } else setChat(!chat)
            }}
          >
            <MessageCircle />
            产品经理
          </button>
        )}
        <div className="grow" />
        {live && (
          <>
            {!nativePM && !!snap.scopes?.length && (
              <select
                aria-label="工作台来源"
                className="session-switch"
                value={shared}
                onChange={(e) => changeRoute(e.target.value)}
                disabled={busy}
              >
                <option value="">历史工作台</option>
                {snap.scopes.map((x) => (
                  <option key={x} value={x}>
                    Codex · {x.slice(0, 8)}
                  </option>
                ))}
              </select>
            )}
            <button title="刷新" onClick={() => update({ op: 'status', id: selectedRun.current })}>
              <RefreshCw />
            </button>
            <select
              aria-label="选择运行或草稿"
              value={plan ? 'edit' : run?.id || ''}
              onChange={(e) => {
                const v = e.target.value
                watch(false)
                peek('')
                reference('')
                if (v === 'draft') draft(snap.draft || template)
                else if (v === 'new')
                  draft({
                    name: '新工作流',
                    limit: 2,
                    nodes: [{ id: 'T1', title: '起始任务', task: '', needs: [], required: [] }],
                  })
                else if (v === 'example') draft(template)
                else if (v !== 'edit') {
                  selectedRun.current = v === snap.latest ? '' : v
                  edit(null)
                  choose('')
                  void update({ op: 'status', id: v })
                }
              }}
            >
              {!run && !plan && <option value="">{nativePM ? '流程与草稿' : '当前工作台'}</option>}
              {plan && <option value="edit">编辑流程</option>}
              <option value="new">＋ 空白流程</option>
              <option value="example">示例流程</option>
              {snap.draft && <option value="draft">{nativePM ? '本会话草稿' : '工作台草稿'}</option>}
              {snap.history.map((x) => (
                <option key={x} value={x}>
                  {x === snap.latest ? '最近 · ' : ''}
                  {x.replace(/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})-/, '$1/$2/$3 $4:$5:$6 · ')}
                </option>
              ))}
            </select>
          </>
        )}
        {!live && <span className="read">真实运行记录</span>}
      </header>
      {!ready ? (
        <div className="loading">
          {error || '正在连接本机调度器…'}
          <button onClick={() => update()}>重新连接</button>
        </div>
      ) : showSession ? (
        <SessionView
          data={snap.native}
          scope={snap.scope}
          issue={error}
          hasOffer={!!offer && !plan}
          hasRun={!!run || !!plan}
          openGraph={() => {
            if (offer && !plan) previewPlan(offer)
            else watch(false)
          }}
        />
      ) : (
        <>
          {nativePM && snap.native && snap.native.state !== 'unavailable' && (
            <SessionLine data={snap.native} open={() => watch(true)} />
          )}
          <section className="heading">
            <div>
              <h1>
                {!run && !plan && !preview ? '示例 · ' : ''}
                {p.name || '未命名流程'}
              </h1>
              <div className="meta">
                <span className={'status ' + status}>{preview ? '待确认' : labels[status]}</span>
                {!plan && !preview && run && (
                  <span>
                    {count} / {p.nodes.length} 已通过
                  </span>
                )}
                {(plan || preview) && <span>并发上限 {p.limit}</span>}
                {preview && (
                  <span className="delta">
                    {preview.mode === 'new' ? '产品经理提案' : '变更预览'} · {p.nodes.length} 个任务
                  </span>
                )}
                {!plan && !preview && run?.finished && (
                  <span>拓扑用时 {sec(run.finished - run.started)}</span>
                )}
              </div>
              {run && !plan && !preview && (
                <UsagePanel
                  key={run.id}
                  run={run}
                  pricing={snap.pricing}
                  refresh={() => void update({ op: 'status', prices: 'refresh', id: selectedRun.current })}
                  select={(id) => { choose(id); show('用量') }}
                />
              )}
            </div>
            <div className="actions">
              {preview ? (
                <>
                  <button onClick={viewRun}>{run ? '返回运行' : nativePM ? '返回会话' : '返回示例'}</button>
                  <button
                    disabled={busy || !!pm?.pending}
                    onClick={() => update({ op: 'pm_dismiss', seq: pm?.seq, proposal: preview.id })}
                  >
                    放弃提案
                  </button>
                  {preview.mode === 'new' && <button onClick={() => draft(preview.plan)}>手动编辑</button>}
                  <button
                    className="primary"
                    disabled={busy || !!pm?.pending || (preview.mode === 'new' ? running : !running)}
                    onClick={() => confirm(preview.mode === 'new' ? 'start' : 'revise')}
                  >
                    {preview.mode === 'new' ? '确认并启动' : '应用变更'}
                  </button>
                </>
              ) : plan ? (
                <>
                  <button disabled={p.nodes.length >= 24} onClick={add}>
                    <Plus />
                    添加后续
                  </button>
                  {editable && (
                    <button disabled={busy || !!check} onClick={() => update({ op: 'save', plan: clean(p) })}>
                      存草稿
                    </button>
                  )}
                  {(run || live) && (
                    <button
                      onClick={() => {
                        edit(null)
                        choose('')
                      }}
                    >
                      返回
                    </button>
                  )}
                  {editable && (
                    <button
                      className="primary"
                      disabled={busy || !!pm?.pending || !!check || running}
                      onClick={() => confirm('start')}
                    >
                      <Play />
                      开始执行
                    </button>
                  )}
                </>
              ) : (
                <>
                  {offer && (
                    <button className="primary" onClick={() => previewPlan(offer)}>
                      查看提案
                    </button>
                  )}
                  {live && current && running && status !== 'stopping' && (
                    <>
                      <button
                        disabled={busy}
                        onClick={() => control(status === 'paused' ? 'resume' : 'pause')}
                      >
                        {status === 'paused' ? <Play /> : <Pause />}
                        {status === 'paused' ? '继续' : '暂停调度'}
                      </button>
                      <button className="danger" onClick={() => confirm('stop')}>
                        <CircleStop />
                        停止
                      </button>
                    </>
                  )}
                  {live && current && !running && status !== 'delivered' && (
                    <button className="primary" onClick={() => confirm('retry')}>
                      <RotateCcw />
                      重试未完成
                    </button>
                  )}
                  {!running && (
                    <button onClick={() => draft(p)}>
                      <SquarePen />
                      {live ? '编辑新流程' : '试编排'}
                    </button>
                  )}
                  {status === 'delivered' && (
                    <button
                      className="primary"
                      onClick={() => {
                        choose(final)
                        show('产物')
                      }}
                    >
                      <FileText />
                      查看交付
                    </button>
                  )}
                </>
              )}
            </div>
          </section>
          {(error || (plan && check) || run?.warning || run?.error) && (
            <div role="status" className="notice">
              {error || (plan && check) || run?.warning || run?.error}
              <button onClick={() => notify('')}>
                <X />
              </button>
            </div>
          )}
          <main className={[chat && pm ? 'with-pm' : '', inspecting ? 'inspect' : '', overlay ? 'node-overlay' : ''].join(' ')}>
            {!nativePM && pm && (
              <ManagerChat
                manager={pm}
                run={run}
                live={live}
                busy={busy}
                history={historical}
                quote={quote}
                clear={() => reference('')}
                send={(text) =>
                  update({ op: 'pm_say', text, seq: pm.seq, expected: snap.latest, confirm: true })
                }
                reset={() => confirm('pm_reset')}
                preview={previewPlan}
                openNode={viewNode}
                hide={() => setChat(false)}
              />
            )}
            <section className="left">
              {run && !plan && !preview ? (
                <Roster key={run.id} run={run} pick={choose} selected={n.id} />
              ) : (
                <div className="line">
                  <b>{nativePM ? '并行 · 任务拓扑' : '任务依赖'}</b>
                  <span>
                    {p.nodes.length} 个任务 · {p.nodes.reduce((a, b) => a + b.needs.length, 0)} 条依赖
                  </span>
                  <div className="grow" />
                  <small>全部前置通过才启动</small>
                </div>
              )}
              <Canvas key={signature} vertical={vert} split={detail && !vert && !plan} />
              <div className="bottom">
                {preview ? (
                  <span>点击节点核对任务与依赖，确认前不会应用变更。</span>
                ) : plan ? (
                  <span>选中任务，勾选前置依赖。每次执行使用新的独立会话。</span>
                ) : (
                  <>
                    <span>
                      <i />
                      已满足
                    </span>
                    <span className="legend-optional">
                      <i className="pending" />
                      等待中
                    </span>
                    <div className="grow" />
                    {run && (
                      <button
                        onClick={() => {
                          choose(n.id)
                          setWholeRun(true)
                          show('交流')
                        }}
                      >
                        <MessageCircle />
                        流程交流
                      </button>
                    )}
                    <button
                      onClick={() => {
                        choose(n.id)
                        show('事件')
                      }}
                    >
                      <History />
                      运行事件
                    </button>
                  </>
                )}
              </div>
            </section>
            <aside
              aria-label={plan ? '编辑任务' : '节点详情'}
              onKeyDown={(e) => {
                if (e.key !== 'Escape' || e.defaultPrevented || e.nativeEvent.isComposing || !detail || plan ||
                    action || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey ||
                    (e.target as HTMLElement).closest('input,textarea,select,[contenteditable],dialog')) return
                e.preventDefault()
                e.stopPropagation()
                closeNode()
              }}
            >
              {!plan && (
                <div className="node-nav">
                  <button ref={back} title="关闭详情" onClick={closeNode}>
                    <ArrowLeft size={16} />返回拓扑
                  </button>
                  {t && !preview && <span className={'status ' + t.status}>{progress(n, rows)}</span>}
                  {preview && <span className="delta">{changed(n)}</span>}
                </div>
              )}
              <div className="head">
                <Avatar size={48} model={modelOf(n, ctx.run)} />
                <div className="node-title">
                  <small>
                    {n.id} · {role(n)}
                  </small>
                  <strong title={n.title}>{n.title}</strong>
                  <small title={identity(n, ctx.run)}>{identity(n, ctx.run)}</small>
                </div>
              </div>
              {plan ? (
                <Editor p={p} k={n.id} change={edit} select={choose} notify={notify} />
              ) : (
                <>
                  <div className="tabs">
                    {(preview ? ['任务'] : ['任务', '交流', '产物']).map((s) => (
                      <button key={s} aria-pressed={tab === s} onClick={() => show(s)}>{s}</button>
                    ))}
                    {!preview && (
                      <select
                        aria-label="更多节点信息"
                        value={['任务', '交流', '产物'].includes(tab) ? '' : tab}
                        onChange={(e) => show(e.target.value)}
                      >
                        <option value="" disabled>更多</option>
                        {['用量', '验收', '记录', '事件'].map((s) => <option key={s}>{s}</option>)}
                      </select>
                    )}
                  </div>
                  {overlay && (error || run?.error || run?.warning) && (
                    <div className="node-alert" role="alert">{error || run?.error || run?.warning}</div>
                  )}
                  {tab === '任务' || preview ? (
                    <div className="scroll" key={'task-' + n.id}>
                      {t?.error && <p className="err">{t.error}</p>}
                      <p>{n.task}</p>
                      {n.role && (
                        <section className="role-summary">
                          {n.reason && <p>{n.reason}</p>}
                          {t?.escalated && <p>已启用备选</p>}
                          {t?.model && n.model && t.model !== n.model && <p>原计划 · {n.model}</p>}
                          {n.fallback && !t?.escalated && (
                            <p>
                              备选 · {n.fallback.model} · {n.fallback.effort}
                            </p>
                          )}
                          {n.mode === 'codex' && (
                            <p>交付方式 · {n.delivery === 'source' ? '只读会话提交源码' : '独立工作区'}</p>
                          )}
                          {!!n.files?.length && <p>负责文件 · {n.files.join('、')}</p>}
                          {!preview && run?.estimate?.perNode?.[n.id]?.seconds != null && (
                            <p>
                              预计开发 {run.estimate.perNode[n.id].seconds?.toFixed(1)} 秒 ·{' '}
                              {run.estimate.perNode[n.id].samples
                                ? '同类首交通过 ' +
                                  run.estimate.perNode[n.id].passed +
                                  '/' +
                                  run.estimate.perNode[n.id].samples
                                : '无同类样本'}
                              {t?.slowAt && (
                                <>
                                  <br />
                                  执行用时已超出预估 25%
                                </>
                              )}
                            </p>
                          )}
                        </section>
                      )}
                      {n.mode === 'pm' && p.minTests && (
                        <p>集成门槛 · 至少 {p.minTests} 项测试通过，不允许跳过</p>
                      )}
                      {p.change && (
                        <section className="role-summary">
                          <strong>追加需求</strong>
                          <p>{p.change}</p>
                        </section>
                      )}
                      {!preview && run?.projectFacts && (
                        <details className="project-facts">
                          <summary>项目分析 · {Object.keys(run.projectFacts).length} 份源码</summary>
                          {Object.entries(run.projectFacts).map(([file, facts]) => (
                            <section key={file} className="role-summary">
                              <strong>{file}</strong>
                              <p>
                                {facts.lines} 行
                                {facts.parsed === true
                                  ? ' · ' + facts.branches + ' 处分支 · ' + facts.tests + ' 个测试函数'
                                  : facts.parsed === false
                                    ? ' · 解析未通过'
                                    : ''}
                              </p>
                              {facts.uses.length > 0 && <p>引用 · {facts.uses.join('、')}</p>}
                            </section>
                          ))}
                        </details>
                      )}
                      {n.mode === 'pm' && (
                        <>
                          <h3>项目经理参与开发</h3>
                          <small>
                            {run?.charges?.pm
                              ? '本轮主会话 · ' +
                                countTokens(run.charges.pm.tokens) +
                                ' Tokens · ' +
                                run.charges.pm.credits.toFixed(2) +
                                ' 积分'
                              : '开发与修订计入主会话，节点小计另列。'}
                          </small>
                          {t?.titleAligned && <p>已按完整产品名补全首页标题</p>}
                          {t?.contributions?.map((x) => (
                            <p key={x.revision}>
                              {x.revision ? '修订 ' + x.revision : '首次提交'} ·{' '}
                              {new Date(x.submitted).toLocaleTimeString('zh-CN')}
                              <br />
                              {x.files.join('、')}
                            </p>
                          ))}
                        </>
                      )}
                      {t?.workspace && (
                        <>
                          <h3>工作区文件</h3>
                          <p>{t.workspace}</p>
                          {t.files?.map((file) => (
                            <p key={file}>{file}</p>
                          ))}
                        </>
                      )}
                      <h3>
                        前置依赖{' '}
                        <span>
                          {n.needs.filter((x) => rows[x]?.status === 'done').length} / {n.needs.length}
                        </span>
                      </h3>
                      {!n.needs.length && <p>起始任务，可直接执行。</p>}
                      {n.needs.map((x) => (
                        <button className="dep" key={x} onClick={() => choose(x)}>
                          <span>{x}</span>
                          {p.nodes.find((v) => v.id === x)?.title}
                          <div className="grow" />
                          {rows[x]?.status === 'done' ? <Check color="#138974" /> : <Clock />}
                        </button>
                      ))}
                      {t?.ephemeral && (
                        <div className="privacy">
                          <ShieldCheck />
                          {t.listed === false ? '临时会话 · 未进入历史' : '独立临时会话'}
                        </div>
                      )}
                      {t?.reused && <p>复用已校验交付 · {t.reused}</p>}
                      {t?.pid && <small>PID {t.pid}{t.thread && ' · 会话 ' + t.thread}</small>}
                      {!preview && !!(t?.checkResult || t?.validation?.length || t?.recoveries?.length || t?.needsRecovery || p.contract || p.requirements) && (
                        <button className="inspect-checks" onClick={() => show('验收')}>查看验收记录</button>
                      )}
                      {(preview || t?.needsRecovery || t?.checkResult?.ok === false || t?.validation?.at(-1)?.ok === false) && <Checks t={t} p={p} />}
                      {(preview || n.review || n.required.length > 0) && (
                        <p>{n.review ? '人工确认' : '验收要求'}{n.required.length > 0 && ' · ' + n.required.join('、')}</p>
                      )}
                    </div>
                  ) : tab === '产物' ? (
                    <div className="scroll" key={'output-' + n.id}>
                      {t?.output ? (
                        <>
                          <div className="file-actions">
                            <b>{n.id === final && status === 'delivered' ? 'delivery.md' : 'output.md'}</b>
                            <button
                              title="复制内容"
                              onClick={async () => {
                                try {
                                  await navigator.clipboard.writeText(t.output!)
                                  notify('已复制')
                                } catch {
                                  notify('宿主未开放剪贴板，请选中文字复制。')
                                }
                              }}
                            >
                              <Clipboard />
                            </button>
                            <button
                              title="下载文件"
                              onClick={() =>
                                saveFile(n.id === final ? 'delivery.md' : n.id + '.md', t.output!)
                              }
                            >
                              <Download />
                            </button>
                          </div>
                          {n.id === final && run?.file && <small className="filepath">{run.file}</small>}
                          <pre>{t.output}</pre>
                        </>
                      ) : (
                        <p>当前任务还没有交付物。</p>
                      )}
                    </div>
                  ) : tab === '用量' && run ? (
                    <NodeUsage run={run} n={n} />
                  ) : tab === '验收' ? (
                    <div className="scroll verification">
                      <h3>{progress(n, rows)}</h3>
                      <p>
                        {n.review ? '需要人工确认' : n.mode === 'pm' && n.check === 'unittest' ? '文件核验与单元测试' : '自动验收 · 输出非空'}
                        {n.required.length ? ' · ' + n.required.join('、') : ''}
                      </p>
                      {t?.error && <p className="err">{t.error}</p>}
                      <Checks t={t} p={p} />
                      {!t?.checkResult && !t?.validation?.length && <p>暂无独立检查记录</p>}
                      {run?.events
                        .filter(
                          (e) =>
                            e.node === n.id &&
                            [
                              'accepted',
                              'rejected',
                              'review',
                              'node_check',
                              'integration',
                              'failed',
                              'manager_recovery',
                              'recovery_needed',
                              'reassign',
                            ].includes(e.kind),
                        )
                        .map((e) => (
                          <p key={e.seq}>
                            {time(e.at)} · {verbs[e.kind]}
                          </p>
                        ))}
                    </div>
                  ) : tab === '交流' && run ? (
                    <Journal key={run.id} run={run} id={n.id} all={wholeRun} change={setWholeRun} />
                  ) : tab === '记录' ? (
                    <div className="scroll" key={'log-' + n.id}>
                      {t?.previous?.map((old) => (
                        <details key={old.attempt} className="node-log">
                          <summary>
                            第 {old.attempt} 次尝试 · {old.model || '型号未知'} {old.effort}{' '}
                            {old.pid ? ' · PID ' + old.pid : ''}
                          </summary>
                          <p>
                            {old.error || '尝试已结束'}
                            {!old.cost && old.tokens != null
                              ? ' · ' + countTokens(old.tokens) + ' Tokens'
                              : ''}
                          </p>
                          <CostLine cost={old.cost} />
                          {old.excerpt && <p>{old.excerpt}</p>}
                        </details>
                      ))}
                      <h3>任务交接 · {t?.attempt ? '第 ' + t.attempt + ' 次' : '等待启动'}</h3>
                      <div className="node-log">
                        <small>任务说明</small>
                        <p>{n.task}</p>
                        <small>
                          {role(n)} · {identity(n, run)}
                        </small>
                      </div>
                      {n.needs.map((x) => (
                        <div className="node-log" key={x}>
                          <small>来自 {x} 的交付</small>
                          <p>{rows[x]?.status === 'done' && t?.attempt ? rows[x].output : '尚未交接'}</p>
                        </div>
                      ))}
                      {t?.messages?.map((m, i) => (
                        <div key={i} className="node-log">
                          <small>{nativePM ? '节点回复' : '执行 Agent'}</small>
                          <p>{m}</p>
                        </div>
                      ))}
                      {t?.output && (
                        <div className="node-log">
                          <small>提交的产物</small>
                          <p>{t.output}</p>
                        </div>
                      )}
                      {t?.error && <p className="err">{t.error}</p>}
                    </div>
                  ) : (
                    <Conversation initial={false} className="scroll events">
                      <ConversationContent>
                        {run?.events
                          .filter((e) => verbs[e.kind])
                          .map((e) => (
                            <button key={e.seq} className="event" onClick={() => e.node && pick(e.node)}>
                              <time>{time(e.at)}</time>
                              <b>{e.node || '流程'}</b>
                              <span>
                                {verbs[e.kind]}
                                {e.pid ? ' · ' + e.pid : ''}
                              </span>
                            </button>
                          ))}
                      </ConversationContent>
                    </Conversation>
                  )}
                  {live && !preview && !historical && (
                    <div className="node-ops">
                      {!nativePM && (
                        <button
                          disabled={busy}
                          onClick={() => {
                            setChat(true)
                            setDetail(false)
                            reference(n.id + ' ' + n.title)
                            if (innerWidth < 860)
                              requestAnimationFrame(() =>
                                document.querySelector('.pm')?.scrollIntoView({ block: 'start' }),
                              )
                          }}
                        >
                          <CornerDownRight />
                          交给产品经理
                        </button>
                      )}
                      {readyControls &&
                        running &&
                        t &&
                        ['waiting', 'ready', 'blocked', 'running', 'held'].includes(t.status) && (
                          <button onClick={() => confirm(t.status === 'held' ? 'release' : 'hold')}>
                            {t.status === 'held' ? '继续节点' : '挂起节点'}
                          </button>
                        )}
                    </div>
                  )}
                  {readyControls && t?.status === 'review' && (
                    <div className="review">
                      <button onClick={() => control('reject')}>退回</button>
                      <button className="primary" onClick={() => control('accept')}>
                        验收通过
                      </button>
                    </div>
                  )}
                </>
              )}
            </aside>
          </main>
          <footer>
            {plan
              ? live
                ? '调整完成后确认执行。调用模型可能消耗对应账号额度。'
                : '离线试编排 · 在插件中可运行新流程'
              : (nativePM ? '本会话运行 ' : live ? '工作台运行 ' : '离线查看 ') + (run?.id || '等待规划')}
            <div className="grow" />

          </footer>
        </>
      )}
      {action && (
        <div className="shade">
          <section className="confirm" role="dialog">
            <h2>
              {action === 'pm_reset'
                ? '新建产品对话'
                : action === 'revise'
                  ? '确认任务图变更'
                  : action === 'hold'
                    ? '挂起 ' + n.id
                    : action === 'release'
                      ? '继续 ' + n.id
                      : action === 'start'
                        ? '执行新流程'
                        : action === 'stop'
                          ? '停止执行'
                          : '重试未完成的任务'}
            </h2>
            <p>
              {action === 'pm_reset'
                ? '旧对话将在本地归档，清空当前备忘与待确认提案，已有运行和交付保留。'
                : action === 'revise'
                  ? '保留已启动和已验收的工作。新节点满足依赖后会自动启动，可能消耗模型额度。'
                  : action === 'hold'
                    ? '挂起这个节点，不影响独立分支。若正在执行，将结束本次尝试，继续时会重开临时会话。'
                    : action === 'release'
                      ? '满足前置条件后将用新的临时会话执行该节点，可能消耗模型额度。'
                      : action === 'stop'
                        ? '结束本次运行中的 Agent，不再调度后续任务。已验收的产物保留。'
                        : (action === 'start'
                            ? '共 ' + p.nodes.length + ' 个任务。'
                            : '保留已通过的任务，只重跑未完成部分。') +
                          '模型节点独立执行，可能消耗对应账号额度。'}
            </p>
            {['start', 'revise', 'release', 'retry', 'resume'].includes(action) &&
              p.nodes.some((x) => x.mode === 'codex' && x.delivery !== 'source') && (
                <p>
                  这些节点可在独立目录内写文件、运行本地命令及测试，不会直接合并到你的仓库。
                  <br />
                  {p.nodes
                    .filter((x) => x.mode === 'codex' && x.delivery !== 'source')
                    .map((x) => x.id)
                    .join('、')}
                </p>
              )}
            {preview && ['start', 'revise'].includes(action) && (
              <ul>
                {p.nodes.map((x) => (
                  <li key={x.id}>
                    <b>
                      {changed(x)} · {x.id} {x.title}
                    </b>
                    　{x.needs.join(' + ') || '起点'}
                    {x.review ? ' · 人工验收' : ''}
                    {x.mode === 'codex' ? (x.delivery === 'source' ? ' · 源码提交' : ' · 文件与命令') : ''}
                    <br />
                    {x.task}
                  </li>
                ))}
              </ul>
            )}
            <div className="actions">
              <button onClick={() => ask('')}>取消</button>
              <button className="primary" onClick={() => control(action)}>
                确认
                {action === 'stop'
                  ? '停止'
                  : action === 'pm_reset'
                    ? '新建'
                    : action === 'hold'
                      ? '挂起'
                      : action === 'release'
                        ? '继续'
                        : action === 'revise'
                          ? '应用'
                          : '执行'}
              </button>
            </div>
          </section>
        </div>
      )}
    </ui.Provider>
  )
}
createRoot(document.getElementById('root')!).render(<Root />)

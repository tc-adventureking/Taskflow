import type { Native } from './session'
import type { Entry } from './journal'
import type { Budget, Cost, Pricing } from './budget'
import { invoke } from '@tauri-apps/api/core'
export type Task = {
  id: string
  title: string
  task: string
  role?: string
  reason?: string
  model?: string
  effort?: string
  files?: string[]
  delivery?: 'source' | 'workspace'
  fallback?: {model:string;effort:string}
  needs: string[]
  required: string[]
  review?: boolean
  mode?: 'text' | 'codex' | 'merge' | 'pm'
  check?: 'files' | 'unittest'
}
export type Plan = { baseline?:{files:string[]; id:string}; change?:string; name: string; limit: number; nodes: Task[]; reuse?: boolean; requirements?: string; contract?: string; targetCredits?: number; budgetReason?: string; pageTitle?: string; minTests?: number }
export type Row = {
  effort?: string
  slowAt?: number
  escalated?: boolean
  titleAligned?: boolean
  manager?: boolean
  needsFix?: number
  awaitingValidation?: boolean
  needsRecovery?: boolean
  recoveries?: {action:string;reason:string;model?:string;effort?:string}[]
  validation?: {revision:number;owner?:string;ok:boolean;tests:number;deferred:string[];checked:string[];errors:Record<string,string>}[]
  checkResult?: { ok: boolean; summary: string; filesOnly?: boolean; host?: {action:string;artifactSha256?:string} }
  contributions?: { submitted: number; files: string[]; revision: number }[]
  reused?: string
  local?: boolean
  files?: string[]
  workspace?: string
  budget?: Budget
  cost?: Cost
  status: string
  attempt: number
  ephemeral?: boolean
  listed?: boolean
  messages?: string[]
  previous?: {
    model?: string
    effort?: string
    cost?: Cost
    attempt: number
    pid?: number
    tokens?: number
    error?: string
    excerpt: string
  }[]
  pid?: number
  thread?: string
  tokens?: number
  model?: string
  output?: string
  error?: string
  started?: number
  finished?: number
}
type NativeUsage={tokens?:number|null;input?:number|null;output?:number|null;cached?:number|null;low?:number|null;high?:number|null}
export type Run = {
  unified?:NativeUsage & {rows:(NativeUsage & {role:string;route:string;model?:string;failed?:boolean;requested?:string;resolved?:string;reported?:string})[];missing:number;unpriced:number;hitRate:number|null;codexCredits:number|null;source:string}
  projectFacts?: Record<string,{lines:number;size:number;branches:number;tests:number;parsed:boolean|null;uses:string[];kind:string}>
  workTiming?: {pmSeconds:number;workerSeconds:number;pmWait:number;workerWait:number;overlap:number}|null
  estimate?: { successCost?:{credits:number|null;samples:number;extra:number};primary:string; worker:string; target:number; solo:number; total?:number; stress?:number; atRisk?:boolean; schedule?:{pmSeconds:number;workerSeconds:number;peak:number;pmWait:number;dispatch:string}; perNode?:Record<string,{credits:number;referenceCredits?:number;seconds?:number;samples?:number;passed?:number;model:string;effort?:string;reserve?:number}>; basis:string }
  managerStages?: {phase:string;model:string;effort:string;revision:number;status:string;cost:Cost;stopReason?:string;limits?:{hard:number;first:number;idle:number}}[]
  stageBudget?: Budget
  charges?: { managerKnown?:number;known:number; complete:boolean; forecast:number; remaining:number; premium:number|null
    pm?: { tokens:number; credits:number; usd:number|null; input:number; cached:number; written:number; output:number; model:string; closed:boolean } | null }
  dialogue?: Entry[]
  budget?: Budget
  status: string
  started: number
  finished?: number
  final: string
  warning?: string
  applied?: string
  plan: Plan
  id: string
  tasks: Record<string, Row>
  events: any[]
  file?: string
  error?: string
}
export type Proposal = { id: string; run: string | null; mode: string; plan: Plan; base: string | null }
export type Manager = {
  seq: number
  memory: string
  messages: { text: string; at: number; role: string }[]
  proposal?: Proposal | null
  pending?: { id: string; at: number } | null
}
export type Snapshot = {
  scope?: string
  scopes?: string[]
  native?: Native
  pricing?: Pricing
  manager?: Manager
  run: Run | null
  latest: string | null
  draft?: Plan
  history: string[]
}
export const host =
  '__TAURI_INTERNALS__' in window
    ? '桌面端'
    : window.parent === window
      ? '离线查看'
      : document.querySelector('meta[name=taskflow-dsh]')
        ? 'DSH'
        : 'Codex'
const waiters = new Map<number, { done: (x: any) => void; fail: (e: Error) => void }>()
let counter = 0
function post(msg: any) {
  window.parent.postMessage({ jsonrpc: '2.0', ...msg }, '*')
}
function rpc(method: string, params: any) {
  const id = ++counter
  return new Promise<any>((resolve, reject) => {
    const alarm = setTimeout(() => {
      waiters.delete(id)
      reject(new Error('宿主未响应，请检查插件连接。'))
    }, 14000)
    waiters.set(id, {
      done: (r) => {
        clearTimeout(alarm)
        resolve(r)
      },
      fail: (e) => {
        clearTimeout(alarm)
        reject(e)
      },
    })
    post({ method, id, params })
  })
}
addEventListener('message', (e) => {
  if (e.source !== window.parent || !e.data || e.data.jsonrpc !== '2.0') return
  const m = e.data
  if (
    host === 'Codex' &&
    ['ui/notifications/host-context-changed', 'ui/notifications/tool-result'].includes(m.method)
  ) {
    window.dispatchEvent(new Event('taskflow-context'))
    return
  }
  if (m.method === 'ui/resource-teardown') {
    post({ id: m.id, result: {} })
    return
  }
  const w = waiters.get(m.id)
  if (!w || m.method) return
  waiters.delete(m.id)
  if (m.error) w.fail(new Error(m.error.message))
  else w.done(m.result)
})
let connection: Promise<void> | undefined
async function connect() {
  await rpc('ui/initialize', {
    appInfo: { name: 'taskflow', version: '0.21.0-beta.1' },
    appCapabilities: {},
    protocolVersion: '2026-01-26',
  })
  post({ method: 'ui/notifications/initialized', params: {} })
}
export async function request(q: Record<string, any>): Promise<Snapshot> {
  if (q.op === 'status') q = { prices: 'auto', ...q }
  let answer: any
  if (host === '桌面端')
    answer = JSON.parse(await invoke<string>('dispatch', { payload: JSON.stringify(q) }))
  else if (host === 'DSH') answer = await rpc('taskflow/request', q)
  else if (host === 'Codex') {
    if (!connection)
      connection = connect().catch((e) => {
        connection = undefined
        throw e
      })
    await connection
    const r = await rpc('tools/call', {
      name: 'taskflow_panel',
      arguments: { payload: JSON.stringify(q) },
    })
    answer = r?._meta?.snapshot
  } else throw new Error('离线页只读，请在已安装的插件中发起新任务。')
  if (!answer?.ok) throw new Error(answer?.error || '无法读取本次运行')
  if (!answer.data?.manager || (host === 'Codex' && !answer.data.scope))
    throw new Error(
      '此对话仍连着旧版服务。面板会自动重试。若仍未切换，请在方便时重新打开 Codex，再从这条对话打开「任务拓扑」。',
    )
  return answer.data
}

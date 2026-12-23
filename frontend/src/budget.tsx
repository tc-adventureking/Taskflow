import { useRef } from 'react'
import { ChartNoAxesColumn, ChevronRight, RotateCw, X } from 'lucide-react'

import './budget.css'

type Rates = { checked: number; credits?: number[]; short?: number[]; long?: number[] }
export type Pricing = {
  checked: number
  pending: boolean
  error: boolean
  stale: boolean
  attempted?: number
}
type Usage = {
  tokens: number | null
  usd: number | null
  credits: number | null
  input?: number | null
  cached?: number | null
  output?: number | null
  written?: number | null
  reasoning?: number | null
  backfill?: boolean
}
export type Budget = Usage & { attempts: number; partial: number; missing: number }
export type Cost = Usage & { price?: Rates; long?: number[] }

export const countTokens = (n?: number | null) => (n == null ? '—' : n.toLocaleString('en-US'))
const amount = (n: number | null, digits: number) =>
  n == null ? '—' : n > 0 && n < 10 ** -digits ? '<' + (10 ** -digits).toFixed(digits) : n.toFixed(digits)
const usd = (x: Usage) => (x.usd == null ? '—' : '$' + amount(x.usd, 4))
const credits = (x: Usage) => amount(x.credits, 2) + ' 积分'
const date = (n: number) => new Date(n * 1000).toLocaleDateString('sv-SE')
const time = (n: number) =>
  date(n) + ' ' + new Date(n * 1000).toLocaleTimeString('zh-CN', { hour12: false })

function cacheRate(b: Usage) {
  const total = (b.input ?? 0) + (b.cached ?? 0) + (b.written ?? 0)
  return total && b.cached != null ? ((b.cached / total) * 100).toFixed(1) + '%' : '—'
}

export function NodeCost({ b }: { b: Budget }) {
  return (
    <div className="node-cost">
      <span>{b.credits == null ? '价格待定' : credits(b)}</span>
      <span>{b.usd == null ? '—' : '≈ ' + usd(b)}</span>
    </div>
  )
}

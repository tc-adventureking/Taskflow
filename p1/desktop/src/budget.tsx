import { useRef } from 'react'
import { ChartNoAxesColumn, ChevronRight, RotateCw, X } from 'lucide-react'
import type { Row, Run } from './bridge'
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
export function CostLine({ cost }: { cost?: Cost }) {
  if (!cost || cost.tokens == null) return null
  return (
    <p className="old-cost">
      {countTokens(cost.tokens)} Tokens · {credits(cost)} · {usd(cost)}
    </p>
  )
}

export function NodeBudget({ row }: { row: Row }) {
  const b = row.budget,
    c = row.cost,
    rate = c?.price
  if (!b?.attempts) return null
  return (
    <section className="budget-detail">
      <h3>
        {b.partial ? '已知用量' : '任务用量'}
        {b.attempts > 1 ? ' · ' + b.attempts + ' 次尝试' : ''}
      </h3>
      {b.tokens == null ? (
        <p>等待 Agent 上报用量</p>
      ) : (
        <>
          <div className="cost-totals">
            <strong>{countTokens(b.tokens)} Tokens</strong>
            <NodeCost b={b} />
          </div>
          {b.input != null && (
            <dl className="splits">
              <dt>普通输入</dt>
              <dd>{countTokens(b.input)}</dd>
              <dt>缓存命中</dt>
              <dd>{countTokens(b.cached)} · {cacheRate(b)}</dd>
              {!!b.written && (
                <>
                  <dt>缓存写入</dt>
                  <dd>{countTokens(b.written)}</dd>
                </>
              )}
              <dt>输出{b.reasoning ? '（含推理 ' + countTokens(b.reasoning) + '）' : ''}</dt>
              <dd>{countTokens(b.output)}</dd>
            </dl>
          )}
          {!!b.partial && <p>有 {b.partial} 次尝试的用量或价格不全，合计仅包含已知值。</p>}
          {b.attempts > 1 && (
            <>
              <small>本次尝试</small>
              <CostLine cost={c} />
            </>
          )}
          {rate?.credits && (
            <details className="price-notes">
              <summary>
                {c?.backfill ? '历史回算' : '本次锁价'} · {date(rate.checked)}
              </summary>
              <p>{row.model} · 标准速度，每百万 Tokens 按普通输入、缓存命中、输出依次计价。</p>
              <p>
                积分　{rate.credits.join(' / ')}
                <br />
                美元　{rate.short?.slice(0, 3).join(' / ')}
              </p>
              {!!c?.long?.some((x) => x > 0) && <p>长上下文美元　{rate.long?.slice(0, 3).join(' / ')}</p>}
              {!!c?.written && (
                <p>写入按 30 分钟价格估算，每百万 {rate.short?.[3]} 美元。积分按普通输入计。</p>
              )}
            </details>
          )}
        </>
      )}
    </section>
  )
}

export function UsagePanel({
  run,
  pricing,
  refresh,
  select,
}: {
  run: Run
  pricing?: Pricing
  refresh: () => void
  select: (id: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const s = run.estimate, x = run.charges
  const b = run.budget
  if (!b) return null
  const u=run.unified
  if(u){
    const range=(a?:number|null,z?:number|null)=>a==null||z==null?'未知':a.toFixed(6)+(a===z?'':' – '+z.toFixed(6))+' USD'
    const val=(x?:number|null)=>x==null?'未知':countTokens(x)
    return <>
      <button className="budget-total" aria-label="查看用量与预算" onClick={()=>dialog.current?.showModal()}>已知小计 · {val(u.tokens)} Tokens · {range(u.low,u.high)}</button>
      <dialog ref={dialog} className="budget-box" aria-label="用量与预算">
        <div className="budget-head"><strong>经理与节点 · 已知小计</strong><button onClick={()=>dialog.current?.close()}>关闭</button></div>
        <p>输入 {val(u.input)} · 命中 {val(u.cached)}（{u.hitRate==null?'未知':(100*u.hitRate).toFixed(1)+'%'}） · 输出 {val(u.output)}</p>
        <p>API 等价 {range(u.low,u.high)} · Codex 已知积分 {u.codexCredits?.toFixed(4)??'未知'} · 实扣未知</p>
        <p>用量缺失 {u.missing} · 无报价 {u.unpriced} · 当前轮结束时补录</p>
        {u.rows.map((r,i)=><p key={i}>{r.role} · {r.route} · {r.model??'型号未知'} {r.failed?' · 失败':''}<br/>输入含缓存 {r.tokens!=null&&r.output!=null?val(r.tokens-r.output):'未知'} · 命中 {val(r.cached)} · 输出 {val(r.output)} · {range(r.low,r.high)}{r.resolved&&<><br/>请求 {r.requested} · 适配器 {r.resolved} · 服务端 {r.reported??'未独立回报'}</>}</p>)}
        <small>{u.source}</small>
      </dialog>
    </>
  }
  const stage = run.stageBudget
  const combined: Usage | undefined = x && (x.pm || stage) ? {
    tokens: (b.tokens ?? 0) + (x.pm?.tokens ?? 0) + (stage?.tokens ?? 0),
    credits: x.known,
    usd: b.usd == null || (x.pm && x.pm.usd == null) ? null : b.usd + (x.pm?.usd ?? 0) + (stage?.usd ?? 0),
    input: (b.input ?? 0) + (x.pm?.input ?? 0) + (stage?.input ?? 0),
    cached: (b.cached ?? 0) + (x.pm?.cached ?? 0) + (stage?.cached ?? 0),
    output: (b.output ?? 0) + (x.pm?.output ?? 0) + (stage?.output ?? 0),
    written: (b.written ?? 0) + (x.pm?.written ?? 0) + (stage?.written ?? 0),
  } : undefined
  const pmCost: Usage | undefined = x && (x.pm || stage) ? {
    tokens: x.pm || stage?.tokens != null ? (x.pm?.tokens ?? 0)+(stage?.tokens ?? 0) : null,
    credits: x.pm || stage?.credits != null ? x.managerKnown ?? x.pm?.credits ?? null : null,
    usd: x.pm?.usd != null || stage?.usd != null ? (x.pm?.usd ?? 0)+(stage?.usd ?? 0) : null,
  } : undefined
  const manager = run.plan.nodes.find(n => n.mode === 'pm')
  const solo = !!manager && run.plan.nodes.length === 1
  const shown = combined ?? b
  const scope = combined ? (x?.complete ? '全组' : '全组已知') : '节点'
  const stopped = ['failed','cancelled','interrupted'].includes(run.status)
  const updating = pricing?.pending
  const cooldown = !!pricing?.attempted && Date.now() / 1000 - pricing.attempted < 15
  return (
    <>
      <button
        className="budget-total"
        aria-label="查看用量与预算"
        aria-haspopup="dialog"
        onClick={() => dialog.current?.showModal()}
      >
        <ChartNoAxesColumn size={15} />
        {s && x ? (
          <>
            <span>{x.complete ? '全组估价' : '已知小计'}</span>
            <b>{x.known.toFixed(2)} / {s.target.toFixed(2)} 积分</b>
            <i />
            <span className={x.forecast > s.target ? 'over-limit' : ''}>
              {x.complete ? '含主会话' : !x.pm ? '主会话待计' : stopped ? '已含主会话' : '预计 '+x.forecast.toFixed(2)}
            </span>
          </>
        ) : b.tokens == null ? (
          '用量与预算'
        ) : (
          <>
            {!!b.partial && <span>已知</span>}
            <span>节点合计</span>
            <b>{countTokens(b.tokens)} Tokens</b>
            <i />
            {credits(b)}
            <i />
            {usd(b)}
          </>
        )}
        <ChevronRight size={14} />
      </button>
      <dialog className="budget-box" ref={dialog} aria-label="用量与预算">
        <div className="budget-head">
          <h2>用量与预算</h2>
          <button title="关闭用量" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </div>
        {s && x && <section className="run-spend">
          <div><strong>全流程预算</strong><span>目标 {s.target.toFixed(2)} 积分</span></div>
          <progress value={Math.min(x.known,s.target)} max={s.target} aria-label="已知费用占预算比例" />
          <div><span>{x.complete ? '全组估价' : '已知用量估价'} {x.known.toFixed(2)}</span>
            <b className={x.remaining < 0 ? 'over-limit' : ''}>{x.remaining < 0 ? '超出 ' : x.complete ? '剩余 ' : '暂余 '}{Math.abs(x.remaining).toFixed(2)} 积分</b></div>
          <p>项目经理 · {s.primary}<br/>{x.pm ? countTokens(x.pm.tokens)+' Tokens · '+x.pm.credits.toFixed(3)+' 积分' : '本轮用量未取得，未计入小计'}</p>
          {run.managerStages?.map((phase,i)=><p key={i}>经理{phase.phase==='repair'?'修订 '+phase.revision:'开发'} · {phase.model} {phase.effort}<br/>{countTokens(phase.cost.tokens)} Tokens · {phase.cost.credits == null ? '用量待核' : credits(phase.cost)} · {phase.status==='submitted'?'已提交':phase.status==='failed'?'未提交':'运行中'}{phase.limits && <><br/>阶段上限 {phase.limits.hard} 秒 · 首次输出 {phase.limits.first} 秒 · 停滞 {phase.limits.idle} 秒</>}{phase.stopReason && <><br/>{phase.stopReason==='first_output'?'首段输出超时':phase.stopReason==='stalled'?'输出停滞':phase.stopReason==='deadline'?'达到阶段上限':'阶段已停止'}</>}</p>)}
          {stage && <p>经理已知合计 · {x.managerKnown?.toFixed(3)} 积分</p>}
          {manager && <p className="assignment"><b>{solo ? '经理独立交付' : '经理与 '+(run.plan.nodes.length-1)+' 个节点协作'}</b>{manager.reason && <><br/>{manager.reason}</>}</p>}
          {solo ? null : <p>独立节点 · {s.worker}<br/>{countTokens(b.tokens)} Tokens · {b.credits == null ? '等待上报' : credits(b)}</p>}
          {run.projectFacts && <p>已核对 {Object.keys(run.projectFacts).length} 份项目源码 · 引用开销已纳入启动估价</p>}
          <p>{x.complete ? '已交付' : stopped ? '未交付' : run.status==='delivered' ? '已交付，费用待核' : '预计完成 '+x.forecast.toFixed(2)+' 积分'} · 单人参考 {s.solo.toFixed(2)} 积分
            {!stopped && !stage?.partial && x.premium != null && ' · '+(x.premium>0?'+':'')+x.premium.toFixed(1)+'%'}</p>
          {s.perNode && <div className="role-rates">{run.plan.nodes.map(n => {
            const row=run.tasks[n.id], rate=s.perNode?.[n.id]
            return <div key={n.id}><span>{n.id} · {n.role || n.title}</span><span>{row?.model || rate?.model} · {row?.effort || rate?.effort || '主会话'}</span></div>
          })}</div>}
          {s.successCost?.credits != null && <p>计入历史首检失败风险后约 {s.successCost.credits.toFixed(2)} 积分 · {s.successCost.samples} 个同类观察，供规划参考</p>}
          {s.schedule && solo && <p className="schedule">预计开发 {s.schedule.peak.toFixed(1)} 秒 · 未启动独立节点</p>}
          {s.schedule && !solo && <p className="schedule">启动时预计开发 {s.schedule.peak.toFixed(1)} 秒 · {s.schedule.dispatch==='listed'?'按计划顺序':'动态调度'}<br/>
            经理 {s.schedule.pmSeconds.toFixed(1)} 秒 / 独立分支 {s.schedule.workerSeconds.toFixed(1)} 秒<br/>
            预计经理等待 {s.schedule.pmWait.toFixed(1)} 秒，未计入规划及集成</p>}
          {s.stress != null && <p className={s.atRisk ? 'over-limit' : ''}>用量上浮情景 · {s.stress.toFixed(2)} 积分{s.atRisk ? ' · 可能超预算' : ''}{run.plan.budgetReason && <><br/>{run.plan.budgetReason}</>}</p>}
          {run.workTiming && <p className="work-timing">协作窗口 {run.workTiming.overlap.toFixed(1)} 秒 · 首次提交<br/>
            经理等待 {run.workTiming.pmWait.toFixed(1)} 秒 / 节点等待 {run.workTiming.workerWait.toFixed(1)} 秒</p>}
          <p>{s.total != null && <>启动估价 {s.total.toFixed(2)} 积分 · </>}{s.basis}<br/>按标准速度估算，目标用于提醒。主会话按发起回合统计。</p>
        </section>}
        <div className="cost-summary">
          <div>
            <small>{scope} Tokens</small>
            <b>{countTokens(shown.tokens)}</b>
          </div>
          <div>
            <small>预估积分</small>
            <b>{amount(shown.credits, 2)}</b>
          </div>
          <div>
            <small>API 等值</small>
            <b>{usd(shown)}</b>
          </div>
        </div>
        <p className="cache-stats">{scope}输入命中率 {cacheRate(shown)} · 未缓存 {countTokens(shown.input)} · 已缓存 {countTokens(shown.cached)} · 输出 {countTokens(shown.output)}<br />{combined ? '含项目经理及已上报的节点，按各自型号分别计价。' : '节点合计含缓存，按类型估价。主对话另计。'}</p>
        <div className="cost-grid cost-labels">
          <span>任务</span>
          <span>Tokens</span>
          <span>积分</span>
          <span>美元</span>
        </div>
        {run.plan.nodes.map((n) => {
          const u = n.mode === 'pm' ? pmCost : run.tasks[n.id]?.budget
          return (
            <button
              key={n.id}
              className="cost-grid"
              title={n.title}
              onClick={() => {
                dialog.current?.close()
                select(n.id)
              }}
            >
              <span>
                {n.id}　{n.title}
              </span>
              <span>{n.mode === 'pm' && !u ? '主会话' : countTokens(u?.tokens)}</span>
              <span>{u ? amount(u.credits, 2) : '—'}</span>
              <span>{u ? usd(u) : '—'}</span>
            </button>
          )
        })}
        <p>{solo ? (stage ? "经理用量含已上报的开发和修订阶段。" : "仅计经理所在的主回合。") : "节点共 "+b.attempts+" 次执行，含重试。"}点击任务查看明细。</p>
        {!!stage?.partial && <p className="rate-error">{stage.partial} 次经理阶段用量待核，合计仅含已知值。</p>}
        {!!b.partial && (
          <p className="rate-error">{b.partial} 次尝试的用量或价格不全，合计仅包含已知值。</p>
        )}
        <div className="rate-row">
          <b>OpenAI 标准费率</b>
          {pricing && (
            <button disabled={updating || cooldown} onClick={refresh}>
              <RotateCw size={13} />
              {updating ? '检查中' : cooldown ? '刚刚检查' : '更新价格'}
            </button>
          )}
        </div>
        {pricing && <p>最近核验 {time(pricing.checked)} · 面板使用期间每 24 小时检查一次。</p>}
        {(pricing?.error || pricing?.stale) && !updating && (
          <p className="rate-error">
            正在沿用上次核验的价格。{pricing?.error ? '上次更新失败，约 1 小时后重试。' : '价格待更新。'}
          </p>
        )}
        <p>{b.backfill ? '早期任务按内置价格回算。' : ''}每次执行单独锁价，更新仅影响后续执行。</p>
        <p>积分和美元按同一用量分别估算，不能相加。实际扣费和套餐剩余额度以账号为准。</p>
      </dialog>
    </>
  )
}

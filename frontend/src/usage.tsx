import type { RefObject } from 'react'
import type { NativeUsage, Plan } from './bridge'
import { json } from './bridge'
import { countTokens } from './budget'

type Role = 'manager' | 'node' | 'route'
type RoleMeter = { input?:number|null, output?:number|null, cached?:number|null, credits?:number|null }
type Meter = {
  byRole?: Partial<Record<Role, RoleMeter>>, reported?:RoleMeter, missing?:string[],
  unknownByField?:Record<string,string[]>, unknownCredits?:string[]
}
const roles: [Role,string][] = [['node','独立 Worker 节点'],['manager','经理上报'],['route','路线用量上报']]
const known=(x:number|null|undefined)=>x==null?'未上报':countTokens(x)
function total(row?:RoleMeter) {
  return row?.input!=null&&row.output!=null?row.input+row.output:null
}
function totalText(row?:RoleMeter) {
  const n=total(row)
  return n!=null?countTokens(n)+' Tokens':
    row?.input!=null||row?.output!=null?'部分上报':'未上报'
}
function nativeTotal(u:NativeUsage){
  // DSH rc.3 has disjoint uncached input, cache reads, cache writes and output.
  // This is the sum of the four projection buckets, not a provider invoice.
  return u.uncachedInputTokens+u.cacheReadTokens+u.cacheWriteTokens+u.outputTokens
}
export function usageSummary(source:string,native:NativeUsage|undefined,meter?:Meter){
  const node=meter?.byRole?.node
  return source==='DSH'
    ? 'DSH 会话已知 '+(native?countTokens(nativeTotal(native))+' Tokens':'未读取')+' · Worker 已知 '+totalText(node)
    : 'TaskFlow 账本已知 '+totalText(meter?.reported)+' · Worker '+totalText(node)
}
function NativeCard({native,model}:{native:NativeUsage,model?:string}){
  const input=native.uncachedInputTokens+native.cacheReadTokens+native.cacheWriteTokens
  const n=nativeTotal(native)
  const rate=input?100*native.cacheReadTokens/input:null
  const metrics=[
    ['uncached','未缓存输入',native.uncachedInputTokens,'普通输入'],
    ['cached','缓存读取',native.cacheReadTokens,rate==null?'命中占比未知':'命中占比 '+rate.toFixed(1)+'%'],
    ['written','缓存写入',native.cacheWriteTokens,'独立输入分项'],
    ['output','模型输出',native.outputTokens,'投影所报输出'],
  ] as const
  return <section className="usage-hero" data-usage-scope="dsh">
    <div className="usage-title"><div><span className="usage-kicker">DSH 主会话</span><h3>已知累计用量</h3></div>
      <span className="usage-chip" title={model?'主会话最近使用 · '+model:'最近使用的模型未上报'}>{model?'最近使用 · '+model:'模型未知'}</span></div>
    <div className="usage-total"><strong data-total={n}>{countTokens(n)}</strong><span>Tokens</span></div>
    <p className="usage-sub">来自 DSH tokenUsage 完整持久会话投影，不依赖当前可见消息窗口；不按最近模型归集。</p>
    <div className="usage-bar" role="img" aria-label={'已报用量构成：'+metrics.map(([,label,v])=>label+' '+countTokens(v)).join('，')}>
      {n>0&&metrics.filter(([,_,v])=>v>0).map(([key,,v])=><i key={key} className={key} style={{width:100*v/n+'%'}}/>)}
    </div>
    <div className="usage-cards">{metrics.map(([key,label,v,desc])=><div className="usage-card" key={key} data-bucket={key}>
      <small><i className={'dot '+key}/>{label}</small><strong>{countTokens(v)}</strong><span>{desc}</span>
    </div>)}</div>
    <p className="usage-note">缓存命中占比＝缓存读 ÷（未缓存输入＋缓存读＋缓存写）。四个分项只计一次。统计整段当前会话已记录用量，包括与本任务无关的历史。0 只表示投影分项为 0。</p>
    <p className="usage-note">这不是完整账单：未上报、未纳入投影的压缩摘要等用量不保证覆盖；不推算调用次数或实际金额。</p>
  </section>
}
export function UsageDialog({dialog,source,nativeUsage,sessionModel,meter,plan,decision}:{
  dialog:RefObject<HTMLDialogElement|null>,source:string,nativeUsage?:NativeUsage,sessionModel?:string,meter?:Meter,plan:Plan,decision:unknown
}){
  const aggregate=meter?.reported
  return <dialog ref={dialog} className="budget-box usage-dialog" aria-label="用量与预算">
    <div className="budget-head"><strong>用量与预算</strong><button onClick={()=>dialog.current?.close()}>关闭</button></div>
    <div className="usage-view">
      {source==='DSH'?(nativeUsage
        ?<NativeCard native={nativeUsage} model={sessionModel}/>
        :<section className="usage-empty" data-usage-scope="dsh"><strong>DSH 主会话用量暂未知</strong><span>当前会话未提供有效 tokenUsage 投影；没有读取会话尾部或猜测用量。</span></section>)
      :<section className="usage-empty" data-usage-scope="codex"><strong>Codex 主会话</strong><span>此面板未获得 Codex 原生会话用量；下面只显示 TaskFlow 账本已上报数据。</span></section>}
      <section className="usage-workers" data-usage-scope="ledger">
        <div className="usage-section-head"><h3>TaskFlow 当前运行账本</h3><span className="usage-chip muted">按角色分列</span></div>
        <div className="usage-worker-total" data-role="aggregate"><div><small>账本全部角色已知合计</small><strong>{totalText(aggregate)}</strong></div>
          <div><small>账本已知积分</small><strong>{known(aggregate?.credits)}</strong></div></div>
        <div className="usage-roles">{roles.map(([key,label])=>{
          const row=meter?.byRole?.[key]
          return <div className="usage-role" key={key} data-role={key}>
            <div><small>{label}</small><strong>{totalText(row)}</strong></div>
            <div className="usage-role-meta"><span>输入 {known(row?.input)}</span><span>缓存读 {known(row?.cached)}</span><span>输出 {known(row?.output)}</span><span>积分 {known(row?.credits)}</span></div>
          </div>
        })}</div>
        <p className="usage-note">账本输入已含缓存，缓存读不额外相加。未上报不等于 0，也不意味着没有独立 Worker。</p>
        {Boolean(meter?.missing?.length)&&<p className="usage-note">尚缺 {meter?.missing?.length} 个节点尝试的最终上报，账本可能不完整。</p>}
        <p className="usage-note">积分上限：{plan.budget??'未指定'}{plan.budgetReason?' · '+String(plan.budgetReason):''}。</p>
      </section>
      <p className="usage-foot">两种数据范围不同，经理上报也可能与 DSH 主会话重叠，不能跨来源相加。Tokens 不等于金额；这里不额外写入账本，调度预算规则不变。</p>
      <details className="usage-advanced"><summary>高级信息：原始数据</summary>{source==='DSH'&&<><h4>DSH 已知分项</h4><pre>{json(nativeUsage||null)}</pre></>}<h4>TaskFlow 账本</h4><pre>{json(meter||null)}</pre><h4>调度决策</h4><pre>{json(decision)}</pre></details>
    </div>
  </dialog>
}

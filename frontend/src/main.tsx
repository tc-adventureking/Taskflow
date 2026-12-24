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
  LayoutGrid,
  Undo2,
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
import { MessageCircle, ShieldCheck, CornerDownRight } from 'lucide-react'
import { host, hostInfo, call, init, present, titles, checkpoint, cmd, json, clock, type Row, type Run, type Plan, type Task, type State, type View } from './bridge'
import { Inspection } from './inspection'
import './style.css'
import { NodeCost, countTokens } from './budget'
import { SessionLine, SessionView } from './session'
import { Avatar, Roster, identity, labels, modelOf, progress, role } from './team'
import './team.css'
import './panel.css'
import { levels, arrange, paths as traceEdges } from './topology'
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
const ui = createContext({
  run: null as Run | null,
  ns: [] as Task[],
  rows: {} as Record<string, Row>,
  pick: (x: string) => {},
  selected: '',
  final: '',
  edit: false,
  view: null as View | null,
  persist: (change: any) => {},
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
        : t?.local ? '本地执行' : '型号未知'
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
function Edges({ host, vertical }: { host: React.RefObject<HTMLDivElement | null>, vertical:boolean }) {
  const { ns, rows, selected, edit } = useContext(ui)
  const paths = useRef<SVGSVGElement>(null)
  useEffect(() => {
    const panel = host.current,
      svg = paths.current
    if (!panel || !svg) return
    let frame = 0
    const paint = () => {
      const base = panel.getBoundingClientRect()
      const map = new Map<string, {x:number,y:number,width:number,height:number}>()
      for(const el of panel.querySelectorAll<HTMLElement>('[data-node]')){
        const box=el.getBoundingClientRect()
        map.set(el.dataset.node!,{x:box.left-base.left,y:box.top-base.top,width:box.width,height:box.height})
      }
      const list=Array.from(svg.querySelectorAll<SVGPathElement>('[data-from]'))
      const links=list.map(el=>({from:el.dataset.from!,to:el.dataset.to!}))
      const lines=traceEdges(map,links,vertical)
      list.forEach((el,i)=>{
        if(el.getAttribute('d')!==lines[i])el.setAttribute('d',lines[i])
      })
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
    panel.querySelectorAll<HTMLElement>('[data-node]').forEach(el=>ro.observe(el))
    update()
    return () => {
      observer.disconnect()
      ro.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [host, ns, vertical])
  return (
    <svg className="edges" ref={paths}>
      {['#a3b4c5', '#0c9587', '#4263de'].map((c, i) => (
        <defs key={i}>
          <marker id={'arrow' + i} markerUnits="userSpaceOnUse" viewBox="0 0 7 7" markerWidth="10" markerHeight="10" refX="6" refY="3.5" orient="auto">
            <path d="M0,0 L7,3.5 L0,7 L1.7,3.5Z" fill={c} />
          </marker>
        </defs>
      ))}
      {ns.flatMap((n) =>
        n.needs.map((k) => {
          const i = rows[k]?.status === 'done' ? 1 : edit && (n.id === selected || k === selected) ? 2 : 0
          return (
            <path
              key={JSON.stringify([k,n.id])}
              data-from={k}
              data-to={n.id}
              fill="none"
              stroke={['#a3b4c5', '#0c9587', '#4263de'][i]}
              strokeWidth={selected === n.id || selected === k ? 2.1 : 1.7}
              strokeLinejoin="round" strokeLinecap="round"
              strokeDasharray={i === 0 ? '4 5' : undefined}
              markerEnd={'url(#arrow' + i + ')'}
            />
          )
        }),
      )}
    </svg>
  )
}
function Canvas({ vertical, split }: { vertical: boolean; split: boolean }) {
  const { ns, rows, view, persist } = useContext(ui)
  const root = useRef<HTMLDivElement>(null),
    ctx = useRef<FreeLayoutPluginContext | null>(null)
  // The inspector resizes the wide canvas. Save the user's transform only
  // on entry, never on polling or while moving between team members.
  const saved = useRef<{ scrollX: number; scrollY: number; zoom: number } | null>(null)
  React.useLayoutEffect(() => {
    const config = ctx.current?.playground.config
    if (split && config) saved.current = { ...config.scrollData, zoom: config.zoom }
  }, [split])
  const [previous,setPrevious]=useState<Map<string,{x:number,y:number}>|null>(null)
  function autoPositions(){return arrange(ns,vertical,id=>Boolean(rows[id]?.budget))}
  function reflow(undo=false){
    const c=ctx.current
    if(!c)return
    const before=new Map(c.document.toJSON().nodes.map(n=>[n.id,{...n.meta!.position!}]))
    const next=undo&&previous?previous:autoPositions()
    for(const [key,point] of next)c.operation.updateNodePosition(key,point)
    setPrevious(undo?null:before)
    saved.current=null
    requestAnimationFrame(()=>{if(ctx.current===c)c.document.fitView(false)})
  }
  const props = useMemo<FreeLayoutProps>(() => {
    const initial=autoPositions()
    const nodes=ns.map(n=>({
      id:n.id,type:'task',data:{},
      meta:{position:view?.xy?.[n.id]?{x:view.xy[n.id][0],y:view.xy[n.id][1]}:initial.get(n.id)!}
    }))
    return {
      readonly: true,
      enableReadonlyNodeDragging: true,
      // FlowGram spells this option "ineractiveType" in its public API.
      playground: { ineractiveType: 'MOUSE' },
      scroll: { disableScrollBar: true },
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
        requestAnimationFrame(() => {
          if (ctx.current!==c) return
          if (view) void c.playground.config.scroll({scrollX:view.x,scrollY:view.y,zoom:view.z},false)
          else c.document.fitView(false)
        })
      },
    }
  }, [])
  useEffect(() => {
    const board = root.current!
    let timer = 0
    const capture = () => {
      const c = ctx.current
      if (!c) return
      const config = c.playground.config
      const xy = Object.fromEntries(c.document.toJSON().nodes.map(n=>{
        const p = n.meta!.position!
        return [n.id,[p.x,p.y]]
      }))
      persist({x:config.scrollData.scrollX,y:config.scrollData.scrollY,z:config.zoom,xy})
    }
    const later=()=>{clearTimeout(timer);timer=window.setTimeout(capture,65)}
    const events=['wheel','pointerup','pointercancel','click','keydown']
    events.forEach(k=>board.addEventListener(k,later,true))
    let dragging=false
    const down=()=>{dragging=true}
    const up=()=>{if(dragging)later();dragging=false}
    board.addEventListener('pointerdown',down,true)
    window.addEventListener('pointerup',up)
    const firstCapture=view?0:window.setTimeout(capture,400)
    window.addEventListener('pagehide',capture)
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
      events.forEach(k=>board.removeEventListener(k,later,true))
      board.removeEventListener('pointerdown',down,true)
      window.removeEventListener('pointerup',up)
      window.removeEventListener('pagehide',capture)
      clearTimeout(timer)
      clearTimeout(firstCapture)
      ctx.current=null
      board.removeEventListener('wheel', wheel, true)
      board.removeEventListener('keydown', keys, true)
      board.removeEventListener('pointerdown', focusCanvas, true)
    }
  }, [])
  useEffect(() => {
    let first = true
    const ro = new ResizeObserver(() => {
      if (first) { first=false;return }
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
    <div ref={root} className="board" tabIndex={0} aria-label="任务拓扑，拖动空白处平移，滚轮缩放，上下方向键移动">
      <FreeLayoutEditorProvider {...props}>
        <EditorRenderer className="editor" />
      </FreeLayoutEditorProvider>
      <Edges host={root} vertical={vertical} />
      <div className="zoom">
        {previous&&<button title="撤销排布" aria-label="撤销排布" onClick={()=>reflow(true)}><Undo2/></button>}
        <button title="自动排布" onClick={()=>reflow()}><LayoutGrid/>自动排布</button>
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
      .map((t) => ({ ...t, needs: (t.needs||[]).filter((d) => d !== k) }))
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
        任务说明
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
              checked={(n.needs||[]).includes(t.id)}
              onChange={(e) =>
                patch({
                  needs: e.target.checked ? [...(n.needs||[]), t.id] : (n.needs||[]).filter((x) => x !== t.id),
                })
              }
            />
            {t.id}　{t.title}
          </label>
        ))}

      <label>并发上限<input value={p.limit??4} type="number" min="1" max="4" onChange={e=>change({...p,limit:Number(e.target.value)})}/></label>
      <label>预算上限（积分）<input value={p.targetCredits??p.budget??''} type="number" min="0" step="any" placeholder="未指定" onChange={e=>change({...p,budget:e.target.value===''?undefined:Number(e.target.value),targetCredits:!p.targetCredits||e.target.value===''?undefined:Number(e.target.value)})}/></label>
      <small>新增任务由当前经理会话提交。已有动作和必测原样保留，修改说明不会更换执行动作。</small>
      <button className="danger" disabled={p.nodes.length===1} onClick={remove}><Trash2/>删除节点</button>
    </div>
  )
}

type Writer=ReturnType<typeof checkpoint>
type Entry={id:string,v:number,phase:string,name?:string}
const blank=(id:string):Task=>({id,title:'',task:'',needs:[],who:'manager'})
function App(){
 const [rows,list]=useState<Entry[]>([]),[data,display]=useState<{s:State,w:Writer}|null>(null)
 const [error,warn]=useState(''),[ready,setReady]=useState(false),[session,watch]=useState(false)
 const ref=useRef(data),selected=useRef(''),serial=useRef(0),reading=useRef(false)
 const [fresh,create]=useState(false),[loading,load]=useState(false)
 async function refresh(id?:string,reset=false){
   if(id===undefined&&reading.current)return
   if(id!==undefined){selected.current=id;load(true)}
   const token=++serial.current;reading.current=true
   try{
     const entries:Entry[]=await call('history')
     if(token!==serial.current)return
     const key=selected.current||entries[0]?.id
     const s:State|undefined=key?await call('status',{id:key}):undefined
     if(token!==serial.current)return
     let next=null
     if(s){
       // Valid graph IDs include constructor and toString. Only stored entries count.
       for(const k of ['done','refresh','awaiting'])s[k]=Object.assign(Object.create(null),s[k])
       let w=ref.current?.w
       if(reset||!w||ref.current?.s.id!==s.id||ref.current?.s.v!==s.v){
         const state=await call('view_load',{id:s.id,v:s.v})
         if(token!==serial.current)return
         w=checkpoint(s,state,msg=>{
           if(ref.current?.w!==w)return
           warn('未保存布局 · '+msg)
           if(['view_changed','stale'].includes(msg))void refresh(s.id,true)
         })
       }
       next={s,w}
     }
     if(ref.current?.w!==next?.w)void ref.current?.w.flush()
     ref.current=next;display(next);list(entries);setReady(true)
   }catch(e:any){if(token===serial.current){warn(e.message);if(id!==undefined)selected.current=ref.current?.s.id||''}}
   finally{if(token===serial.current){reading.current=false;load(false)}}
 }
 useEffect(()=>{
   let timer=0
   init().then(()=>{void refresh();timer=window.setInterval(()=>void refresh(),2400)}).catch(e=>warn(e.message))
   const flush=()=>queueMicrotask(()=>void ref.current?.w.flush())
   addEventListener('pagehide',flush)
   return ()=>{clearInterval(timer);removeEventListener('pagehide',flush)}
 },[])
 const s=data?.s,m=s?.meter.reported,hu=host==='DSH'?hostInfo.usage:undefined
 const active=s?{state:s.phase==='running'?'active':'idle',model:hu?.model?'DSH · '+hu.model:host+' · Taskflow',turns:s.v,tools:s.attempts.length,
    tokens:m.input!=null&&m.output!=null?m.input+m.output:hu?.total,question:String(s.plan.name||s.id),
    events:[...s.events.map(e=>({kind:'tool',body:[e.event,e.node,e.phase,e.error].filter(Boolean).join(' · '),at:new Date(e.at*1000).toISOString()})),
    ...s.mail.map(e=>({kind:'user',body:e.sender+' → '+e.to+'  '+e.text,at:new Date(e.at*1000).toISOString()}))].sort((a,b)=>a.at.localeCompare(b.at))}:undefined
 const newState:State={id:'',v:0,phase:'draft',plan:{name:'新工作流',nodes:[blank('T1')],limit:2},done:{},refresh:{},attempts:[],running:[],usage:[],events:[],mail:[],decision:{},meter:{reported:{}}}
 const work=fresh?{s:newState,w:null}:data
 return <>
 <header><span className="mark"><Workflow/></span><b>任务拓扑</b><small>{host}</small>
 <button className="native-pm" aria-pressed={session} onClick={()=>watch(!session)}><MessageCircle size={14}/>当前会话</button>
 <div className="grow"/>
 <button title="刷新" onClick={()=>{warn('');void refresh(selected.current)}}><RefreshCw/></button>
 <select aria-label="选择运行或草稿" disabled={loading} value={fresh?'new':s?.id||''} onChange={e=>{
    const id=e.target.value;watch(false);warn('');create(id==='new')
    if(id!=='new')void refresh(id)
 }}>
 {!s&&<option value="">流程与草稿</option>}
 {rows.map(r=><option key={r.id} value={r.id}>{String(r.name||r.id.slice(0,7))} · v{r.v} · {titles[r.phase]||r.phase}</option>)}
 <option value="new">新建流程</option></select></header>
 {!ready?<div className="loading">{error||'正在连接本机调度器…'}<button onClick={()=>void refresh('')}>重新连接</button></div>:
 session||!work?<SessionView data={active} hasOffer={s?.phase==='approval'} hasRun={!!work} issue={error} openGraph={()=>watch(false)}/>:
 <>
 {active&&!fresh&&<SessionLine data={active} open={()=>watch(true)}/>}
 <Board key={work.s.id+':'+work.s.v+':'+(work.w?.generation??'draft')} {...work} loading={loading} error={error} warn={warn} refresh={(id?:string)=>{if(id!==undefined)create(false);void refresh(id??selected.current)}} cancel={()=>create(false)}/>
 </>}
 </>
}
function Board({s,w,error,warn,refresh,cancel,loading}:{s:State,w:Writer|null,error:string,warn:(e:string)=>void,refresh:(id?:string)=>void,cancel:()=>void,loading:boolean}){
 const start=w?.current
 const [selected,pick]=useState(start?.selected||s.plan.nodes[0].id),[detail,inspect]=useState(start?.detail||false)
 const [tab,show]=useState(start?.tab||'任务'),[all,whole]=useState(start?.all||false)
 const [draft,edit]=useState<Plan|null>(!w?s.plan:null),[busy,setBusy]=useState(false)
 const [vert,vertical]=useState(innerWidth<860),[letter,type]=useState(''),[reply,answer]=useState<number>()
 const [dialog,ask]=useState<{op:string,label:string,args:any,phase:string}|null>(null)
 const [expanded,expand]=useState(start?.expanded||[false,false,false,false])
 const scroll=useRef<HTMLDivElement>(null),back=useRef<HTMLButtonElement>(null),budget=useRef<HTMLDialogElement>(null)
 const run=present(s,draft||s.plan,!!draft),p=run.plan,ns=p.nodes,rows=run.tasks,phase=s.phase
 const n=ns.find(x=>x.id===selected)||ns[0],t=rows[n.id],preview=phase==='approval',final=ends(ns).at(-1)?.id||n.id
 const attempts=s.attempts.filter(a=>a.node===n.id)
 const persist=useMemo(()=> (v:Partial<View>)=>w?.update(v),[w])
 useEffect(()=>{
   const resize=()=>vertical(innerWidth<860)
   addEventListener('resize',resize);return ()=>removeEventListener('resize',resize)
 },[])
 React.useLayoutEffect(()=>{
   if(!draft&&scroll.current)scroll.current.scrollTop=w?.current?.scroll||0
   if(detail&&!draft)back.current?.focus({preventScroll:true})
 },[n.id,detail,tab,!!draft])
 function choose(id:string,page='任务',full=false){
   pick(id);inspect(true);show(page);whole(full)
   if(id!==selected){type('');answer(undefined)}
   if(!draft)persist({selected:id,tab:page,detail:true,scroll:0,all:full})
 }
 function close(){
   inspect(false);persist({detail:false})
   requestAnimationFrame(()=>document.querySelector<HTMLButtonElement>('[data-node="'+n.id+'"]')?.focus({preventScroll:true}))
 }
 const open=(op:string,label:string,args:object={})=>ask({op,label,phase,args:{...cmd(s),...args}})
 async function runOp(op:string,args:any){
   if(busy||loading)return
   warn('');setBusy(true);ask(null)
   try{
     const result=await call(op,args)
     if(op==='send'){type('');answer(undefined)}
     // Keep the editor until the server snapshot replaces it. A failed write preserves the draft.
     refresh(result.id||s.id)
   }catch(e:any){warn(e.message);refresh()}finally{setBusy(false)}
 }
 function add(){
   let i=1;while(ns.some(x=>x.id==='T'+i))i++
   const node=blank('T'+i);edit({...draft!,nodes:[...draft!.nodes,node]});choose(node.id)
 }
 function submit(){
   if(draft!.nodes.some(x=>!x.task?.trim()&&!x.action&&!x.workspace&&!('action' in x)))return warn('请补充手动节点的任务说明')
   open(w?'revise':'propose',w?'确认任务图变更':'提交新提案',{plan:draft})
 }
 const signature=JSON.stringify([!!draft,vert,ns.map(x=>[x.id,x.needs])])
 const msg=error||s.error||s.decision.block||(s.draining?.length?'旧进程退出前仍占用工位':s.decision.overrideEvidence?.accepted===false?'覆盖依据未通过，沿用自主选择':'')
 const m=s.meter.reported,hu=host==='DSH'?hostInfo.usage:undefined
 const info=(index:number,title:string,value:any)=><details open={expanded[index]} onToggle={e=>{
   const on=e.currentTarget.open;if(expanded[index]===on)return
   const next=expanded.map((x,i)=>i===index?on:x);expand(next);persist({expanded:next})
 }}><summary>{title}</summary><pre>{json(value)}</pre></details>
 const hold=s.held?.includes(n.id)
 return <ui.Provider value={{ns,rows,run,pick:choose,selected:n.id,edit:!!draft,final,view:draft?null:w?.current||null,persist:draft?()=>{}:persist}}>
 <section className="heading"><div><h1>{String(p.name||'未命名流程')}</h1>
 <div className="meta"><span className={'status '+phase}>{draft?'编辑中':titles[phase]||phase}</span>
 {!draft&&<span>{s.progress.join(' / ')} 已通过 · v{s.v}</span>}
 <span>并发上限 {p.limit??4}</span>
 {preview&&!draft&&<span className="delta">{s.v===1?'产品经理提案':'变更预览'} · {ns.length} 个任务</span>}</div>
 {!draft&&<button className="budget-total" onClick={()=>budget.current?.showModal()}>{hu?<>DSH 主会话累计 <b>{countTokens(hu.total)}</b> Tokens · 节点小计 {m.input!=null&&m.output!=null?countTokens(m.input+m.output):'未上报'}</>:<>已知小计 · {m.input!=null&&m.output!=null?countTokens(m.input+m.output):'未上报'} Tokens · {m.credits??'未知'} 积分</>}</button>}
  <dialog ref={budget} className="budget-box usage-dialog" aria-label="用量与预算">
   <div className="budget-head"><strong>用量与预算</strong><button onClick={()=>budget.current?.close()}>关闭</button></div>
   <div className="usage-view">
    {hu?(()=>{
     const inputAll=hu.input+hu.cachedRead+hu.cachedWrite
     const rate=inputAll?100*hu.cachedRead/inputAll:0
     const pct=(n:number)=>hu.total?Math.max(0,100*n/hu.total):0
     return <section className="usage-hero">
      <div className="usage-title"><div><span className="usage-kicker">DSH 主会话</span><h3>累计用量</h3></div><span className="usage-chip">{hu.model||'当前模型'}</span></div>
      <div className="usage-total"><strong>{countTokens(hu.total)}</strong><span>Tokens</span></div>
      <p className="usage-sub">已记录 <b>{countTokens(hu.calls)}</b> 次模型响应 · 每次响应后更新</p>
      <div className="usage-bar" role="img" aria-label={`总量构成：未缓存输入 ${countTokens(hu.input)}，缓存读 ${countTokens(hu.cachedRead)}，缓存写 ${countTokens(hu.cachedWrite)}，输出 ${countTokens(hu.output)}`}>
       {hu.input>0&&<i className="uncached" style={{width:pct(hu.input)+'%'}}/>}
       {hu.cachedRead>0&&<i className="cached" style={{width:pct(hu.cachedRead)+'%'}}/>}
       {hu.cachedWrite>0&&<i className="written" style={{width:pct(hu.cachedWrite)+'%'}}/>}
       {hu.output>0&&<i className="output" style={{width:pct(hu.output)+'%'}}/>}
      </div>
      <div className="usage-cards">
       <div className="usage-card"><small><i className="dot uncached"/>未缓存输入</small><strong>{countTokens(hu.input)}</strong><span>本次新送入的输入</span></div>
       <div className="usage-card"><small><i className="dot cached"/>缓存命中</small><strong>{countTokens(hu.cachedRead)}</strong><span>命中率 <b>{rate.toFixed(1)}%</b></span></div>
       <div className="usage-card"><small><i className="dot output"/>模型输出</small><strong>{countTokens(hu.output)}</strong><span>已生成内容</span></div>
      </div>
      {hu.cachedWrite>0&&<p className="usage-note">另有缓存写入 <b>{countTokens(hu.cachedWrite)}</b> Tokens，已计入总量。</p>}
      <p className="usage-note">缓存命中率按缓存读 ÷（未缓存输入＋缓存读＋缓存写）计算。这里统计整段会话，包含本次预览操作本身。</p>
     </section>
    })():<section className="usage-empty"><strong>主会话用量暂不可用</strong><span>尚未读到当前 DSH 会话的用量记录，稍后会自动重试。</span></section>}
    <section className="usage-workers">
     <div className="usage-section-head"><h3>TaskFlow 节点上报</h3><span className="usage-chip muted">单独核算</span></div>
     {m.input!=null&&m.output!=null?<div className="usage-worker-total"><div><small>独立 worker 已知用量</small><strong>{countTokens(m.input+m.output)} <span>Tokens</span></strong></div><div><small>折算积分</small><strong>{m.credits!=null?countTokens(m.credits):'未报价'}</strong></div></div>:<div className="usage-empty compact"><strong>本轮暂无节点级用量</strong><span>这张任务图由主会话直接完成，没有独立 worker 上报。因此不虚增节点用量或积分，也不把主会话重复计入。</span></div>}
     {p.budget!=null&&<p className="usage-note">节点预算上限：{p.budget} 积分{p.budgetReason?` · ${p.budgetReason}`:''}</p>}
    </section>
    <p className="usage-foot">Token 是数量，不等于金额。DSH 原生用量用于了解上下文与缓存消耗；只有 TaskFlow worker 的已上报用量才参与其积分预算，主会话不重复计费。</p>
    <details className="usage-advanced"><summary>高级信息：原始数据</summary><h4>DSH 主会话</h4><pre>{json(hu||null)}</pre><h4>TaskFlow 节点计量</h4><pre>{json(s.meter)}</pre><h4>调度决策</h4><pre>{json(s.decision)}</pre></details>
   </div>
  </dialog></div>
 <div className="actions">
 {draft?<><button onClick={()=>{if(!w)cancel();else{edit(null);pick(s.plan.nodes[0].id);inspect(false)}}}>取消</button>
 <button disabled={ns.length>=24} onClick={add}><Plus/>添加任务</button>
 <button className="primary" onClick={submit}><Check/>提交提案</button></>:<>
 {preview&&<button className="primary" onClick={()=>open('approve','确认执行')}><Play/>确认执行</button>}
 {phase==='review'&&<button className="primary" onClick={()=>open('merge','合并并交付')}><GitMerge/>合并并交付</button>}
 {phase==='preview'&&<button className="primary" onClick={()=>choose(final,'验收')}><ShieldCheck/>交互核验</button>}
 {['approval','review','repair','conflict'].includes(phase)&&<button onClick={()=>open('reject',preview?'放弃提案':'拒绝交付')}>{preview?'放弃提案':'拒绝交付'}</button>}
 {phase==='running'&&<><button onClick={()=>runOp('pause',cmd(s))}><Pause/>暂停调度</button><button onClick={()=>open('recover','撤销在途任务并恢复')}>恢复</button></>}
 {['paused','blocked','budget'].includes(phase)&&<button onClick={()=>open('resume','继续调度')}><Play/>继续</button>}
 {['running','paused','held','repair','budget','blocked'].includes(phase)&&<button className="danger" onClick={()=>open('stop','停止执行',{confirm:true})}><CircleStop/>停止</button>}
 {phase==='repair'&&<button onClick={()=>open('retry','重试未完成')}><RotateCcw/>重试未完成</button>}
 {phase==='interrupted'&&<button onClick={()=>open('recover','恢复写入')}>恢复写入</button>}
 {['delivered','interrupted'].includes(phase)&&<button onClick={()=>open('rollback','回滚交付')}>回滚</button>}
 {phase==='delivered'&&<button className="primary" onClick={()=>choose(final,'产物',true)}><FileText/>查看交付</button>}
 <button onClick={()=>{edit(structuredClone(s.plan));inspect(true)}}><SquarePen/>编辑流程</button>
 </>}
 </div></section>
 {msg&&<div role="status" className="notice">{String(msg)}<button onClick={()=>warn('')}><X/></button></div>}
 <main className={(detail||draft?'inspect ':'')+(vert&&detail&&!draft?'node-overlay':'')}>
 <section className="left">
 {draft||preview?<div className="line"><b>并行 · 任务拓扑</b><span>{ns.length} 个任务 · {ns.reduce((t,x)=>t+x.needs.length,0)} 条依赖</span><div className="grow"/><small>全部前置通过才启动</small></div>:<Roster run={run} pick={choose} selected={n.id}/>}
 <Canvas key={signature} vertical={vert} split={detail&&!vert&&!draft}/>
 <div className="bottom">{draft||preview?<span>{draft?'选中任务，勾选前置依赖。':'点击节点核对任务与依赖，确认前不会执行。'}</span>:<>
 <span><i/>已满足</span><span className="legend-optional"><i className="pending"/>等待中</span><div className="grow"/>
 <button onClick={()=>choose(n.id,'交流',true)}><MessageCircle/>流程交流</button><button onClick={()=>choose(n.id,'事件')}><History/>运行事件</button></>}</div>
 </section>
 <aside aria-label={draft?'编辑任务':'节点详情'} onKeyDown={e=>{if(e.key==='Escape'&&!draft&&!dialog&&!(e.target as Element).closest('input,textarea,select'))close()}}>
 {!draft&&<div className="node-nav"><button ref={back} title="关闭详情" onClick={close}><ArrowLeft/>返回拓扑</button>
 <span className={'status '+t.status}>{preview?'待确认':progress(n,rows)}</span></div>}
 <div className="head"><Avatar size={48} model={modelOf(n,run)}/><div className="node-title"><small>{n.id} · {role(n)}</small><strong>{n.title}</strong><small>{identity(n,run)}</small></div></div>
 {draft?<Editor p={draft} k={n.id} change={edit} select={choose} notify={warn}/>:<>
 <div className="tabs">{['任务','交流','产物'].map(x=><button key={x} aria-pressed={tab===x} onClick={()=>choose(n.id,x)}>{x}</button>)}
 <select aria-label="更多节点信息" value={['任务','交流','产物'].includes(tab)?'':tab} onChange={e=>choose(n.id,e.target.value)}>
 <option value="" disabled>更多</option>{['用量','验收','记录','事件'].map(x=><option key={x}>{x}</option>)}</select></div>
 {msg&&<div className="node-alert" role="alert">{String(msg)}</div>}
 <div className="scroll" ref={scroll} key={tab+n.id} onScroll={e=>detail&&persist({scroll:Math.max(0,e.currentTarget.scrollTop)})}>
 {tab==='任务'&&<>
 {t.error&&<p className="err">{String(t.error)}</p>}<p>{n.task||'任务由执行定义指定'}</p>
 <h3>前置任务</h3>{n.needs.length?n.needs.map(k=><button key={k} className="link" onClick={()=>choose(k)}>{k} · {progress(ns.find(x=>x.id===k)!,rows)}</button>):<small>无前置依赖</small>}
 <h3>下游任务</h3>{ns.filter(x=>x.needs.includes(n.id)).map(x=><button key={x.id} className="link" onClick={()=>choose(x.id)}>{x.title}</button>)}
 {s.awaiting?.[n.id]&&<p>等待经理在当前宿主提交 · {s.awaiting[n.id]}</p>}
 {s.refresh[n.id]&&phase==='running'&&<button onClick={()=>open('recover','重新领取 '+n.id,s.refresh[n.id])}>输入已更新，重新领取</button>}
 {['running','paused','held'].includes(phase)&&!s.done[n.id]&&<button onClick={()=>open(hold?'release':'hold',(hold?'继续 ':'挂起 ')+n.id,{node:n.id,confirm:true})}>{hold?'继续节点':'挂起节点'}</button>}
 {info(0,'执行定义与权限',s.plan.nodes.find(x=>x.id===n.id))}{info(1,'共享验收要求',s.plan.contract||{})}
 {info(2,'调度方案',s.decision)}{info(3,'版本与核验',{versions:s.versions,checks:s.checks})}
 </>}
 {tab==='交流'&&<>
 <button onClick={()=>choose(n.id,'交流',!all)}>{all?'只看当前节点':'查看流程交流'}</button>
 {s.mail.filter(x=>all||x.to===n.id||x.sender===n.id).map(x=><article key={x.id}><small>#{x.id} · {clock(x.at)} · {x.sender} → {x.to} {x.replyTo?'回复 #'+x.replyTo:''}</small><p>{x.text}</p><button onClick={()=>answer(x.id)}>引用</button></article>)}
 <h3>发送给 {n.id} {reply?'· 引用 #'+reply:''}</h3><textarea rows={3} maxLength={4096} value={letter} onChange={e=>type(e.target.value)}/>
 <button className="primary" disabled={busy||!letter.trim()} onClick={()=>runOp('send',{...cmd(s),to:n.id,text:letter,...(reply?{replyTo:reply}:{})})}>发送</button>
 </>}
 {tab==='产物'&&(all?ns:[n]).map(x=><section key={x.id}><h3>{x.title}</h3>
 {!s.done[x.id]?<p>暂无已通过产物</p>:<><pre>{json(s.done[x.id].value)}</pre>
 {Object.entries(s.done[x.id].files).map(([path,value])=><button key={path} onClick={()=>saveFile(path.split('/').at(-1)!,String(value))}><Download/>{path}</button>)}
 <p>SHA-256 · {s.done[x.id].sha}</p></>}</section>)}
 {tab==='用量'&&<><h3>按尝试上报 · 缺失项未知</h3><pre>{json(s.usage.filter(x=>attempts.some(a=>a.id===x.attempt)))}</pre><h3>运行总计</h3><pre>{json(s.meter)}</pre></>}
 {tab==='验收'&&<>{phase==='preview'&&<Inspection key={s.revision} s={s} refresh={refresh} warn={warn}/>}<h3>节点检查</h3><pre>{json(attempts.map(a=>({attempt:a.id,error:a.error,checks:a.checks})))}</pre>
 <h3>集成验收</h3><pre>{json({required:p.required,checks:s.checks,observation:s.observation,revision:s.revision,concerns:s.concerns})}</pre></>}
 {tab==='记录'&&<pre>{json(attempts)}</pre>}
 {tab==='事件'&&s.events.slice().reverse().map((x,i)=><article key={i}><small>{clock(x.at)} · v{x.v}</small><p>{x.event} {x.node}</p><details><summary>详情</summary><pre>{json(x)}</pre></details></article>)}
 </div></>}</aside></main>
 {dialog&&<div className="shade"><section className="confirm" role="dialog" aria-modal="true"><h2>{dialog.label}</h2>
 <p>{String(p.name||s.id)} · v{s.v} · {ns.length} 个任务 · 积分上限 {p.budget??'未指定'}</p>
 {dialog.phase!==phase&&<p className="err">运行已变化，请重新核对。</p>}
 {dialog.op==='revise'?<p>撤销旧版在途执行，保留有效结果。新图需要重新批准。</p>:dialog.op==='propose'?<p>只提交提案，等待批准。</p>:<>
 {p.authorizeModels&&<p className="err">允许模型调用，可能产生实际费用。</p>}
 {p.authorizeWorkspace&&<p>工作区节点将运行已授权的本地工具。</p>}</>}
 {['merge','rollback','recover'].includes(dialog.op)&&<p>请核对目标文件、在途任务与当前版本。</p>}
 <pre>{json(dialog.args.plan||s.plan)}</pre>
 <div className="actions"><button autoFocus onClick={()=>ask(null)}>取消</button><button className="primary" disabled={busy||loading||dialog.phase!==phase} onClick={()=>runOp(dialog.op,dialog.args)}>确认</button></div></section></div>}
 </ui.Provider>
}
createRoot(document.getElementById('root')!).render(<App/>)

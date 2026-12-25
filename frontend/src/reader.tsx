import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import {useState} from 'react'
import {Download,FileText,CheckCircle2,AlertCircle} from 'lucide-react'
import {clock,type State,type Task} from './bridge'
import './reader.css'

const labels:Record<string,string>={id:'标识',name:'名称',nodes:'任务',title:'标题',task:'任务说明',needs:'前置任务',action:'执行内容',role:'角色',provider:'执行器',model:'模型',who:'执行者',seconds:'预计秒数',files:'文件',checks:'检查',required:'必测项',tests:'测试',input:'输入',output:'输出',cached:'缓存',credits:'积分',reported:'已上报',missing:'缺失项',total:'总计',attempt:'执行批次',error:'错误',ok:'通过',reason:'原因',status:'状态',limit:'并发上限',manager:'项目经理',worker:'执行节点',kind:'类型',start:'开始',end:'结束',version:'版本',revision:'版本指纹',event:'事件',node:'节点',plan:'提交计划',integration:'最终审核',route:'模型分配',approved:'已批准',delivered:'已交付',test:'检查项',assertion:'断言指纹',observed:'实测指纹',authorizeModels:'允许调用模型',authorizeWorkspace:'允许工作区操作',chosen:'选定方案',modes:'执行方式',phase:'阶段',byRole:'角色明细',requests:'请求次数',value:'结果',summary:'摘要'}
function decode(v:any){
 if(typeof v==='string' && /^[\s]*[\[{]/.test(v)){try{return JSON.parse(v)}catch{}}
 return v
}
export function Reader({text}:{text:string}){
 return <div className="md-reader"><Markdown remarkPlugins={[gfm]} skipHtml components={{
   img:({alt})=><span>{alt||'图片'}</span>,a:({children,href})=>href&&/^https?:\/\//i.test(href)?<a href={href} target="_blank" rel="noopener noreferrer">{children}</a>:<span>{children}</span>
 }}>{text}</Markdown></div>
}
export function Facts({value,depth=0}:{value:any,depth?:number}){
 const data=decode(value)
 if(data==null)return <small>未提供</small>
 if(typeof data==='boolean')return <span>{data?'是':'否'}</span>
 if(typeof data!=='object')return <span>{String(data)}</span>
 const items=Object.entries(data).filter(([,v])=>v!=null)
 if(!items.length)return <small>暂无内容</small>
 if(depth>10)return <small>已折叠深层数据</small>
 return <div className="tf-facts">{items.map(([k,v])=>{
   const nested=typeof decode(v)==='object'
   const key=Array.isArray(data)?'第 '+(Number(k)+1)+' 项':labels[k]||k
   return nested?<details key={k} open={depth<1 && items.length<5}><summary>{key}</summary><Facts value={v} depth={depth+1}/></details>:
    <div key={k}><small>{key}</small><Facts value={v} depth={depth+1}/></div>
 })}</div>
}
function Preview({name,value}:{name:string,value:any}){
 if(typeof value!=='string'||/\.json$/i.test(name)||typeof decode(value)==='object')return <Facts value={value}/>
 if(!name||/\.md(x|own)?$|\.markdown$/i.test(name))return <Reader text={value}/>
 return <pre className="tf-code"><code>{value}</code></pre>
}
export function Artifacts({s,n,save}:{s:State,n:Task,save:(name:string,text:string)=>void}){
 const report=n.systemReview===true&&n.id===s.reviewNode?.id
 const row=s.done[n.id]
 const files:Record<string,string>=report?(s.report?{'output.md':s.report}:{}):row?.files||{}
 const names=Object.keys(files)
 const [choice,pick]=useState('')
 const current=names.includes(choice)?choice:names.find(x=>x==='output.md'||x.endsWith('.md'))||names[0]
 const note=s.mail.slice().reverse().find(m=>m.sender===n.id&&m.to==='manager'&&m.v===row?.v)
 return <div className="tf-art">
  <div className="tf-kicker">{report?(s.phase==='delivered'?'交付报告':'报告预览'):'节点产物'} · v{row?.v??s.v}</div>
  {!report&&names.length>0&&(row?.summary||note?.text)&&<Preview name="" value={row?.summary||note.text}/> }
  {current?<><div className="tf-file"><FileText size={16}/>{names.length>1?<select aria-label="选择文件" value={current} onChange={e=>pick(e.target.value)}>{names.map(path=><option key={path}>{path}</option>)}</select>:<strong>{current}</strong>}
    <button title="下载文件" aria-label="下载文件" onClick={()=>save(current.split('/').at(-1)!,files[current])}><Download size={15}/></button></div>
    <Preview name={current} value={files[current]}/></>:row?<Preview name="" value={row.value}/>:<p className="tf-quiet">{report?(s.error?'审核未通过，请查看验收详情。':'全部分支通过审核后生成 output.md。'):'当前节点还没有通过检查的产物。'}</p>}
 </div>
}
function Checks({rows}:{rows:any[]}){
 return <div className="tf-list">{rows.length?rows.map((x,i)=>{
 const ok=x.ok===true||x.status==='passed'
 return <div className="tf-entry" key={i}>{ok?<CheckCircle2 size={16}/>:<AlertCircle color="var(--danger)" size={16}/>}<div><strong>{x.test||x.case||'检查 '+(i+1)}</strong><small>{ok?'通过':x.error||x.status||'未通过'}</small></div></div>
 }):<small>暂无检查结果</small>}</div>
}
export function More({tab,s,attempts,n}:{tab:string,s:State,attempts:any[],n:Task}){
 const usage=s.usage.filter(x=>attempts.some(a=>a.id===x.attempt))
 const total=(k:string)=>usage.length&&usage.every(x=>typeof x[k]==='number')?usage.reduce((v,x)=>v+x[k],0).toLocaleString():'—'
 if(tab==='用量')return <><div className="tf-kicker">当前节点 · Token</div><div className="tf-stats">{['input','output','cached'].map(k=><div key={k}><small>{labels[k]}</small><b>{total(k)}</b></div>)}</div><small>— 表示未上报或数据不完整</small><h3>本节点明细</h3><Facts value={usage}/><h3>流程合计</h3><Facts value={s.meter}/></>
 if(tab==='验收')return <>{!n.systemReview&&<><h3>节点检查</h3><Checks rows={attempts.flatMap(a=>a.checks||[])}/></>}<h3>最终集成检查</h3>{s.integrationGap&&<p className="err">{s.integrationGap}</p>}<Checks rows={s.checks||[]}/><details><summary>验收依据</summary><Facts value={{required:s.plan.required,observation:s.observation,revision:s.revision,concerns:s.concerns,checks:s.checks}}/></details></>
 const events=tab==='事件'
 const rows=(events?s.events:attempts).slice().reverse()
 return <><div className="tf-kicker">{events?'流程事件':'执行记录'} · {rows.length}</div><div className="tf-timeline">{rows.map((a,i)=><details key={i}><summary><small>{a.at||a.start?clock(a.at||a.start):'—'} · v{a.v??s.v}</small>{events?(labels[a.event]||a.event)+' '+(a.node||''):'第 '+(rows.length-i)+' 次 · '+(a.error?'失败':a.end?'完成':'执行中')}</summary><Facts value={a}/></details>)}{!rows.length&&<p className="tf-quiet">尚无记录</p>}</div></>
}

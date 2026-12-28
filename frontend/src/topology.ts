/** Layout is presentation only. Keep the plan's order, dependencies and saved positions intact. */
type NodeRef = { id:string, needs:string[] }
type XY = { x:number, y:number }
type Bounds = XY & {width:number, height:number}
type Point = [number,number]
const cardWidth=212, maxHeight=147
const clamp=(v:number,min:number,max:number)=>Math.max(min,Math.min(max,v))

export function levels(nodes:NodeRef[]) {
  const rank = new Map<string, number>()
  for (let i = 0; i < nodes.length; i++)
    for (const n of nodes) {
      if (!rank.has(n.id) && n.needs.every((x) => rank.has(x)))
        rank.set(n.id, Math.max(0, ...n.needs.map((x) => rank.get(x)! + 1)))
    }
  return rank
}

// Transitive reduction of the display DAG. A declared input also carries
// results and files, so the plan itself must retain even the redundant edges.
export function reduceTopology(nodes:NodeRef[]):NodeRef[] {
  const rank=levels(nodes)
  // Don't infer shortcuts in an incomplete or cyclic draft.
  if(rank.size!==nodes.length)return nodes
  const ancestors=new Map<string,Set<string>>()
  const visible=new Map<string,string[]>()
  for(const {id,needs} of [...nodes].sort((a,b)=>rank.get(a.id)!-rank.get(b.id)!)){
    // Only ancestors of a parent have a path of length >= 2 to this node.
    const indirect=new Set<string>()
    for(const parent of needs)
      for(const ancestor of ancestors.get(parent)!)indirect.add(ancestor)
    const parents=[...new Set(needs)]
    visible.set(id,parents.filter(parent=>!indirect.has(parent)))
    for(const parent of parents)indirect.add(parent)
    ancestors.set(id,indirect)
  }
  return nodes.map(({id})=>({id,needs:visible.get(id)!}))
}

export function arrange(nodes:NodeRef[],vertical:boolean,cost:(id:string)=>boolean) {
  const rank=levels(nodes)
  const groups=Array.from({length:Math.max(0,...rank.values())+1},()=>[] as NodeRef[])
  for(const n of nodes) groups[rank.get(n.id)??0].push(n)
  const center=new Map<string,number>()
  const locations=new Map<string,XY>()
  let forward=0
  for(const [i,group] of groups.entries()){
    // Sort peers by the middle of their parents, never by task names.
    const parentMean=(n:NodeRef)=>{
      const values=n.needs.map(k=>center.get(k)??0)
      return values.reduce((sum,v)=>sum+v,0)/Math.max(1,values.length)
    }
    group.sort((a,b)=>parentMean(a)-parentMean(b))
    const previous=groups[i-1]||[]
    const bypass=nodes.some(n=>(rank.get(n.id)??0)>i && n.needs.some(k=>(rank.get(k)??0)<i))
    const degree=Math.max(1,...group.map(n=>n.needs.length),
      ...previous.map(a=>nodes.filter(b=>b.needs.includes(a.id)).length))
    const branching=degree>1 || group.length>1 || previous.length>1
    const gap=(branching?108:78)+Math.min(48,Math.max(0,degree-2)*14)+(bypass?14:0)
    if(i)forward+=(vertical?maxHeight:cardWidth)+(vertical?Math.round(gap*.83):gap)
    // Allow the cost row to appear after dispatch without crowding the next card.
    const pitch=(vertical?cardWidth:maxHeight)+(vertical?66:54)+(bypass?14:0)
    for(const [j,n] of group.entries()){
      const side=(j-(group.length-1)/2)*pitch
      center.set(n.id,side)
      const h=cost(n.id)?maxHeight:128
      // FlowGram anchors a node at top center.
      locations.set(n.id,vertical?{x:side,y:forward-h/2}:{x:forward,y:side-h/2})
    }
  }
  return locations
}

/**
 * Restore saved drag offsets in flow coordinates, not raw positions from a
 * different layout direction. Position data without orientation metadata
 * can still be rebased from the nearest automatic arrangement.
 */
export function restoreLayout(nodes:NodeRef[], vertical:boolean, cost:(id:string)=>boolean,
    saved?:Record<string,number[]>, savedVertical?:boolean) {
  const target=arrange(nodes,vertical,cost)
  if(!saved)return {positions:target,sameDirection:false}
  function residual(layout:Map<string,XY>) {
    return nodes.reduce((score,{id})=>{
      if(!Object.hasOwn(saved!,id))return score
      const p=layout.get(id)!, [x,y]=saved![id]
      return score+Math.abs(x-p.x)+Math.abs(y-p.y)
    },0)
  }
  const other=arrange(nodes,!vertical,cost)
  const sourceVertical=savedVertical??(residual(other)<residual(target)?!vertical:vertical)
  for(const {id} of nodes){
    if(!Object.hasOwn(saved,id))continue
    const [x,y]=saved[id]
    if(sourceVertical===vertical)target.set(id,{x,y})
    else{
      const a=other.get(id)!,b=target.get(id)!
      target.set(id,{x:b.x+y-a.y,y:b.y+x-a.x})
    }
  }
  return {positions:target,sameDirection:sourceVertical===vertical}
}

type Box={x:number,y:number,w:number,h:number}
type Link={from:string,to:string}
type Face='left'|'right'|'top'|'bottom'
type Port={node:string,side:Face,angle:number,pos:number}
const horizontal=(f:Face)=>f==='left'||f==='right'

// Reserve distinct ports on each side, ordered geometrically after zoom or dragging.
export function paths(rects:Map<string,Bounds>,links:Link[],vertical:boolean) {
  const boxes=new Map<string,Box>()
  for(const [key,r] of rects)boxes.set(key,{x:r.x+r.width/2,y:r.y+r.height/2,w:r.width/2,h:r.height/2})
  const z=(rects.values().next().value?.width||cardWidth)/cardWidth
  const sides=new Map<string,Port[]>()
  function port(node:string,side:Face,angle:number){
    const key=node+':'+side,group=sides.get(key)??[]
    const p={node,side,angle,pos:0}
    group.push(p);sides.set(key,group)
    return p
  }
  const routes=links.map(({from,to})=>{
    const a=boxes.get(from),b=boxes.get(to)
    if(!a||!b)return
    const dx=b.x-a.x,dy=b.y-a.y
    const gx=Math.abs(dx)-a.w-b.w,gy=Math.abs(dy)-a.h-b.h
    const across=vertical ? gy<24*z && gx>gy : gx>=24*z || gx>=gy
    const du=across?dx:dy,dv=across?dy:dx,dir=du<0?-1:1
    const u=(r:Box)=>dir*(across?r.x:r.y),v=(r:Box)=>across?r.y:r.x
    const w=(r:Box)=>across?r.w:r.h,h=(r:Box)=>across?r.h:r.w
    const start=u(a)+w(a),end=u(b)-w(b)
    const obstacles=[...boxes.values()].filter(r=>r!==a&&r!==b&&u(r)+w(r)>start&&u(r)-w(r)<end)
    const skip=obstacles.some(r=>u(r)-w(r)>start && u(r)+w(r)<end)
    // A clear bypass goes straight to the near top/bottom (or left/right) edge.
    // This avoids squeezing long and short links into the same final elbow.
    const sideEntry=skip && Math.abs(dv)>h(b)+24*z &&
      obstacles.every(r=>Math.abs(v(a)-v(r))>h(r)+22*z)
    const source:Face=across?(dir>0?'right':'left'):(dir>0?'bottom':'top')
    const target:Face=sideEntry?(across?(dv>0?'top':'bottom'):(dv>0?'left':'right')):
      (across?(dir>0?'left':'right'):(dir>0?'top':'bottom'))
    const p=port(from,source,sideEntry?0:Math.atan2(dv,Math.abs(du)))
    const q=port(to,target,sideEntry?-du:Math.atan2(-dv,Math.abs(du)))
    return {a,b,across,dir,u,v,w,h,start,end,p,q,obstacles,sideEntry,skip}
  })
  for(const group of sides.values()){
    group.sort((a,b)=>a.angle-b.angle)
    const r=boxes.get(group[0].node)!
    const space=horizontal(group[0].side)?r.h:r.w
    const step=Math.min(26*z,1.42*space/Math.max(1,group.length-1))
    group.forEach((p,i)=>p.pos=step*(i-(group.length-1)/2))
  }

  const busy:{u0:number,u1:number,y:number}[]=[]
  return routes.map(route=>{
    if(!route)return ''
    const {a,b,across,dir,u,v,w,h,start,end,p,q,obstacles,sideEntry,skip}=route
    const at=(x:number,y:number):Point=>across?[x*dir,y]:[y,x*dir]
    const y0=v(a)+p.pos,y1=v(b)+q.pos
    const pad=clamp(5*z,3,8)
    let pts:Point[]
    if(sideEntry){
      const x=u(b)+q.pos*dir
      pts=[at(start,y0),at(x,y0),at(x,v(b)+Math.sign(v(a)-v(b))*(h(b)+pad))]
    }else{
      const x1=end-pad,mid=(start+x1)/2
      // Neighbouring links share a clear gutter. Fan-in/fan-out use separate tracks.
      const swing=clamp((p.pos-q.pos)*.42,-18*z,18*z)
      const bend=mid+Math.sign(y1-y0)*swing
      const clear=obstacles.every(o=>{
        const lo=u(o)-w(o)-10*z,hi=u(o)+w(o)+10*z
        if(hi<bend)return Math.abs(v(o)-y0)>h(o)+12*z
        if(lo>bend)return Math.abs(v(o)-y1)>h(o)+12*z
        return v(o)+h(o)+12*z<Math.min(y0,y1) || v(o)-h(o)-12*z>Math.max(y0,y1)
      })
      if(clear && !skip && y1===y0)pts=[at(start,y0),at(x1,y1)]
      else if(clear && !skip)pts=[at(start,y0),at(bend,y0),at(bend,y1),at(x1,y1)]
      else{
        // Search between ranks first. If every internal track is occupied, use an outer lane.
        const padY=24*z
        const choices=new Set([y0,y1,(y0+y1)/2,...obstacles.flatMap(o=>[v(o)-h(o)-padY,v(o)+h(o)+padY])])
        const used=busy.filter(l=>l.u0<x1&&l.u1>start)
        for(const l of used)choices.add(l.y-12*z).add(l.y+12*z)
        // Expanded graphs revisit many of the same lanes. Score each only once.
        let lane=y0,best=Infinity
        for(const y of choices){
          const length=Math.abs(y-y0)+Math.abs(y-y1)+.15*Math.abs(y-y0)
          if(length>=best||obstacles.some(o=>Math.abs(v(o)-y)<h(o)+18*z))continue
          const score=length+(used.some(l=>Math.abs(l.y-y)<10*z)?10000*z:0)
          if(score<best){best=score;lane=y}
        }
        busy.push({u0:start,u1:x1,y:lane})
        const enter=Math.min(38*z,(Math.min(x1,...obstacles.map(o=>u(o)-w(o)))-start)/2)
        const exit=Math.min(38*z,(x1-Math.max(start,...obstacles.map(o=>u(o)+w(o))))/2)
        const l=start+Math.max(8*z,enter),t=x1-Math.max(8*z,exit)
        pts=[at(start,y0),at(l,y0),at(l,lane),at(t,lane),at(t,y1),at(x1,y1)]
      }
    }
    return pts.map(([x,y],i)=>(i?'L':'M')+x+' '+y).join(' ')
  })
}


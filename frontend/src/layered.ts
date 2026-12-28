import ELK, {type ElkNode, type ElkPoint} from 'elkjs/lib/elk.bundled.js'
import {arrange, paths, reduceTopology} from './topology'

type Node = {id:string,needs:string[]}
type Rect = ElkPoint & {width:number,height:number}
export type Link = {from:string,to:string}
const edges=(nodes:Node[])=>nodes.flatMap(n=>n.needs.map(from=>({from,to:n.id})))
export type Geometry = {
  positions:Map<string,ElkPoint>
  links:Link[]
  routes:ElkPoint[][]
  engine:'elk-layered'|'fallback'
}
const width=212,height=147
let elk:InstanceType<typeof ELK>|undefined

// The panel is an offline sandbox. Use the bundled implementation without a worker URL.
// Only structural inputs reach ELK; private task text, results and status never do.
export async function layered(nodes:Node[],vertical:boolean):Promise<Geometry>{
  const ids=new Map(nodes.map((n,i)=>[n.id,'n'+i]))
  const links=edges(nodes)
  const graph:ElkNode={
    id:'root',
    layoutOptions:{
      'elk.algorithm':'layered','elk.direction':vertical?'DOWN':'RIGHT',
      'elk.edgeRouting':'ORTHOGONAL','elk.layered.mergeEdges':'false',
      'elk.layered.layering.strategy':'NETWORK_SIMPLEX',
      'elk.layered.crossingMinimization.strategy':'LAYER_SWEEP',
      'elk.layered.nodePlacement.strategy':'BRANDES_KOEPF',
      'elk.layered.spacing.nodeNodeBetweenLayers':vertical?'98':'116',
      'elk.spacing.nodeNode':'56','elk.spacing.componentComponent':'64',
      'elk.spacing.edgeNode':'20','elk.spacing.edgeEdge':'12'
    },
    children:[...ids.values()].map(id=>({id,width,height})),
    edges:links.map(({from,to},i)=>({id:'e'+i,sources:[ids.get(from)!],targets:[ids.get(to)!]}))
  }
  const layout=await (elk??=new ELK()).layout(graph)
  const positions=new Map<string,ElkPoint>()
  for(const n of layout.children!){
    const id=nodes[Number(n.id.slice(1))].id
    // FlowGram stores the top centre; ELK stores the top left.
    positions.set(id,{x:n.x!+width/2,y:n.y!})
  }
  const routes:ElkPoint[][]=[]
  for(const edge of layout.edges??[]){
    const section=edge.sections![0]
    routes[Number(edge.id.slice(1))]=[section.startPoint,...(section.bendPoints??[]),section.endPoint]
  }
  return {positions,links,routes,engine:'elk-layered'}
}
export function fallback(nodes:Node[],vertical:boolean):Geometry{
  return {positions:arrange(nodes,vertical,()=>true),links:edges(nodes),routes:[],engine:'fallback'}
}

function distance(g:Geometry,xy:Record<string,number[]>){
  return [...g.positions].reduce((sum,[id,p])=>
    sum+(Object.hasOwn(xy,id)?Math.hypot(xy[id][0]-p.x,xy[id][1]-p.y):0),0)
}

export type BoardLayout = {geometry:Geometry, other?:Geometry, all:Link[], reset?:boolean}
export async function layoutBoard(nodes:Node[],vertical:boolean,xy?:Record<string,number[]>,orientation?:boolean):Promise<BoardLayout>{
  const graph=reduceTopology(nodes)
  const all=edges(nodes)
  const layout=(v:boolean)=>layered(graph,v).catch(()=>fallback(graph,v))
  const [geometry,other]=await Promise.all([layout(vertical),xy&&orientation!==vertical?layout(!vertical):undefined])
  const result={geometry,other,all}
  if(!xy||all.length===geometry.links.length||!graph.every(n=>Object.hasOwn(xy,n.id)))return result

  // Older boards saved even untouched auto-layouts. Replace only exact matches
  // to the old layout. For a drag across orientations, measure the offsets
  // against the closest baseline (old or new), never against a different DAG.
  let best=Math.min(distance(geometry,xy),other?distance(other,xy):Infinity)
  if(!best)return result
  for(const v of orientation===undefined?[vertical,!vertical]:[orientation]){
    const legacy=await layered(nodes,v).catch(()=>undefined)
    if(!legacy)continue
    const score=distance(legacy,xy)
    if(!score)return {...result,reset:true}
    if(score<best){
      best=score
      result.other=v===vertical?undefined:legacy
    }
  }
  return result
}
export function restore(geometry:Geometry,other:Geometry|undefined,xy?:Record<string,number[]>,orientation?:boolean,vertical=false){
  const positions=new Map(geometry.positions)
  if(!xy)return {positions,sameDirection:false}
  const sameDirection=!other || (orientation===undefined?distance(geometry,xy)<=distance(other,xy):orientation===vertical)
  for(const [id,p] of positions){
    if(!Object.hasOwn(xy,id))continue
    const [x,y]=xy[id]
    if(sameDirection)positions.set(id,{x,y})
    else{
      const q=other!.positions.get(id)!
      positions.set(id,{x:p.x+(y-q.y),y:p.y+(x-q.x)})
    }
  }
  return {positions,sameDirection}
}

// Pan and zoom transform the original section points without running layout.
// After a manual move route around the actual card rectangles, preserving the user's positions.
export function project(g:Geometry,boxes:Map<string,Rect>,links:Link[],vertical:boolean){
  const custom=()=>paths(boxes,links,vertical)
  const first=g.positions.entries().next().value
  if(!first||boxes.size!==g.positions.size||links!==g.links||g.routes.length!==links.length)return custom()
  const [id,p]=first,box=boxes.get(id)
  if(!box)return custom()
  const z=box.width/width,dx=box.x+box.width/2-p.x*z,dy=box.y-p.y*z
  for(const [id,p] of g.positions){
    const b=boxes.get(id)
    if(!b||Math.abs(b.x+b.width/2-dx-p.x*z)>.8||Math.abs(b.y-dy-p.y*z)>.8)return custom()
  }
  return g.routes.map(route=>route.map(({x,y},i)=>(i?'L':'M')+(dx+x*z)+' '+(dy+y*z)).join(' '))
}

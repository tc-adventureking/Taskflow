import ELK, {type ElkNode, type ElkPoint} from 'elkjs/lib/elk.bundled.js'
import {arrange, paths} from './topology'

type Node = {id:string,needs:string[]}
type Rect = ElkPoint & {width:number,height:number}
type Link = {from:string,to:string}
export type Geometry = {
  positions:Map<string,ElkPoint>
  routes:ElkPoint[][]
  engine:'elk-layered'|'fallback'
}
const width=212,height=147
let elk:InstanceType<typeof ELK>|undefined

// The panel is an offline sandbox. Use the bundled implementation without a worker URL.
// Only structural inputs reach ELK; private task text, results and status never do.
export async function layered(nodes:Node[],vertical:boolean):Promise<Geometry>{
  const ids=new Map(nodes.map((n,i)=>[n.id,'n'+i]))
  const links=nodes.flatMap(n=>n.needs.map(k=>[ids.get(k)!,ids.get(n.id)!]))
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
    edges:links.map(([source,target],i)=>({id:'e'+i,sources:[source],targets:[target]}))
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
  return {positions,routes,engine:'elk-layered'}
}
export function fallback(nodes:Node[],vertical:boolean):Geometry{
  return {positions:arrange(nodes,vertical,()=>true),routes:[],engine:'fallback'}
}
export function restore(geometry:Geometry,other:Geometry|undefined,xy?:Record<string,number[]>,orientation?:boolean,vertical=false){
  const positions=new Map(geometry.positions)
  if(!xy)return {positions,sameDirection:false}
  const score=(g:Geometry)=>[...g.positions].reduce((sum,[id,p])=>
    sum+(Object.hasOwn(xy,id)?Math.hypot(xy[id][0]-p.x,xy[id][1]-p.y):0),0)
  const sameDirection=!other || (orientation===undefined?score(geometry)<=score(other):orientation===vertical)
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
  if(!first||boxes.size!==g.positions.size||g.routes.length!==links.length)return custom()
  const [id,p]=first,box=boxes.get(id)
  if(!box)return custom()
  const z=box.width/width,dx=box.x+box.width/2-p.x*z,dy=box.y-p.y*z
  for(const [id,p] of g.positions){
    const b=boxes.get(id)
    if(!b||Math.abs(b.x+b.width/2-dx-p.x*z)>.8||Math.abs(b.y-dy-p.y*z)>.8)return custom()
  }
  return g.routes.map(route=>route.map(({x,y},i)=>(i?'L':'M')+(dx+x*z)+' '+(dy+y*z)).join(' '))
}

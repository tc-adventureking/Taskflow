import assert from 'node:assert/strict'
import {createRequire, stripTypeScriptTypes} from 'node:module'
import {readFileSync} from 'node:fs'
import denseJoin from './fixtures/dense-join.json' with {type:'json'}

const require=createRequire(new URL('../work/ui22/package.json',import.meta.url))
const source=name=>readFileSync(new URL('../frontend/src/'+name+'.ts',import.meta.url),'utf8')
const moduleUrl=code=>'data:text/javascript;base64,'+Buffer.from(stripTypeScriptTypes(code)).toString('base64')
const topology=moduleUrl(source('topology'))
const {reduceTopology,levels}=await import(topology)
const graph=rows=>rows.map((parents,i)=>({id:String(i),needs:parents.map(String)}))
const triangle=graph([[],[0],[0,1]])
assert.deepEqual(reduceTopology(triangle),graph([[],[0],[1]]))
assert.deepEqual(reduceTopology(graph([[],[0,0]])),graph([[],[0]]))
for(const invalid of [graph([[1],[0],[0,1]]),graph([[],[0,2]])])
  assert.deepEqual(reduceTopology(invalid),invalid)

// Independent oracle: remove each edge in isolation and search for another path.
function reachable(nodes,from,to,skipDirect=false){
  const needs=new Map(nodes.map(n=>[n.id,n.needs]))
  const stack=[to],seen=new Set()
  while(stack.length){
    const id=stack.pop()
    if(seen.has(id))continue
    seen.add(id)
    for(const parent of needs.get(id)){
      if(parent===from){
        if(!skipDirect||id!==to)return true
      }else stack.push(parent)
    }
  }
  return false
}
function check(nodes){
  const before=structuredClone(nodes)
  const reduced=reduceTopology(nodes)
  assert.deepEqual(nodes,before)
  assert.deepEqual(reduceTopology(reduced),reduced)
  assert.deepEqual(levels(reduced),levels(nodes))
  assert.deepEqual(reduced,nodes.map(({id,needs})=>({
    id,needs:needs.filter(k=>!reachable(nodes,k,id,true))
  })))
  for(const {id,needs} of nodes)for(const k of needs)assert.ok(reachable(reduced,k,id))
}
// All forward-edge subsets on five nodes, supplied in reverse dependency order.
for(let mask=0;mask<1024;mask++){
  let bit=0
  check(graph(Array.from({length:5},(_,i)=>
    Array.from({length:i},(_,j)=>j).filter(()=>mask&(1<<bit++)))).reverse())
}
const dense=graph(Array.from({length:24},(_,i)=>Array.from({length:i},(_,k)=>k)))
check(dense)
assert.equal(reduceTopology(dense).flatMap(n=>n.needs).length,23)
const join=graph(denseJoin)
check(join)
assert.deepEqual(reduceTopology(join)[14].needs,['12','11','16'])

// Load the shipped layout code with the same locked ELK as the offline build.
const {pathToFileURL}=await import('node:url')
const elk=pathToFileURL(require.resolve('elkjs/lib/elk.bundled.js')).href
const {layoutBoard,layered,restore,project}=await import(moduleUrl(source('layered')
  .replace("'./topology'",JSON.stringify(topology)).replace("'elkjs/lib/elk.bundled.js'",JSON.stringify(elk))))
for(const vertical of [true,false]){
  const legacy=await layered(join,vertical)
  const xy=Object.fromEntries([...legacy.positions].map(([k,p])=>[k,[p.x,p.y]]))
  const {geometry,all,reset}=await layoutBoard(join,vertical,xy)
  assert.equal(reset,true)
  assert.equal(geometry.engine,'elk-layered')
  assert.equal(all.length,34)
  assert.equal(geometry.links.length,24)
  const boxes=new Map([...geometry.positions].map(([id,p])=>[id,{x:p.x-106,y:p.y,width:212,height:147}]))
  for(const links of [geometry.links,all]){
    const lines=project(geometry,boxes,links,vertical)
    assert.equal(lines.length,links.length)
    lines.forEach((line,i)=>{
      const points=line.match(/-?[\d.]+/g).map(Number)
      const {from,to}=links[i]
      const onCard=(id,x,y)=>{
        const b=boxes.get(id)
        assert.ok(x>=b.x-6&&x<=b.x+218&&y>=b.y-6&&y<=b.y+153,id+' '+line)
      }
      onCard(from,points[0],points[1])
      onCard(to,...points.slice(-2))
    })
  }
  xy['11'][0]+=27
  const manual=await layoutBoard(join,vertical,xy)
  assert.ok(!manual.reset)
  assert.equal(restore(manual.geometry,manual.other,xy,vertical,vertical).positions.get('11').x,xy['11'][0])
  const flipped=await layoutBoard(join,!vertical,xy)
  const adapted=restore(flipped.geometry,flipped.other,xy,undefined,!vertical)
  assert.equal(adapted.sameDirection,false)
  for(const [id,p] of flipped.geometry.positions){
    const actual=adapted.positions.get(id)
    assert.ok(Math.abs(actual.x-p.x)<.001)
    assert.ok(Math.abs(actual.y-p.y-(id==='11'?27:0))<.001)
  }
}
console.log('PASS 1024 DAGs, dense chain, 34 → 24 joins, legacy and manual positions, both orientations')

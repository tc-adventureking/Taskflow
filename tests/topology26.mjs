import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import assert from 'node:assert/strict'
const code=readFileSync(new URL('../frontend/src/topology.ts',import.meta.url),'utf8')
const {levels,arrange,restoreLayout,paths}=await import('data:text/javascript;base64,'+Buffer.from(stripTypeScriptTypes(code)).toString('base64'))
const make=rows=>rows.map(([id,...needs])=>({id,needs}))
const quote=make([['north'],['west'],['verify','north','west'],['last','west','north','verify']])
const bundles=[
  quote,
  make([['z'],['y'],['x'],['m','x'],['n','y'],['o','z'],['out','o','m','n']]),
  make([['s'],['a','s'],['b','s'],['c','a','b'],['d','c'],['e','c'],['f','e','d']]),
  make([['a'],['b','a'],['c','a','b'],['d','a','b','c']]),
  make([['a'],['b'],['c'],['d'],['merge','a','b','c','d']]),
  make([['s'],['a','s'],['b','s'],['c','s'],['d','s'],['e','s'],['f','s']]),
  make([['solo']]),
  Array.from({length:24},(_,i)=>({id:'p'+i,needs:i?[('p'+Math.floor((i-1)/3))]:[]})),
  Array.from({length:24},(_,i)=>({id:'q'+i,needs:i?['q'+(i-1)]:[]})),
]
function points(d){
  const nums=d.match(/[-+]?\d*\.?\d+(?:e[+-]?\d+)?/gi).map(Number)
  const result=[]
  let i=0
  for(const c of d.match(/[MLQ]/g)){
    const x=nums[i++],y=nums[i++]
    if(c==='M'){result.push([x,y]);continue}
    const [a,b]=result.at(-1)
    const ex=c==='L'?x:nums[i++],ey=c==='L'?y:nums[i++]
    if(c==='L')assert.ok(Math.abs(a-x)<.001||Math.abs(b-y)<.001,'axis alignment')
    const steps=Math.max(10,Math.ceil(Math.hypot(a-ex,b-ey)/4))
    for(let j=1;j<=steps;j++){
      const t=j/steps,s=1-t
      result.push(c==='L'?[a*s+x*t,b*s+y*t]:[a*s*s+2*s*t*x+t*t*ex,b*s*s+2*s*t*y+t*t*ey])
    }
  }
  assert.equal(i,nums.length)
  return result
}
let count=0,total=0
function verify(ns,vert,zoom,reverse,priced){
  const original=JSON.stringify(ns),loc=arrange(ns,vert,priced)
  const boxes=new Map(ns.map(n=>{
    const {x,y}=loc.get(n.id),height=priced(n.id)?147:128
    return [n.id,{x:((reverse&&!vert?-x:x)-106)*zoom+43,y:(reverse&&vert?-y-height:y)*zoom-29,width:212*zoom,height:height*zoom}]
  }))
  const links=ns.flatMap(n=>n.needs.map(from=>({from,to:n.id})))
  const lines=paths(boxes,links,vert)
  assert.equal(lines.length,links.length)
  assert.equal(JSON.stringify(ns),original)
  for(const [i,r] of boxes)for(const [j,s] of boxes){
    if(i!==j)assert.ok(Math.abs(r.x-s.x)>=r.width+36*zoom||Math.max(r.y-s.y-s.height,s.y-r.y-r.height)>=35*zoom)
  }
  const tips=new Set()
  for(const [i,line] of lines.entries()){
    assert.ok(line.length&&!/NaN|Infinity/.test(line))
    const pts=points(line)
    const tip=pts.at(-1).map(x=>x.toFixed(3)).join(',')
    assert.ok(!tips.has(tip),'distinct arrowheads');tips.add(tip)
    for(const [k,b] of boxes){
      if(k===links[i].from||k===links[i].to)continue
      assert.ok(pts.every(([x,y])=>x<=b.x||x>=b.x+b.width||y<=b.y||y>=b.y+b.height),JSON.stringify([links[i],k,line]))
    }
  }
  if(ns===quote){
    assert.equal(links.length,5)
    const [l,r]=lines.slice(-3,-1).map(x=>points(x).at(-1))
    const box=boxes.get('last')
    const axis=vert?0:1
    assert.ok(Math.abs(l[axis]-r[axis])>=(vert?box.width:box.height))
    const gap=(vert?boxes.get('verify').y-boxes.get('north').y-boxes.get('north').height:boxes.get('verify').x-boxes.get('north').x-boxes.get('north').width)/zoom
    assert.ok(Math.abs(gap)>95)
  }
  count++;total+=links.length
}
for(const b of bundles)for(const v of [true,false])for(const z of [.55,1,1.5])for(const m of [false,true])
  for(const cost of [()=>false,()=>true,k=>k.length%2===0])verify(b,v,z,m,cost)
// A saved wide layout uses a narrow baseline while retaining intentional drag offsets.
const wide=arrange(quote,false,()=>false),narrow=arrange(quote,true,()=>false)
const saved=Object.fromEntries([...wide].map(([id,p])=>[id,[p.x,p.y]]))
saved.north[0]+=11;saved.north[1]-=7
const adapted=restoreLayout(quote,true,()=>false,saved)
assert.equal(adapted.sameDirection,false)
assert.deepEqual(adapted.positions.get('north'),{x:narrow.get('north').x-7,y:narrow.get('north').y+11})
const roundTrip=restoreLayout(quote,false,()=>false,Object.fromEntries([...adapted.positions].map(([id,p])=>[id,[p.x,p.y]])),true)
assert.deepEqual(roundTrip.positions.get('north'),{x:saved.north[0],y:saved.north[1]})
assert.equal(restoreLayout(quote,false,()=>false,saved,false).sameDirection,true)
assert.equal(levels(make([['a','b'],['b','a']])).size,0)
assert.deepEqual(paths(new Map(),[{from:'s',to:'t'}],false),[''])
console.log(count,'layouts,',total,'edges. Orientation, reverse direction, zoom, status, obstacle, immutable links and cycle checks passed.')

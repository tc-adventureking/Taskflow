import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {copyFileSync,cpSync,existsSync,mkdirSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {Readable} from 'node:stream'
import {fileURLToPath,pathToFileURL} from 'node:url'

const repo=fileURLToPath(new URL('../',import.meta.url))
const src=join(repo,'p1/codex/plugins/taskflow/src')
const temp=mkdtempSync(join(tmpdir(),'taskflow-cache-'))
const cache=join(temp,'dsh'),root=join(temp,'workspace'),id='offline'
const tools=new Map()
let route,dispose
async function board(query){
 const req=Object.assign(Readable.from([JSON.stringify({id,query})]),{
   method:'POST',socket:{remoteAddress:'127.0.0.1'},
   headers:{host:'localhost',origin:'dsh-app://app','content-type':'application/json','x-tf':'sidebar'}
 })
 const res={statusCode:200,setHeader(){},end(body){this.body=body}}
 await route.handler(req,res)
 assert.equal(res.statusCode,200,res.body)
 return JSON.parse(res.body)
}
try{
 mkdirSync(root)
 cpSync(join(repo,'windows/pack/dsh'),cache,{recursive:true})
 copyFileSync(join(src,'board.html'),join(cache,'board.html'))
 const command=execFileSync('python',['-B','-X','utf8','-c','import sys;print(sys.executable)'],{encoding:'utf8'}).trim()
 const args=['-I','-B','-X','utf8',join(src,'server.py'),'--root',root,'--store',join(temp,'store')]
 writeFileSync(join(cache,'runtime.json'),JSON.stringify({command,args}))
 for(const name of ['bundle.json','src'])assert.equal(existsSync(join(temp,name)),false)
 const {apply}=await import(pathToFileURL(join(cache,'index.js')).href)
 apply({tools:{register(t){tools.set(t.name,t)}},webServer:{register(r){route=r;return ()=>{}}},
        effect(fn){dispose=fn()}})
 assert.equal(route.path,'/taskflow-local/board')
 assert.equal(await tools.get('taskflow_open').execute({},{agent:{session:{id,header:{}}}}),'当前会话任务拓扑')
 assert.equal((await board(null)).html,readFileSync(join(src,'board.html'),'utf8'))
 assert.deepEqual(await board({op:'history'}),[])
 console.log('DSH offline cache passed: open, board HTML, history JSON')
}finally{
 dispose?.()
 rmSync(temp,{recursive:true,force:true,maxRetries:5})
}

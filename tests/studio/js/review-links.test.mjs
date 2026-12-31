import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {scan} from '../../../src/roccia_music/studio/web/js/review-index.js'
import {verifyLink} from '../../../src/roccia_music/studio/web/js/review-links.js'

const sha = data => createHash('sha256').update(data).digest('hex')
const file = (name, data, reads=()=>{}) => ({
  kind:'file', name, async getFile() {
    const bytes = new TextEncoder().encode(data)
    return {size:bytes.length, lastModified:1, arrayBuffer() {reads();return bytes.buffer}}
  }
})
function dir(name,...items) {
  function child(key, options) {
    assert.equal(options.create,false)
    const value = items.find(h=>h.name===key)
    if(!value) throw new DOMException('Absent','NotFoundError')
    return value
  }
  return {kind:'directory', name, entries:()=>items.map(x=>[x.name,x]), getDirectoryHandle:child, getFileHandle:child}
}
const arr = JSON.stringify({schema:'roccia.arrangement/1',tracks:[]})
const source = {project:'cava',version:'v2',by:'Roccia Music',how:'written',arrangementSha256:sha(arr)}
const map = JSON.stringify({schema:'roccia.timing/1',source,signals:{}})
const key = sha(map)
const audio = text => dir('Roccia Audio',dir('progetti',dir('cava',dir('arrangements',file('v2.json',text)))))
const score = {schema:'roccia.av/1',name:'main',version:'v2',revision:1,parentSha256:null,
  timingSha256:key,music:{timing:'av/main/timing-'+key+'.json'},clock:{fps:24},
  usage:{},budget:{},clips:[],events:[],requests:[]}
const revision = (n, extras={}) => file(String(n).padStart(8,'0')+'.json',JSON.stringify({...score,revision:n,...extras}))
const av = (data, ...items) => dir('av',dir('main',file('timing-'+key+'.json',data),...items))
const root = (...items) => dir('projects',dir('film',...items))
const exported = 'main-v2-'+sha(arr).slice(0,12)+'-score-'+key.slice(0,12)+'.timing.json'

test('latest complete revision refers to its exact map and saved Audio bytes',async()=>{
  const [p] = await scan(root(av(map,revision(1),revision(2,{parentSha256:sha(JSON.stringify(score))})),
    dir('assets',file(exported,map))))
  assert.deepEqual(p.files,[])
  assert.deepEqual(p.links,[{project:'cava',version:'v2',arrangementSha256:sha(arr),timingSha256:key,
    name:'main',revision:2,path:'av/main/00000002.json'},
    {project:'cava',version:'v2',arrangementSha256:sha(arr),timingSha256:key,
     name:'main',revision:1,path:'av/main/00000001.json',historical:true}])
  const [link]=p.links
  assert.equal(await verifyLink(audio(arr),link),'verified')
  assert.equal(await verifyLink(audio(arr+' '),link),'changed')
  assert.equal(await verifyLink(audio(arr),{...link,version:'v3'}),'missing')
  assert.equal(await verifyLink(null,link),'unavailable')
})

test('no path lookup from arbitrary score fields, broken chains or mismatched timing',async()=>{
  for (const candidate of [
    av(map,revision(2)),av(map,revision(0),revision(1)),
    av(map,revision(1),revision(2,{parentSha256:'0'.repeat(64)})),
    av(map,revision(1,{music:{timing:'../secret.json'}})),av(map,revision(1,{version:'v1'})),
    av(map,revision(1,{name:'different'})),av(map,revision(1,{events:null})),
    av(map+' ',revision(1)),av('{',revision(1)),av(map,revision(1),file('00000002.json','{'))
  ]) assert.deepEqual((await scan(root(candidate)))[0].links,[])
  for(const field of [{version:'live'},{version:'v1/../v2'},{project:'../else'},{project:'a/b'},{project:'A:B'}])
    assert.equal(await verifyLink({getDirectoryHandle:()=>assert.fail()}, {...source,...field}),'unavailable')
})

test('only an explicit export binds an Audio arrangement, never a title or a legacy path',async()=>{
  for (const suffix of ['', '-score-'+key.slice(0,12),'-mix-'+key.slice(0,12)]) {
    const name='take-2-v2-'+sha(arr).slice(0,12)+suffix+'.timing.json'
    const [p] = await scan(root(dir('assets',file(name,map))))
    assert.equal(p.links[0].revision,0)
    assert.equal(p.links[0].name,'take-2')
    assert.equal(p.links[0].project,'cava')
    assert.equal(p.links[0].version,'v2')
  }
  for(const data of [map+' ',map.replace('cava','../bad'),map.replace('v2','v7'),
    map.replace('project','path'),map.replace('Roccia Music','Unrelated')]){
    assert.deepEqual((await scan(root(dir('assets',file(exported,data)))))[0].links,[])
  }
  const [other]=await scan(root(dir('assets',file('cava-v2.timing.json',map))))
  assert.deepEqual(other.links,[])
})

test('repeat polling reuses only the same file identity, permissions propagate',async()=>{
  let reads=0
  const fixture=()=>root(dir('assets',file(exported,map,()=>reads++)))
  const home=fixture()
  await scan(home);await scan(home)
  assert.equal(reads,1)
  await scan(fixture());assert.equal(reads,2)
  await assert.rejects(scan(root(dir('assets',file(exported,map,()=>{throw new DOMException('','NotAllowedError')})))),{name:'NotAllowedError'})
})

test('only the head and the seven most recent predecessors are shown',async()=>{
  let parentSha256=null
  const files=[]
  for(let n=1;n<=12;n++){
    const item=revision(n,{parentSha256})
    files.push(item)
    parentSha256=sha(new Uint8Array((await item.getFile()).arrayBuffer()))
  }
  const [p]=await scan(root(av(map,...files)))
  assert.deepEqual(p.links.map(row=>row.revision),[12,11,10,9,8,7,6,5])
  assert.equal(p.links.filter(row=>!row.historical).length,1)
  assert.ok(p.links.slice(1).every(row=>row.historical===true))
})

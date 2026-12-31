import test from 'node:test';
import assert from 'node:assert/strict';
import {entries,writePackage} from '../../../src/roccia_music/studio/web/js/download.js';

const files=Object.fromEntries(['AGENTS.md','Roccia MCP.html','.studio/locale','motore/pyproject.toml',
  'motore/src/roccia_music/server.py','motore/libreria.json'].map(n=>['Roccia MCP/'+n,new Uint8Array()]));

test('rejects incomplete or unexpected layouts before writing',()=>{
  assert.equal(entries(files).length,6);
  assert.throws(()=>entries({}),/incompleto/);
  assert.throws(()=>entries({...files,'other/song.wav':new Uint8Array()}),/Percorso/);
});

test('a second download cannot overwrite existing songs or nest workspaces',async()=>{
  const existing={name:'Roccia MCP',async *keys(){yield 'progetti';}};
  await assert.rejects(writePackage(existing,files,()=>{}),/già/);
  await assert.rejects(writePackage({name:'Desktop',getDirectoryHandle:async()=>existing},files,()=>{}),/già/);
});

const bytes=value=>new TextEncoder().encode(value);
const manifest='Roccia MCP/roccia.json';
const metadata={schema:'roccia.workspace/1',modules:{audio:{root:'Roccia Audio',version:'0.15.0'}}};
const shared=['AGENTS.md','CLAUDE.md','LEGGIMI.md','Roccia MCP.html'];
const modular={
  ...Object.fromEntries(shared.flatMap(n=>['Roccia MCP/','Roccia MCP/Roccia Audio/'].map(root=>[root+n,bytes('test')]))),
  [manifest]:bytes(JSON.stringify(metadata)),
  ...Object.fromEntries(Object.entries(files).map(([n,data])=>[n.replace('MCP/','MCP/Roccia Audio/'),data])),
};
const index='Roccia MCP/Roccia Audio/motore/libreria.json';

test('a public module archive must describe exactly one Audio child and contain no other workspace data',()=>{
  assert.equal(entries(modular).length,Object.keys(modular).length);
  for(const key of [manifest,index,'Roccia MCP/Roccia Audio/CLAUDE.md','Roccia MCP/Roccia MCP.html']) {
    const archive={...modular};
    delete archive[key];
    assert.throws(()=>entries(archive),/incompleto/);
  }
  for(const meta of [{},null,{...metadata,modules:{audio:{root:'../elsewhere',version:'1'}}},
    {...metadata,modules:{...metadata.modules,vision:{}}}]) {
    assert.throws(()=>entries({...modular,[manifest]:bytes(JSON.stringify(meta))}),/incompleto/);
  }
  for(const extra of ['Roccia Vision/mcp/server.js','motore/pyproject.toml','Roccia Audio/progetti/track.json',
    'Roccia Audio/motore/../unsafe','Roccia Audio/.studio/commands.json','Roccia Audio/motore/Libreria.json']) {
    assert.throws(()=>entries({...modular,['Roccia MCP/'+extra]:bytes('unexpected')}),/Percorso/);
  }
});

test('downloads publish the module library last and interrupted downloads cannot overwrite prior work',async()=>{
  for(const interrupted of [false,true]) {
    const created=[], written=[];
    function directory(name) {
      return {
        name:name.split('/').at(-1),
        async *keys() { if(created.length) yield 'Roccia Audio'; },
        async getDirectoryHandle(child,{create}={}) {
          const path=name+'/'+child;
          if(create) created.push(path);
          return directory(path);
        },
        async getFileHandle(child,{create}={}) {
          const path=name+'/'+child;
          if(!create) throw new DOMException('Missing','NotFoundError');
          return {async createWritable(){return {
            async write(){if(interrupted && path===manifest) throw Error('disk full');},
            async close(){written.push(path);},
            async abort(){},
          };}};
        },
      };
    }
    const root=directory('Roccia MCP');
    const write=()=>writePackage(root,modular,()=>{});
    if(interrupted) {
      await assert.rejects(write(),/disk full/);
      assert(!written.includes(index));
    } else {
      assert.equal(await write(),root);
      assert.equal(written.at(-1),index);
      assert.deepEqual(written.sort(),Object.keys(modular).sort());
    }
    assert.deepEqual(created.filter(key=>!key.startsWith('Roccia MCP/Roccia Audio')), ['Roccia MCP/Roccia Vision'])
    assert(!written.some(key=>key.startsWith('Roccia MCP/Roccia Vision')));
    assert(created.includes('Roccia MCP/Roccia Audio/progetti'));
    await assert.rejects(write(),/già/);
  }
  await assert.rejects(writePackage({name:'Roccia Audio'},modular,()=>{}),/destinazione/);
});

test('only an empty Vision placeholder is part of the starter',()=>{
 const slot='Roccia MCP/Roccia Vision/'
 assert.equal(entries({...modular,[slot]:new Uint8Array()}).length,entries(modular).length)
 assert.throws(()=>entries({...modular,[slot+'projects/foo.obj']:new Uint8Array()}))
 assert.throws(()=>entries({...modular,[slot]:new Uint8Array([0])}))
})

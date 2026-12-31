import test from 'node:test';
import assert from 'node:assert/strict';
import { folderApi } from '../../../src/roccia_music/studio/web/js/api.js';

const library = { schema:'roccia.library/1', suoni:[{ref:'pack:test/kick', file:'motore/packs/test/kick.wav'}] };
function directory(files, writes, path = '') {
  return {
    name:path.split('/').at(-2) || 'Studio',
    async getDirectoryHandle(name, options) {
      if (options?.create) writes.push(path + name);
      else if (!Object.keys(files).some(key=>key.startsWith(path+name+'/'))) throw new DOMException('Missing directory','NotFoundError');
      return directory(files,writes,path + name + '/');
    },
    async getFileHandle(name, options) {
      if (options?.create) writes.push(path + name);
      if (!(path + name in files)) throw new DOMException('Missing file','NotFoundError');
      return {getFile: async () => ({text: async () => files[path + name]})};
    }
  };
}

test('a portal requires Studio before writing anything, including after a cancelled or invalid selection', async t => {
  const writes = [], files = {'LEGGIMI.md':''};
  globalThis.window = {showDirectoryPicker:async () => directory(files, writes)};
  t.after(() => { delete globalThis.window; });
  const api = folderApi(null, null, true);
  const reject = async () => {
    await assert.rejects(api.setupFolder({azione:'crea'}), {codice:'installazione'});
    assert.equal((await api.status()).cartella.esiste,false);
    assert.deepEqual(writes,[]);
  };
  await reject();
  files['motore/src/roccia_music/server.py'] = '';
  files['motore/libreria.json'] = JSON.stringify(library);
  await reject();
  files['motore/.venv/pyvenv.cfg'] = '';
  for (const bad of ['{', '{}', JSON.stringify({...library,suoni:[]})]) {
    files['motore/libreria.json'] = bad;
    await reject();
  }
  files['motore/libreria.json'] = JSON.stringify(library);
  assert.equal((await api.setupFolder()).cartella.esiste,true);
  assert.equal(api.caps.libreria,true);
  assert.deepEqual(writes,['progetti','suoni-miei','.studio']);
  delete files['motore/.venv/pyvenv.cfg'];
  files['motore/venv/pyvenv.cfg'] = '';
  assert.equal((await api.setupFolder()).cartella.esiste,true);
});

test('packaged workspace opens with starter sounds before Python setup', async t=>{
  const writes=[], files={'LEGGIMI.md':'','motore/src/roccia_music/server.py':'',
    'motore/pyproject.toml':'','.studio/locale':'','Roccia MCP.html':'','motore/libreria.json':JSON.stringify(library)};
  globalThis.window={showDirectoryPicker:async()=>directory(files,writes)};
  t.after(()=>{delete globalThis.window;});
  const api=folderApi(null,null,true);
  assert.equal((await api.setupFolder()).cartella.esiste,true);
  assert.equal(api.caps.libreria,true);
});

const audio='Roccia Audio/';
const moduleFiles={
  'LEGGIMI.md':'','motore/src/roccia_music/server.py':'',
  'motore/pyproject.toml':'','.studio/locale':'','Roccia MCP.html':'','motore/libreria.json':JSON.stringify(library)
};
const workspaceFiles=Object.fromEntries(Object.entries(moduleFiles).map(([key,value])=>[audio+key,value]));

test('opening a workspace or its Audio child always binds the child and never writes to the portal or Vision', async t=>{
  const writes=[], files={...workspaceFiles,'Roccia Vision/projects/demo/project.json':'{}'};
  let path='';
  globalThis.window={showDirectoryPicker:async()=>directory(files,writes,path)};
  t.after(()=>{delete globalThis.window;});
  for(const portal of [false,true]) {
    const api=folderApi(null,null,portal);
    for(path of ['',audio]) {
      writes.length=0;
      const result=await api.setupFolder({azione:'usa'});
      assert.equal(result.cartella.nome,'Roccia Audio');
      assert.equal(api.caps.libreria,true);
      assert.deepEqual(writes,['progetti','suoni-miei','.studio'].map(item=>audio+item));
      assert.deepEqual(await api.readJSON('motore/libreria.json'),library);
    }
  }
});

test('missing, conflicting or interrupted Audio setup never creates new folders or replaces a working session',async t=>{
  const writes=[];
  let files=workspaceFiles;
  globalThis.window={showDirectoryPicker:async()=>directory(files,writes)};
  t.after(()=>{delete globalThis.window;});
  for(const portal of [false,true]) {
    const api=folderApi(null,null,portal);
    files=workspaceFiles;
    await api.setupFolder({azione:'usa'});
    writes.length=0;
    for(files of [
      {'Roccia Vision/package.json':'{}'},
      {'roccia.json':'{}'},
      {[audio+'motore/pyproject.toml']:''},
      {...workspaceFiles,[audio+'motore/libreria.json']:'{}'},
      {...workspaceFiles,...moduleFiles},
    ]) {
      await assert.rejects(api.setupFolder({azione:'usa'}),{codice:'installazione'});
      assert.deepEqual(writes,[]);
      assert.deepEqual(await api.readJSON('motore/libreria.json'),library);
    }
  }
});

test('Vision alone stays read-only and cannot hide an Audio conflict',async t=>{
  const writes=[]
  const vision={'Roccia Vision/visions.js':'','Roccia Vision/projects/film/model.obj':''}
  let files=vision
  globalThis.window={showDirectoryPicker:async()=>directory(files,writes)}
  t.after(()=>{delete globalThis.window})
  const api=folderApi(null,null,true)
  await api.setupFolder({azione:'usa'})
  assert.equal(api.visionOnly,true)
  assert.ok(api.reviewDirectory)
  files={...workspaceFiles,...moduleFiles,...vision}
  await assert.rejects(api.setupFolder({azione:'usa'}),{codice:'installazione'})
  assert.deepEqual(writes,[])
})

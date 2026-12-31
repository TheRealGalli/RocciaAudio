import { test } from 'node:test';
import assert from 'node:assert/strict';
import { roots } from '../../../src/roccia_music/studio/web/js/review-roots.js';

// Synthetic File System Access handles. No grants, file contents or real folders.
function folder(name, tree = {}) {
  const items = new Map(Object.entries(tree).map(([key, value]) => [
    key, value === null ? { kind: 'file', name: key } : folder(key, value),
  ]));
  function lookup(key, kind, options) {
    assert.equal(options, undefined);
    assert.ok(!key.includes('/') && !key.includes('\\') && key !== '..');
    if (!items.has(key)) throw new DOMException(key, 'NotFoundError');
    const entry = items.get(key);
    if (entry.kind !== kind) throw new DOMException(key, 'TypeMismatchError');
    return entry;
  }
  return {
    kind: 'directory', name,
    getDirectoryHandle: async (key, options) => lookup(key, 'directory', options),
    getFileHandle: async (key, options) => lookup(key, 'file', options),
    async *keys() { yield* items.keys(); },
    requestPermission() { assert.fail('Nessuna richiesta di permessi'); },
  };
}

async function check(workspace, audio, vision, placeholder = false) {
  const result = await roots(workspace);
  assert.equal(result.workspace, workspace);
  assert.equal(result.audio, audio);
  assert.equal(result.vision, vision);
  assert.equal(result.placeholder, placeholder);
}

test('cartella comune, anche dopo riconnessione e arrivo di Vision', async () => {
  const root = folder('Roccia MCP', {
    'roccia.json': null, 'Roccia Audio': { motore: {} }, 'Roccia Vision': { projects: {} },
  });
  const audio = await root.getDirectoryHandle('Roccia Audio');
  const vision = await root.getDirectoryHandle('Roccia Vision');
  await check(root, audio, null, true);
  const projects = await vision.getDirectoryHandle('projects');
  projects.keys = async function* () { yield '.DS_Store'; yield 'bozza'; assert.fail('Scansione superflua'); };
  await check(root, audio, vision);
  await check(audio, audio, null);
  await check(vision, null, vision);
});

test('Audio modulare, precedente e locale senza motore', async () => {
  const root = folder('Roccia MCP', { 'Roccia Audio': { motore: {} } });
  await check(root, await root.getDirectoryHandle('Roccia Audio'), null);
  for (const tree of [{ motore: {} }, { progetti: {} }, { '.studio': {} }]) {
    const audio = folder('Musica', tree);
    await check(audio, audio, null);
  }
});

test('Vision indipendente, con motore o soli contenuti in arrivo', async () => {
  for (const tree of [{ 'visions.js': null }, { mcp: { 'server.js': null }, projects: {} },
    { projects: { bozza: {} } }, { projects: { 'in-arrivo.rvp': null } }]) {
    const vision = folder('Revisione', tree);
    await check(vision, null, vision);
  }
});

test('cartelle vuote e metadati di sistema non abilitano Vision', async () => {
  await check(folder('Vuota'), null, null, true);
  await check(folder('Roccia Vision', { 'LEGGIMI.md': null }), null, null, true);
  await check(folder('Roccia MCP', { 'Roccia Vision': {} }), null, null, true);
  await check(folder('Vision', { projects: { '.DS_Store': null, 'desktop.ini': null } }), null, null, true);
});

test('nessuna ricerca ricorsiva, nessuna scelta automatica tra due copie Audio', async () => {
  await check(folder('Altro', { mcp: { 'server.js': null } }), null, null);
  await check(folder('Altro', { copia: { 'Roccia Vision': { 'visions.js': null } } }), null, null);
  const root = folder('Roccia MCP', { motore: {}, 'Roccia Audio': {}, 'Roccia Vision': { 'visions.js': null } });
  await check(root, null, await root.getDirectoryHandle('Roccia Vision'));
});

test('un permesso revocato resta distinto da una cartella vuota', async () => {
  const root = folder('Roccia Vision', { projects: {} });
  const projects = await root.getDirectoryHandle('projects');
  projects.keys = async function* () { throw new DOMException('Accesso revocato', 'NotAllowedError'); };
  await assert.rejects(roots(root), { name: 'NotAllowedError' });
});

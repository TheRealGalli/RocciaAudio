import test from 'node:test';
import assert from 'node:assert/strict';
import { describe, feedback } from '../../../src/roccia_music/studio/web/js/review-diff.js';

test('confronto in entrambe le lingue di atti, inquadrature, modelli, camera e durata', () => {
  const before = { duration: 10, acts: [{ shots: [{ camera: { x: 1 }, model: 'a' }] }] };
  const after = { duration: 12.5, acts: [{ shots: [{ camera: { x: 2 }, model: 'b' }, {}] }] };
  const copy = structuredClone(after);
  const it = describe(before, after).join(' ');
  const en = describe(before, after, false).join(' ');
  for (const word of ['Inquadrature', '1 → 2', 'Atti', 'Modelli', 'Camera', 'Durata', '10 → 12,5 s', 'Struttura']) assert.ok(it.includes(word), word);
  for (const word of ['Shots', 'Acts', 'Models', 'Camera', 'Duration', '12.5 s', 'Structure']) assert.ok(en.includes(word), word);
  assert.deepEqual(after, copy);
});

test('ignora ordine delle proprietà, rileva riordino e cambiamenti senza esporre contenuto', () => {
  assert.deepEqual(describe({ a: 2, b: 1 }, { b: 1, a: 2 }), []);
  assert.match(describe({ shots: [1, 2] }, { shots: [2, 1] })[0], /posizione 1/);
  const value = '/Users/demo/secret-token.js';
  const lines = describe({ camera: value, recipe: 'alert(1)' }, { camera: 'x', [value]: 'x' });
  assert.match(lines.join(' '), /Struttura/);
  assert.doesNotMatch(lines.join(' '), /Users|secret|alert|recipe|token/);
  assert.match(describe({ x: 1 }, { x: 2 }, false)[0], /changed/);
});

test('documenti incompleti e limiti espliciti, nessuna esecuzione', () => {
  assert.match(describe(null, {})[0], /attesa/);
  const data = Object.defineProperty({}, 'camera', { enumerable: true, get() { throw Error('getter'); } });
  assert.match(describe(data, {})[0], /parziale/);
  const large = { acts: Array(2000).fill(0) };
  const lines = describe(large, { acts: [] }, false);
  assert.ok(lines.length <= 8 && lines.every(s => s.length < 100));
  assert.match(lines.join(' '), /Partial/);
  const cycle = {}; cycle.loop = cycle;
  assert.match(describe(cycle, structuredClone(cycle)).join(' '), /parziale/);
});

test('feedback con fotogramma zero, riferimento locale e conservazione delle revisioni', () => {
  const data = { project: 'Orbita', version: 'v3', file: '/tmp/test/scena.json', part: 'Anello', frame: 0, note: 'Rallenta l’apertura del 20%.' };
  const it = feedback(data);
  for (const text of ['Orbita', 'v3', 'scena.json', 'Anello', 'fotogramma 0', data.note, 'conserva tutte le revisioni']) assert.ok(it.includes(text), text);
  assert.doesNotMatch(it, /tmp|test\//);
  const en = feedback({ ...data, file: 'C:\\work\\scena.json' }, false);
  assert.match(en, /scena.json.*frame 0.*preserve all previous revisions/);
  assert.doesNotMatch(en, /work/);
});

test('feedback limitato senza percorsi, marcatori di segreti o script', () => {
  for (const note of ['<script>alert(1)</script>', 'api_key: valore', 'Bearer abc', '/Users/demo/file', 'javascript:alert(1)']) {
    assert.equal(feedback({ note }), feedback({}));
  }
  assert.equal(feedback({ get note() { throw Error(); } }), feedback(null));
  assert.ok(feedback({ note: 'Alza la luce. '.repeat(100) }).length < 520);
});

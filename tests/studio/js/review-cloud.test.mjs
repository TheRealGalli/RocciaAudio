import test from 'node:test';
import assert from 'node:assert/strict';
import { cloud } from '../../../src/roccia_music/studio/web/js/review-cloud.js';

const point = (x, y, z, part, color = '#ff6a1a') => ({ x, y, z, part, color });
const batch = (...points) => ({ points, count: points.length });
const subject = batch(point(-1, 0, 0, 'a'), point(1, 0, 0, 'b', '#aabbcc'));

// No bitmap or browser. Collect projected coordinates and drawing attributes only.
function fixture(data = subject) {
  const calls = [], hits = [], captures = new Set(), attrs = new Map();
  const ctx = {
    setTransform() {},
    clearRect() { calls.length = 0; },
    fillRect(x, y, w, h) {
      calls.push({ x: x + w / 2, y: y + h / 2, color: this.fillStyle, alpha: this.globalAlpha });
    }
  };
  let queued = null;
  const view = Object.assign(new EventTarget(), {
    requestAnimationFrame(fn) { queued = fn; return 1; },
    cancelAnimationFrame() { queued = null; }
  });
  const canvas = Object.assign(new EventTarget(), {
    ownerDocument: { defaultView: view }, tabIndex: -1,
    style: { touchAction: 'pan-y', cursor: '' }, clientWidth: 400, clientHeight: 300,
    getContext: () => ctx,
    getBoundingClientRect: () => ({ left: 10, top: 20, width: canvas.clientWidth, height: canvas.clientHeight }),
    getAttribute: k => attrs.get(k) ?? null, setAttribute: (k, v) => attrs.set(k, v),
    removeAttribute: k => attrs.delete(k), hasAttribute: k => attrs.has(k),
    setPointerCapture: id => captures.add(id), hasPointerCapture: id => captures.has(id),
    releasePointerCapture: id => captures.delete(id), focus() {}
  });
  const send = (type, x, y, id = 1, props = {}) => canvas.dispatchEvent(Object.assign(
    new Event(type, { cancelable: true }),
    { clientX: x + 10, clientY: y + 20, button: 0, pointerId: id, ...props }
  ));
  const key = key => send('keydown', 0, 0, 0, { key });
  const flush = () => { const fn = queued; queued = null; fn?.(); return calls.slice(); };
  canvas.addEventListener('part', e => hits.push(e.detail));
  const viewer = cloud(canvas, data);
  flush();
  return { viewer, canvas, send, key, flush, hits, captures, view, attrs };
}

test('profondità, colori RVP e selezione del punto anteriore, anche con ID zero', () => {
  const { flush, hits, send, key } = fixture(batch(point(0,0,1,0,'#123456'), point(0,0,-1,'dietro')));
  const [back, front] = flush();
  assert.equal(front.color, '#123456');
  assert.ok(front.alpha > back.alpha);
  send('click', 200, 150);
  send('click', 0, 0);
  key('Enter');
  assert.deepEqual(hits, [0, 0]);
});

test('orbita completa oltre i poli, nessuna selezione durante il trascinamento', () => {
  const { send, flush, hits, key } = fixture(batch(point(0,0,1,'fronte'), point(0,0,-1,'retro','#abcdef')));
  send('pointerdown', 200, 150);
  send('pointermove', 200, 450);
  send('pointerup', 200, 450);
  send('click', 200, 150);
  assert.deepEqual(hits, []);
  assert.equal(flush().at(-1).color, '#abcdef');
  send('pointerdown', 200, 150);
  send('pointerup', 200, 150);
  send('click', 200, 150);
  assert.deepEqual(hits, ['retro']);
  key('Home');
  assert.equal(flush().at(-1).color, '#ff6a1a');
});

test('pinch, rotella e tastiera cambiano lo zoom, F inquadra', () => {
  const { send, flush, key } = fixture();
  const left = () => flush().find(p => p.color === '#ff6a1a').x;
  const initial = left();
  send('pointerdown', 100, 150);
  send('pointerdown', 200, 150, 2);
  send('pointermove', 250, 150, 2);
  send('pointerup', 250, 150, 2);
  send('pointerup', 100, 150);
  assert.ok(left() < initial);
  key('F');
  assert.equal(left(), initial);
  send('wheel', 0, 0, 1, { deltaY: 100 });
  assert.ok(left() > initial);
  key('0');
  key('+');
  assert.ok(left() < initial);
  key('-');
  assert.equal(left(), initial);
});

test('setData mantiene camera e parte evidenziata e non altera i dati forniti', () => {
  const { viewer, flush, key } = fixture();
  const raw = flush();
  key('ArrowRight');
  key('+');
  viewer.focus('b');
  const moved = flush();
  assert.notDeepEqual(moved, raw);
  const updated = structuredClone(subject);
  updated.points[1].color = '#112233';
  updated.count = 20000;
  viewer.setData(updated);
  const result = flush();
  assert.deepEqual(result.map(p => p.x), moved.map(p => p.x));
  assert.ok(result.find(p => p.color === '#ff6a1a').alpha < .2);
  assert.ok(result.find(p => p.color === '#112233').alpha > .4);
  viewer.focus(null);
  assert.ok(flush().every(p => p.alpha > .4));
  assert.deepEqual(updated.points[0], subject.points[0]);
});

test('dati in arrivo o malformati conservano l’ultima nuvola valida', () => {
  const { viewer, flush, key } = fixture(null);
  assert.deepEqual(flush(), []);
  viewer.setData(subject);
  const before = flush();
  for (const bad of [null, {}, batch(), batch(point(3, 5, NaN, 0)), batch(point(0,0,0,1), null)]) {
    viewer.setData(bad);
    key('Home');
    assert.deepEqual(flush(), before);
  }
  viewer.setData(batch(point(200, 50, 100, 'solo', 'invalid')));
  key('F');
  assert.deepEqual(flush().map(p => [p.x, p.y, p.color]), [[200, 150, '#fff3c4']]);
});

test('ridimensionamento, perdita di cattura e distruzione ripetuta', () => {
  const { canvas, viewer, send, flush, attrs, captures, hits, view, key } = fixture();
  canvas.clientWidth = 250;
  view.dispatchEvent(new Event('resize'));
  const before = flush();
  assert.ok(before.every(p => p.x > 0 && p.x < 250));
  send('pointerdown', 60, 150);
  captures.delete(1);
  send('lostpointercapture', 60, 150);
  send('pointermove', 130, 170);
  assert.deepEqual(flush(), before);
  send('pointerdown', 60, 150);
  key('ArrowUp');
  viewer.destroy();
  viewer.destroy();
  assert.equal(captures.size, 0);
  assert.equal(canvas.style.touchAction, 'pan-y');
  assert.equal(attrs.size, 0);
  send('click', before[0].x, before[0].y);
  key('ArrowDown');
  viewer.setData(subject);
  assert.deepEqual(flush(), before);
  assert.deepEqual(hits, []);
});

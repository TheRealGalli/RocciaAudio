import test from 'node:test'
import assert from 'node:assert/strict'
import {sceneInfo} from '../../../src/roccia_music/studio/web/js/review-scene.js'

const times = data => sceneInfo(data).shots.map(s => [s.start, s.duration])

test('film · durata di coda, stacchi al primo frame visibile, musica', () => {
  const film = {title: 'Prova', fps: 25, music: {file: 'assets/mix.wav', bpm: 120, start: 5},
    shots: [{name: 'A'}, {label: 'B', from: 1.01}, {from: {bar: 1}}]}
  assert.deepEqual(sceneInfo(JSON.stringify(film)), {
    title: 'Prova', fps: 25, duration: 6, audio: 'assets/mix.wav',
    shots: [
      {label: 'A', start: 0, duration: 1.04, model: '', camera: ''},
      {label: 'B', start: 1.04, duration: .96, model: '', camera: ''},
      {label: '3', start: 2, duration: 4, model: '', camera: ''}
    ]
  })
})

test('atti · livelli modello, sezioni ripetute e inizio del mix', () => {
  const data = {fps: 24, music: {start: 4, timing: {seconds: 12, sections: [
    {name: 'A', from: 4, to: 5}, {name: 'A', from: 6, to: 7}
  ]}}, acts: [
    {world: [{name: 'fog'}, {name: 'model', set: {scene: 'assets/a.rvp'}}],
      camera: {turn: 'mix(-32,32,smooth(0,1,p))', tilt: 10}},
    {world: 'model', set: {scene: 'assets/b.rvp'}, from: {section: 'A', time: 2, end: true}, camera: 'locked'}
  ]}
  const info = sceneInfo(data)
  assert.equal(info.duration, 8)
  assert.deepEqual(times(data), [[0, 3], [3, 5]])
  assert.deepEqual(info.shots.map(s => [s.model, s.camera]), [['assets/a.rvp', 'orbit'], ['assets/b.rvp', 'locked']])
})

test('particle_video · parametri video annidati e sorgente RVP', () => {
  const data = {name: 'Studio', video: {title: 'Luce', fps: 24, duration: 2, music: {file: 'assets/t.flac'}},
    shots: [{source: 'assets/m.rvp', camera: 'dolly'}]}
  assert.deepEqual(sceneInfo(data), {title: 'Luce', fps: 24, duration: 2, audio: 'assets/t.flac',
    shots: [{label: '1', start: 0, duration: 2, model: 'assets/m.rvp', camera: 'dolly'}]})
})

test('av-edit · intervallo di esportazione e offset sorgente non spostano la sequenza', () => {
  const plan = {schema: 'roccia.av-edit/1', name: 'Corto', fps: 24, frames: 12, range: [6, 18],
    totalFrames: 72, timeline: [{work: 'Alba', from: 0, to: 24, start: 8},
      {work: 'Sera', from: 24, frames: 48, start: 11, camera: 'crane'}]}
  const info = sceneInfo({plan, recipe: {music: {file: 'assets/abc.m4a'}}})
  assert.equal(info.audio, 'assets/abc.m4a')
  assert.equal(info.duration, 3)
  assert.equal(info.shots[1].label, 'Sera')
  assert.deepEqual(times(plan), [[0, 1], [1, 2]])
})

test('ricetta AV · durata in frame e stacco su attacco incorporato', () => {
  assert.deepEqual(times({fps: 24, music: {start: 3, timing: {hits: {kick: [3, [5, .8]]}}},
    shots: [{work: 'Uno', frames: 12}, {work: 'Due', until: {hit: 'kick', index: 1}}]}),
    [[0, .5], [.5, 1.5]])
})

test('bozza · esclusioni con e senza tempi fissi, nessuna modifica dei dati', () => {
  const draft = {schema: 'roccia.monitor/1', fps: 30, fixed: true, shots: [
    {work: 'A', first: 300, frames: 30}, {work: 'B', frames: 60, off: true},
    {work: 'C', frames: 15}, {work: 'D', frames: 15, off: true}
  ]}
  const before = structuredClone(draft)
  assert.deepEqual(times({draft}), [[0, 1], [3, .5]])
  assert.equal(sceneInfo(draft).duration, 4)
  assert.deepEqual(times({...draft, fixed: false}), [[0, 1], [1, .5]])
  assert.deepEqual(draft, before)
})

test('dati in arrivo · nessuna lettura della mappa esterna, solo intervalli noti', () => {
  for (const data of [null, false, '{', [], {shots: []}]) {
    assert.deepEqual(sceneInfo(data), {title: '', fps: 30, duration: 0, audio: '', shots: []})
  }
  assert.deepEqual(times({music: {timing: 'assets/mappa.json'}, acts: [{}, {from: 2}, {from: {bar: 5}}]}), [[0, 2]])
})

test('limiti · durata, fps, dimensione del testo e numero di scene', () => {
  const result = sceneInfo({fps: 1e9, title: 'x'.repeat(200), duration: 1e9,
    shots: Array.from({length: 500}, (_, from) => ({from}))})
  assert.equal(result.fps, 30)
  assert.equal(result.duration, 900)
  assert.equal(result.title.length, 100)
  assert.equal(result.shots.length, 128)
  assert.equal(result.shots.at(-1).duration, 1)
  assert.deepEqual(times({fps: 30, shots: [{frames: 1e9}]}), [[0, 900]])
})

test('nessun percorso assoluto, URL, traversal o formula tra i metadati', () => {
  for (const prefix of ['/tmp/', 'C:\\dir\\', '../', 'assets/../', '//host/', 'https://host/', 'file:', 'data:', 'assets/%2e%2e/']) {
    const data = {title: prefix + 't', music: {file: prefix + 'm.wav'},
      acts: [{name: '<script>', camera: 'throw Error()', set: {scene: prefix + 'm.rvp'}}]}
    const info = sceneInfo(data)
    assert.equal(info.audio, '')
    assert.equal(info.title, '')
    assert.deepEqual(info.shots, [{label: '1', start: 0, duration: 30, camera: '', model: ''}])
  }
})

test('un evento AV mancante non anticipa le scene successive', () => {
  const data = {fps: 24, shots: [{frames: 24}, {until: {event: 'ext'}}, {frames: 48}]}
  assert.deepEqual(times(data), [[0, 1]])
})

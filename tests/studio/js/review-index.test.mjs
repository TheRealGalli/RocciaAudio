import test from 'node:test'
import assert from 'node:assert/strict'
import { scan } from '../../../src/roccia_music/studio/web/js/review-index.js'

const folder = (name, ...items) => ({
  kind: 'directory', name,
  async queryPermission(options) {
    assert.deepEqual(options, { mode: 'read' })
    return 'granted'
  },
  async *entries() { for (const item of items) yield [item.name, item] },
  async getDirectoryHandle(key, options) {
    assert.equal(options.create, false)
    const item = items.find(h => h.name === key)
    if (!item) throw new DOMException('', 'NotFoundError')
    return item
  }
})
const file = (name, lastModified = 1, size = 10, data) => ({
  kind: 'file', name,
  async getFile() {
    return { lastModified, size, async text() {
      if (data === undefined) assert.fail('Lettura del contenuto di ' + name)
      return data
    } }
  }
})
const forbid = name => ({ name, kind: 'directory', entries() { assert.fail(name) } })
const vision = (...items) => folder('Roccia Vision', forbid('archivio'), folder('projects', ...items))

test('Un progetto, più opere, versioni e revisioni, senza leggere i media', async () => {
  const film = file('prova-v7.mp4', 42, 500)
  const dir = folder('Prova_1',
    file('project.json', 4, 45, '{"title":"  Arco  "}'),
    file('luna.json', 9, 35, '{"acts":[{}]}'), file('sole.json', 4, 9, '{}'),
    folder('versions', folder('luna', file('002.json'), file('1001.json'))),
    folder('.monitor', folder('d-luna-v2', file('r8.json'), file('r8.tmp'))),
    folder('out', film, film, folder('av-edit', folder('taglio', file('timeline.json'), file('visione.mp4'))),
      folder('luna-studio', file('locandina.jpg'), file('ricetta.json'), file('risultato.json')),
      folder('vecchio-studio', file('archiviata'), file('vecchio.mp4')), forbid('frames')),
    folder('assets', file('base.RVP'), file('suono.wav'), file('suono.timing.json')))
  const rows = await scan(vision(dir, forbid('.jobs')))
  assert.equal(rows.length, 1)
  const [row] = rows
  assert.equal(row.directory, dir)
  assert.deepEqual([row.id, row.title, row.kind, row.updated], ['Prova_1', 'Arco', 'video', 42])
  assert.deepEqual(row.files[0], { path: 'out/prova-v7.mp4', kind: 'video', size: 500, modified: 42, version: 'v7' })
  const paths = Object.fromEntries(row.files.map(f => [f.path, f.kind + f.version]))
  assert.equal(Object.keys(paths).length, row.files.length)
  assert.deepEqual(paths, {
    'project.json': 'other', 'sole.json': 'scene', 'luna.json': 'scene', 'assets/base.RVP': 'model',
    'versions/luna/002.json': 'scenev2', 'versions/luna/1001.json': 'scenev1001',
    '.monitor/d-luna-v2/r8.json': 'scener8', 'out/prova-v7.mp4': 'videov7',
    'out/av-edit/taglio/timeline.json': 'scene', 'out/av-edit/taglio/visione.mp4': 'video',
    'out/luna-studio/locandina.jpg': 'image', 'out/luna-studio/ricetta.json': 'scene',
    'out/luna-studio/risultato.json': 'other'
  })
})

test('Cartelle projects e documenti, classificazione, ordinamento e file incompleti', async () => {
  const dir = folder('projects',
    folder('alba', file('opera.json', 3, 32, '{"title":"Sole","shots":[{}]}')),
    folder('buio', file('buio.json', 5, 80000), folder('assets', file('pezzo.glb', 6))),
    folder('neve', folder('documenti', file('scena.json')), folder('out', file('vista.png', 9, 0))),
    folder('cielo', file('cielo.json', 2, 4, '{"ti')),
    folder('vuoto'))
  const rows = await scan(dir)
  assert.deepEqual(rows.map(p => [p.title, p.kind]), [
    ['neve', 'image'], ['buio', 'model'], ['Sole', 'video'], ['cielo', 'other'], ['vuoto', 'other']
  ])
  assert.equal(rows[0].files[0].size, 0)
  assert.equal(rows[0].files[1].path, 'documenti/scena.json')
  assert.equal(rows.at(-1).updated, 0)
  assert.deepEqual(await scan(folder('Roccia Vision')), [])
})

test('only seleziona direttamente il progetto e rifiuta percorsi', async () => {
  const home = folder('projects', forbid('altro'), folder('uno', file('uno.rvp')))
  home.entries = () => assert.fail('Enumerazione globale')
  assert.equal((await scan(home, { only: 'uno' }))[0].kind, 'model')
  assert.deepEqual(await scan(home, { only: 'assente' }), [])
  for (const only of ['', '../uno', '/altro', '.jobs', null]) {
    await assert.rejects(scan(home, { only }), TypeError)
  }
})

test('Niente percorsi esterni o script, supporto a values e file che scompaiono', async () => {
  const missing = { kind: 'file', name: 'tmp.png', getFile() { throw new DOMException('', 'NotFoundError') } }
  const bad = { kind: 'file', name: '../forbidden.rvp', getFile() { assert.fail() } }
  const doc = file('test.json', 3, 80, '{"title":"<script>","extends":"../extra"}')
  const dir = { kind: 'directory', name: 'test', values: () => [missing, bad, doc, forbid('extra'), file('code.js')] }
  const [row] = await scan(vision(dir))
  assert.equal(row.title, 'test')
  assert.deepEqual(row.files.map(f => f.path), ['test.json'])
})

test('Revoca durante la scansione e permesso da richiedere', async () => {
  const root = vision(folder('test'))
  const states = ['granted', 'denied', 'prompt']
  root.queryPermission = async () => states.shift()
  await assert.rejects(scan(root), { name: 'NotAllowedError' })
  await assert.rejects(scan(root), { name: 'NotAllowedError' })
  const denied = { kind: 'file', name: 'a.mp4', getFile() { throw new DOMException('', 'NotAllowedError') } }
  await assert.rejects(scan(vision(folder('a', denied))), { name: 'NotAllowedError' })
})

test('Limiti per progetti e voci scartate, senza risultati troncati', async () => {
  await assert.rejects(scan(vision(...Array.from({ length: 257 }, (_, i) => folder('p' + i)))), RangeError)
  await assert.rejects(scan(vision(folder('grande', ...Array(4097).fill(file('a.txt'))))), RangeError)
})

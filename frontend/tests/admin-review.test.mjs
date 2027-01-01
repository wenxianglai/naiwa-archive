import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openPage } from './page.mjs'

async function review(t, pictures = [waiting, suggested]) {
  const page = await openPage(t)
  globalThis.document = { createElement: () => ({}), querySelector: () => null, querySelectorAll: () => [] }
  t.after(() => { delete globalThis.document })
  window.clearTimeout = clearTimeout
  const { api } = await page.load('admin/data/api.ts')
  t.mock.method(api, 'inspect', async file => ({ digest: file.name }))
  t.mock.method(api, 'inbox', async () => ({ pictures, folder: 'test' }))
  t.mock.method(api, 'names', async () => ({ tag: [], series: [] }))
  const entries = new Map()
  const storage = {
    getItem: key => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, value),
    removeItem: key => entries.delete(key),
  }
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage })
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete globalThis.localStorage
  })
  return {
    load: page.load,
    ...await page.load('admin/features/review/batch.ts'),
    ...await page.load('admin/features/review/filters.ts'),
    ...await page.load('admin/features/review/opinion.ts'),
    ...await page.load('admin/data/drafts.ts'),
    ...await page.load('admin/features/review/intake.ts'),
    api,
    storage,
  }
}

const waiting = { digest: 'one', name: '不发奶龙从我做起.jpg', state: 'waiting' }
const suggested = { ...waiting, digest: 'two', model: { tag: ['艺术'], series: '世界名画' } }

test('模型说不准时在待审队列提示，保留人工复核且不预选退回原因', async t => {
  const { remarkOn, doubtAbout, isIn } = await review(t)
  const entry = { ...waiting, model: { answer: 'unsure', tag: [], series: null } }
  assert.equal(remarkOn(entry), '模型说不准')
  assert.equal(doubtAbout(entry).reason, null)
  assert.ok(isIn('rest', entry))
  assert.ok(!isIn('clear', entry))
})

test('审核队列每页 20 张，选图、搜索、切换标签和深链接都定位到对应页', async t => {
  const pictures = Array.from({ length: 43 }, (_, i) => ({
    ...waiting, digest: String(i + 1), name: (i + 1) + '.png',
  }))
  const { load } = await review(t, [...pictures, { ...waiting, digest: 'done', state: 'accepted', meme: 1 }])
  const loaded = []
  globalThis.Image = class {
    set src(url) { loaded.push(url) }
    async decode() {}
  }
  t.after(() => { delete globalThis.Image })
  const r = await load('admin/features/review/desk.ts')
  await r.openDesk()
  assert.deepEqual(r.queuePage().rows, pictures.slice(0, 20))
  await r.openEntry(pictures[19])
  assert.ok(!loaded.includes('inbox/21/image'))
  await r.walk(1)
  assert.equal(r.queuePage().start, 20)
  assert.equal(r.desk.get().shown.digest, '21')
  await r.switchTab('accepted')
  assert.equal(r.queuePage().total, 1)
  await r.switchTab('waiting')
  assert.equal(r.queuePage().start, 20)
  await r.movePage(1)
  assert.deepEqual(r.queuePage().rows, pictures.slice(40))
  await r.movePage(1)
  assert.equal(r.desk.get().shown.digest, '41')
  await r.searchFor('42.png')
  assert.deepEqual(r.queuePage().rows, [pictures[41]])
  await r.openDesk('42')
  assert.equal(r.queuePage().start, 40)
  await r.movePage(-1)
  assert.equal(r.desk.get().shown.digest, '21')
})

test('清单草稿写入失败时不把私人文件名送入队列，其他文件仍可加入', async t => {
  const { api, prepareBatch, addToInbox, storage, readDraft } = await review(t)
  const name = '0001 私人备注.jpg'
  const jpg = filename => new File([Uint8Array.of(255, 216, 255)], filename)
  const files = [jpg(name), jpg('普通.jpg'), new File([JSON.stringify({ [name]: { name: null } })], 'manifest.json')]
  const upload = t.mock.method(api, 'addToInbox', async file => ({ digest: file.name, state: 'waiting', added: true }))
  const save = storage.setItem
  storage.setItem = () => { throw new Error('QuotaExceededError') }
  const batch = await prepareBatch({ files, folders: 0 })
  await addToInbox(batch)
  assert.deepEqual(upload.mock.calls.map(call => call.arguments[0].name), ['普通.jpg'])
  assert.equal(batch.refused[0].name, name)
  assert.match(batch.refused[0].reason, /草稿/)
  storage.setItem = save
  storage.setItem('naiwa:v1:' + name, JSON.stringify({ tag: ['早期草稿'], series: null }))
  await addToInbox(await prepareBatch({ files: [files[0], files[2]], folders: 0 }))
  assert.deepEqual(readDraft(name, '私人备注'), { name: null, tag: ['早期草稿'], series: null })
})

async function readyUpload(t, load, files) {
  const { startUpload, openUploads } = await load('admin/features/pictures/uploads.ts')
  startUpload({ files, folders: 0 })
  const [upload] = openUploads.get()
  const count = files.filter(file => file.name !== 'manifest.json').length
  await t.waitFor(() => assert.equal(upload.state.get().rows.filter(row => row.state === 'ready').length, count))
  return upload
}

test('图片页重复送审时保留队列标注和审核页的新草稿', async t => {
  const { api, load, labelsFor, replaceDraft } = await review(t)
  const draft = { name: '脚本标注', tag: ['开心'], series: null }
  const edited = { name: '人工修改', tag: [], series: '合集' }
  const files = ['a.jpg', 'b.jpg'].map(name => new File([Uint8Array.of(255, 216, 255)], name))
  t.mock.method(api, 'addToInbox', async file => ({ digest: file.name, added: false, state: 'waiting' }))
  const upload = await readyUpload(t, load, files)
  replaceDraft('b.jpg', edited)
  const { uploaded, failed } = await upload.send()
  assert.equal(failed, 0)
  assert.deepEqual(uploaded.map(row => row.added), [false, false])
  assert.ok(uploaded.every(row => !row.draft && !row.undo_token))
  assert.deepEqual(labelsFor({ ...waiting, digest: 'a.jpg', draft }), draft)
  assert.deepEqual(labelsFor({ ...waiting, digest: 'b.jpg', draft }), edited)
})

test('断线后重试重复送审不会留下空草稿', async t => {
  const { api, load, readDraft } = await review(t)
  const { NoConnection } = await load('admin/data/api.ts')
  const file = new File([Uint8Array.of(255, 216, 255)], 'a.jpg')
  const send = t.mock.method(api, 'addToInbox', async () => ({ digest: file.name, added: false, state: 'waiting' }))
  send.mock.mockImplementationOnce(async () => { throw new NoConnection() })
  const upload = await readyUpload(t, load, [file])
  assert.ok((await upload.send()).lost)
  const retry = await upload.send()
  assert.deepEqual(retry.uploaded.map(row => row.added), [false])
  assert.equal(readDraft(file.name), null)
})

test('后台已收图但回包丢失时重试保留清单中的空名称和标签', async t => {
  const { api, load, readDraft, takeBack } = await review(t)
  const { NoConnection } = await load('admin/data/api.ts')
  const file = new File([Uint8Array.of(255, 216, 255)], '私人备注.jpg')
  const labels = { name: null, tag: ['开心'], series: null }
  const manifest = new File([JSON.stringify({ [file.name]: labels })], 'manifest.json')
  let received = null
  t.mock.method(api, 'addToInbox', async (_, operation) => {
    if (received === null) {
      received = operation
      throw new NoConnection()
    }
    return { digest: file.name, added: Boolean(received && received === operation), state: 'waiting', undo_token: '凭据' }
  })
  const upload = await readyUpload(t, load, [file, manifest])
  assert.ok((await upload.send()).lost)
  const retry = await upload.send()
  assert.deepEqual(readDraft(file.name), labels)
  assert.equal(retry.uploaded[0].added, true)
  t.mock.method(api, 'undoAdd', async tokens => {
    assert.deepEqual(tokens, new Map([[file.name, '凭据']]))
    return { removed: [file.name] }
  })
  assert.equal((await takeBack({ pictures: retry.uploaded })).restored, 1)
  assert.equal(readDraft(file.name), null)
})

test('审核页断线重试沿用本张的操作标识，下一张另用标识', async t => {
  const { load, prepareBatch, addToInbox } = await review(t)
  const { NoConnection } = await load('admin/data/api.ts')
  const files = ['a.jpg', 'b.jpg'].map(name => new File([Uint8Array.of(255, 216, 255)], name))
  const batch = await prepareBatch({ files, folders: 0 })
  const operations = []
  t.mock.method(globalThis, 'fetch', async (path, { body }) => {
    const [endpoint, query] = path.split('?')
    assert.equal(endpoint, 'inbox')
    operations.push(new URLSearchParams(query).get('operation_id'))
    if (operations.length === 1) throw new TypeError('network error')
    if (operations.length === 2) return new Response('{"digest":')
    return Response.json({ digest: body.name, added: true, state: 'waiting', undo_token: body.name })
  })
  await assert.rejects(addToInbox(batch), NoConnection)
  await assert.rejects(addToInbox(batch), NoConnection)
  await addToInbox(batch)
  assert.ok(operations[0] && operations[3])
  assert.equal(operations[0], operations[1])
  assert.equal(operations[1], operations[2])
  assert.notEqual(operations[2], operations[3])
  assert.deepEqual(batch.pictures.map(row => row.digest), ['a.jpg', 'b.jpg'])
})

test('图片页编辑的草稿保存失败时暂停送审，重试后保留修改', async t => {
  const { api, load, storage, readDraft, replaceDraft } = await review(t)
  const file = new File([Uint8Array.of(255, 216, 255)], 'a.jpg')
  replaceDraft(file.name, { name: '旧名', tag: [], series: null })
  const send = t.mock.method(api, 'addToInbox', async () => ({ digest: file.name, added: true, state: 'waiting', undo_token: '凭据' }))
  const upload = await readyUpload(t, load, [file])
  const save = storage.setItem
  storage.setItem = () => { throw new Error('QuotaExceededError') }
  upload.edit(upload.state.get().rows[0].key, { name: '新名' })
  assert.equal((await upload.send()).failed, 1)
  assert.equal(send.mock.callCount(), 0)
  storage.setItem = save
  const result = await upload.send()
  assert.deepEqual(result.uploaded.map(row => [row.digest, row.undo_token]), [[file.name, '凭据']])
  assert.equal(readDraft(file.name).name, '新名')
})

test('图片页保存失败后，重试不会覆盖别处补写的审核草稿', async t => {
  const { api, load, storage, readDraft, replaceDraft } = await review(t)
  const file = new File([Uint8Array.of(255, 216, 255)], 'a.jpg')
  const send = t.mock.method(api, 'addToInbox', async () => assert.fail())
  const upload = await readyUpload(t, load, [file])
  const save = storage.setItem
  storage.setItem = () => { throw new Error('QuotaExceededError') }
  upload.edit(upload.state.get().rows[0].key, { name: '本页修改' })
  storage.setItem = save
  replaceDraft(file.name, { name: '另一窗口', tag: [], series: null })
  assert.equal((await upload.send()).failed, 1)
  assert.equal(send.mock.callCount(), 0)
  assert.match(upload.state.get().rows[0].problem, /别处/)
  assert.equal(readDraft(file.name).name, '另一窗口')
})

test('脚本送审的标注可编辑，人工修改优先于来源和模型', async t => {
  const { labelsFor, replaceDraft } = await review(t)
  const entry = { ...suggested, draft: { name: '待审', tag: ['默认'], series: null } }
  assert.deepEqual(labelsFor(entry), entry.draft)
  const edited = { name: '已修改', tag: [], series: '修改' }
  replaceDraft(entry.digest, edited)
  assert.deepEqual(labelsFor(entry), edited)
})

test('人工批量通过可收录未检测、模型存疑和建议修复的原图，按预览标注提交', async t => {
  const rows = [
    waiting,
    { ...suggested, model: { ...suggested.model, answer: 'unsure' } },
    { ...waiting, digest: 'three', restore_issues: ['watermark'], model: { answer: 'no', tag: [], series: null } },
    { ...waiting, digest: 'four', restore_issues: ['unclear'] },
  ]
  const current = rows.map(row => ({ ...row, model: { answer: 'yes', tag: ['迟到的建议'], series: null } }))
  const { api, isIn, preview, decidePlan } = await review(t, current)
  assert.ok(rows.every(row => !isIn('clear', row)))
  assert.ok(isIn('restore', rows[2]))
  const accept = t.mock.method(api, 'accept', async entry => ({ status: 'imported', id: current.indexOf(entry) }))
  const plan = preview(rows)
  const result = await decidePlan(plan, null)
  assert.deepEqual(accept.mock.calls.map(call => call.arguments), plan.map(({ before }, i) => [current[i], before, 'bulk']))
  assert.equal(result.changed, rows.length)
  assert.equal(result.left.size, 0)
})

test('旧草稿缺少名称时，网格明确清空后不再被迟到的建议填回，撤销恢复旧草稿', async t => {
  const row = { ...waiting, name: '0001.jpg' }
  const { labelsFor, renamePlan, savePlan, replaceDraft } = await review(t, [row])
  replaceDraft(row.digest, { tag: ['旧标签'], series: null })
  const saved = await savePlan([renamePlan(row, labelsFor(row), '')])
  assert.equal(saved.changed, 1)
  row.suggestion = { name: '模型名', tag: [], series: null, answer: 'yes', version: 'v1' }
  assert.deepEqual(labelsFor(row), { name: null, tag: ['旧标签'], series: null })
  assert.equal(await saved.undo(), 1)
  assert.deepEqual(labelsFor(row), { name: '模型名', tag: ['旧标签'], series: null })
})

test('批量通过跳过预览后新增或改变的重复提示，重新预览确认后才能通过', async t => {
  const rows = [waiting, { ...suggested, twin: 'old' }]
  const current = [{ ...waiting, similar: 15 }, { ...suggested, twin: 'new' }]
  const { api, preview, decidePlan } = await review(t, current)
  const accept = t.mock.method(api, 'accept', async entry => ({ status: 'imported', id: entry === current[0] ? 1 : 2 }))
  const result = await decidePlan(preview(rows), null)
  assert.equal(accept.mock.callCount(), 0)
  assert.deepEqual([...result.left], ['one', 'two'])
  assert.match(result.problem, /重复/)
  assert.equal((await decidePlan(preview(current), null)).changed, 2)
})

test('撤销超过 5000 张的通过按接口上限分批，不重复下架', async t => {
  const rows = Array.from({ length: 5001 }, (_, i) => ({ ...waiting, digest: String(i + 1) }))
  const { api, preview, decidePlan, labelsFor } = await review(t, rows)
  t.mock.method(api, 'accept', async entry => ({ status: 'imported', id: Number(entry.digest) }))
  const pictures = rows.map(row => ({ ...labelsFor(row), digest: row.digest, id: Number(row.digest) }))
  t.mock.method(api, 'pictures', async () => pictures)
  const seen = []
  let interrupt = true
  t.mock.method(api, 'takeDown', async items => {
    assert.ok(items.length > 0 && items.length <= 5000)
    if (interrupt && seen.length) throw new Error('中断')
    seen.push(...items.map(item => item.id))
  })
  const result = await decidePlan(preview(rows), null)
  await assert.rejects(result.undo, /中断/)
  interrupt = false
  assert.equal(await result.undo(), rows.length)
  assert.deepEqual(seen, pictures.map(item => item.id))
})

test('清单明确留空时不公开文件名，省略名称才用文件名，撤销导入时删除未改动的草稿', async t => {
  const { api, prepareBatch, addToInbox, takeBack, labelsFor, readDraft } = await review(t)
  const manifest = {
    '0001 私人备注.jpg': { name: null },
    '0002 春天.jpg': { name: '0002 春天' },
    '0003 大笑.jpg': { tag: ['经典'] },
  }
  const files = Object.keys(manifest).map(name => new File([Uint8Array.of(255, 216, 255)], name))
  const batch = await prepareBatch({
    files: [...files, new File([JSON.stringify(manifest)], 'manifest.json')], folders: 0,
  })
  t.mock.method(api, 'addToInbox', async file => ({
    digest: file.name, state: 'waiting', added: true, undo_token: '凭据' + file.name,
  }))
  t.mock.method(globalThis, 'fetch', async (_, request) => Response.json({ removed: JSON.parse(request.body).digests }))
  await addToInbox(batch)
  const titles = files.map(({ name }) => labelsFor({ ...waiting, name, digest: name }).name)
  assert.deepEqual(titles, [null, '0002 春天', '大笑'])
  await takeBack(batch)
  for (const { name } of files) assert.equal(readDraft(name), null)
})

test('撤销时保留已重新加入和缺少凭据的草稿，只回退本次移除的图片', async t => {
  const { takeBack, readDraft, replaceDraft } = await review(t)
  const after = { name: '大笑', tag: [], series: null }
  const pictures = ['重加', '缺失', '本次'].map(digest => {
    replaceDraft(digest, after)
    return { ...waiting, digest, added: true, undo_token: digest === '缺失' ? undefined : '凭据' + digest,
      draft: { before: null, after } }
  })
  pictures.push({ ...pictures[0], added: false, undo_token: undefined })
  const undo = t.mock.method(globalThis, 'fetch', async () => Response.json({ removed: ['本次'] }))
  assert.deepEqual(await takeBack({ pictures }), { removed: 1, restored: 1, retry: [] })
  assert.deepEqual(JSON.parse(undo.mock.calls[0].arguments[1].body), {
    digests: ['重加', '本次'], undo_tokens: { 重加: '凭据重加', 本次: '凭据本次' },
  })
  assert.deepEqual(readDraft('重加'), after)
  assert.deepEqual(readDraft('缺失'), after)
  assert.equal(readDraft('本次'), null)
})

const jpg = name => new File([Uint8Array.of(255, 216, 255)], name)
const manifestFile = labels => new File([JSON.stringify(labels)], 'manifest.json')

async function openUpload(t, load, files) {
  const { startUpload, openUploads } = await load('admin/features/pictures/uploads.ts')
  startUpload({ files, folders: 0 })
  const [upload] = openUploads.get()
  const count = files.filter(file => file.name !== 'manifest.json').length
  await t.waitFor(() => assert.equal(upload.state.get().rows.filter(row => row.state === 'ready').length, count))
  return upload
}

test('上传只改标签或合集时保留缺省名称，显式清空和已有草稿优先', async t => {
  const { load, labelsFor, replaceDraft, storage } = await review(t)
  const names = ['标签', '合集', '清空', '清单留空', '清单名称', '早期草稿', '旧名称', '旧留空']
  const manifest = { '清单留空.jpg': { name: null }, '清单名称.jpg': { name: '清单名' },
    '旧名称.jpg': { name: null }, '旧留空.jpg': { name: '清单名' } }
  const old = { tag: [], series: null }
  replaceDraft('早期草稿.jpg', old)
  replaceDraft('清单名称.jpg', old)
  replaceDraft('旧名称.jpg', { ...old, name: '手写名' })
  replaceDraft('旧留空.jpg', { ...old, name: null })
  const upload = await openUpload(t, load, [...names.map(name => jpg(name + '.jpg')), manifestFile(manifest)])
  const key = name => upload.state.get().rows.find(row => row.file.name === name + '.jpg').key
  upload.edit(key('清空'), { name: '写过' })
  upload.edit(key('清空'), { name: '' })
  for (const name of names) upload.edit(key(name), name === '合集' ? { series: '新合集' } : { tags: '手写标签' })
  const entry = name => ({ ...waiting, name: name + '.jpg', digest: name + '.jpg' })
  for (const name of ['标签', '合集', '早期草稿']) {
    const saved = JSON.parse(storage.getItem('naiwa:v1:' + entry(name).digest))
    assert.equal(Object.hasOwn(saved, 'name'), false)
    assert.equal(labelsFor(entry(name)).name, name)
    assert.equal(labelsFor({ ...entry(name), suggestion: { name: '模型名' } }).name, '模型名')
  }
  assert.deepEqual(labelsFor(entry('标签')).tag, ['手写标签'])
  assert.equal(labelsFor(entry('合集')).series, '新合集')
  assert.deepEqual(names.map(name => labelsFor(entry(name)).name),
    ['标签', '合集', null, null, '清单名', '早期草稿', '手写名', null])
})

test('上传检查断线后先编辑标签，重试检查时保留旧草稿名称和合集', async t => {
  const { load, api, replaceDraft, readDraft } = await review(t)
  const { NoConnection } = await load('admin/data/api.ts')
  api.inspect.mock.mockImplementationOnce(async () => { throw new NoConnection() })
  t.mock.method(api, 'addToInbox', async file => ({ digest: file.name, added: true, state: 'waiting' }))
  replaceDraft('a.jpg', { name: '旧名称', tag: [], series: '旧合集' })
  const upload = await openUpload(t, load, [jpg('a.jpg')])
  upload.edit(upload.state.get().rows[0].key, { tags: '新标签' })
  assert.equal((await upload.send()).failed, 0)
  assert.deepEqual(readDraft('a.jpg'), { name: '旧名称', tag: ['新标签'], series: '旧合集' })
})

test('上传两张清单图，第二张断线重试后可撤销整批，文件占用时仅重试未移除项', async t => {
  const { load, api, readStoredDraft } = await review(t)
  const { NoConnection } = await load('admin/data/api.ts')
  const { inboxChanges } = await load('admin/data/status.ts')
  const { reportUpload } = await load('admin/features/pictures/uploads.ts')
  const { message } = await load('admin/messages.ts')
  window.setTimeout = () => 0
  t.mock.method(api, 'status', async () => ({ waiting: 0 }))
  const operations = []
  t.mock.method(api, 'addToInbox', async ({ name }, operation) => {
    operations.push(operation)
    if (operations.length === 2) throw new NoConnection('网络中断')
    return { digest: name, added: true, state: 'waiting', undo_token: '凭据' + name }
  })
  const manifest = { 'a.jpg': { name: null }, 'b.jpg': { tag: ['微笑'] } }
  const upload = await openUpload(t, load, [jpg('a.jpg'), jpg('b.jpg'), manifestFile(manifest)])
  const first = await upload.send()
  assert.ok(first.lost)
  assert.deepEqual(first.uploaded.map(row => row.digest), ['a.jpg'])
  reportUpload(first)
  await t.waitFor(() => assert.match(message.get()?.text, /网络中断/))
  assert.equal(inboxChanges.get(), 1)
  const retry = await upload.send()
  assert.deepEqual(retry.uploaded.map(row => row.digest), ['a.jpg', 'b.jpg'])
  assert.equal(operations.length, 3)
  assert.equal(operations[1], operations[2])
  const undo = t.mock.method(api, 'undoAdd', async () => ({ removed: ['b.jpg'] }))
  undo.mock.mockImplementationOnce(async () => ({ removed: ['a.jpg'], retry: ['b.jpg'] }))
  reportUpload(retry)
  await t.waitFor(() => assert.equal(message.get()?.buttons[0]?.label, '撤销'))
  assert.equal(inboxChanges.get(), 2)
  await message.get().buttons[0].action()
  assert.equal(inboxChanges.get(), 3)
  assert.deepEqual([...undo.mock.calls[0].arguments[0]], [['a.jpg', '凭据a.jpg'], ['b.jpg', '凭据b.jpg']])
  assert.equal(readStoredDraft('a.jpg'), null)
  assert.deepEqual(readStoredDraft('b.jpg').tag, ['微笑'])
  assert.equal(message.get().buttons[0].label, '再试一次')
  await message.get().buttons[0].action()
  assert.equal(inboxChanges.get(), 4)
  assert.deepEqual([...undo.mock.calls[1].arguments[0]], [['b.jpg', '凭据b.jpg']])
  assert.equal(readStoredDraft('b.jpg'), null)
})

test('送审带上预检摘要，拒收时回退清单，旧后台误收时提示并保留实际图片的撤销凭据', async t => {
  const { api, load, readStoredDraft } = await review(t)
  const { reportUpload } = await load('admin/features/pictures/uploads.ts')
  const { message } = await load('admin/messages.ts')
  window.setTimeout = () => 0
  t.mock.method(api, 'status', async () => ({ waiting: 1 }))
  const changed = 'c'.repeat(64)
  api.inspect.mock.mockImplementation(async file => ({ digest: file.name[0].repeat(64) }))
  const requests = []
  t.mock.method(globalThis, 'fetch', async (path, { body }) => {
    requests.push(new URLSearchParams(path.split('?')[1]).get('expected_digest'))
    if (body.name === 'a.jpg') return Response.json({ detail: '文件已改变' }, { status: 409 })
    return Response.json({ digest: changed, added: true, state: 'waiting', undo_token: '凭据' })
  })
  const manifest = { 'a.jpg': { name: null }, 'b.jpg': { name: '原名称' } }
  const upload = await openUpload(t, load, [jpg('a.jpg'), jpg('b.jpg'), manifestFile(manifest)])
  const result = await upload.send()
  assert.deepEqual(requests, ['a'.repeat(64), 'b'.repeat(64)])
  assert.equal(result.failed, 1)
  assert.match(upload.state.get().rows[0].problem, /文件已改变/)
  for (const digest of [...requests, changed]) assert.equal(readStoredDraft(digest), null)
  assert.equal(result.uploaded[0].digest, changed)
  assert.equal(result.uploaded[0].draft, undefined)
  reportUpload(result)
  await t.waitFor(() => assert.match(message.get()?.text, /b.jpg.*改变/))
  assert.equal(message.get().buttons[0].label, '撤销')
  const undo = t.mock.method(api, 'undoAdd', async () => ({ removed: [changed] }))
  await message.get().buttons[0].action()
  assert.deepEqual([...undo.mock.calls[0].arguments[0]], [[changed, '凭据']])
})

test('审核页已有手写草稿时，清单重试仍核对预检摘要并保留旧后台误收的凭据', async t => {
  const { load, api, prepareBatch, addToInbox, describeBatch, replaceDraft, readDraft } = await review(t)
  const { NoConnection } = await load('admin/data/api.ts')
  const expected = 'a'.repeat(64)
  api.inspect.mock.mockImplementation(async () => ({ digest: expected }))
  const draft = { name: '手写', tag: [], series: null }
  replaceDraft(expected, draft)
  const send = t.mock.method(api, 'addToInbox', async () =>
    ({ digest: 'b'.repeat(64), added: true, state: 'waiting', undo_token: '凭据' }))
  send.mock.mockImplementationOnce(async () => { throw new NoConnection() })
  const files = [jpg('a.jpg'), manifestFile({ 'a.jpg': { name: null } })]
  const batch = await prepareBatch({ files, folders: 0 })
  await assert.rejects(addToInbox(batch), NoConnection)
  await addToInbox(batch)
  assert.deepEqual(send.mock.calls.map(call => call.arguments[2]), [expected, expected])
  assert.deepEqual(readDraft(expected), draft)
  assert.equal(batch.pictures[0].undo_token, '凭据')
  assert.match(describeBatch(batch), /a.jpg.*改变/)
})

test('批量保存会跳过另一窗口已通过、已退回或移走的图片', async t => {
  const selected = [waiting, suggested, { ...waiting, digest: 'gone' }, { ...waiting, digest: 'left' }]
  const { applyLabels, readDraft } = await review(t, [
    { ...waiting, state: 'accepted' }, { ...suggested, state: 'rejected' }, selected[3],
  ])
  const result = await applyLabels(selected, ['大笑'])
  assert.equal(result.changed, 1)
  assert.equal(result.skipped, 3)
  for (const { digest } of selected.slice(0, 3)) assert.equal(readDraft(digest), null)
  assert.deepEqual(readDraft('left').tag, ['大笑'])
})

test('无法核对待审队列时不写草稿', async t => {
  const { api, applyLabels, readDraft } = await review(t)
  api.inbox.mock.mockImplementation(async () => { throw new Error('读不到队列') })
  await assert.rejects(async () => applyLabels([waiting], ['大笑']), /读不到队列/)
  assert.equal(readDraft(waiting.digest), null)
})

test('待审名称去扩展名，保留中间的点和 Unicode 字符，已有名称和手动清空都优先', async t => {
  const { reviewName, labelsFor, keepDraft, storage } = await review(t)
  assert.equal(labelsFor(waiting).name, '不发奶龙从我做起')
  assert.equal(reviewName('我.在.笑.JPEG'), '我.在.笑')
  assert.equal(reviewName('蛙'.repeat(39) + '🐸图.PNG'), '蛙'.repeat(39) + '🐸')
  storage.setItem('naiwa:v1:one', JSON.stringify({ tag: ['大笑'], series: null }))
  assert.equal(labelsFor(waiting).name, '不发奶龙从我做起')
  for (const name of ['自己起的名字', null]) {
    keepDraft('one', { name, tag: [], series: null })
    assert.equal(labelsFor(waiting).name, name)
  }
})

test('只改待审草稿，逐轮追加去重，不选合集时保留已有合集和模型建议', async t => {
  const { applyLabels, labelsFor, replaceDraft, readDraft } = await review(t)
  t.mock.method(globalThis, 'fetch', () => assert.fail('核对队列之外不应发送请求'))
  replaceDraft('one', { name: '手写名称', tag: ['经典'], series: '康神' })
  const others = ['accepted', 'rejected'].map(state => ({ ...waiting, digest: state, state }))
  const batch = [waiting, suggested, ...others]
  assert.equal((await applyLabels(batch, ['大笑', '经典', '大笑'])).changed, 2)
  assert.equal((await applyLabels(batch, ['经典'])).changed, 0)
  assert.deepEqual(labelsFor(waiting), { name: '手写名称', tag: ['经典', '大笑'], series: '康神' })
  assert.deepEqual(labelsFor(suggested), {
    name: '不发奶龙从我做起', tag: ['艺术', '大笑', '经典'], series: '世界名画',
  })
  assert.equal((await applyLabels([waiting], [], '神圣奶蛙')).changed, 1)
  assert.equal((await applyLabels([waiting], ['思考'])).changed, 1)
  assert.deepEqual(labelsFor(waiting), { name: '手写名称', tag: ['经典', '大笑', '思考'], series: '神圣奶蛙' })
  assert.equal(labelsFor(suggested).series, '世界名画')
  for (const entry of others) assert.equal(readDraft(entry.digest), null)
})

test('部分草稿保存失败时报告对应图片，其余草稿照常保存', async t => {
  const { applyLabels, storage, readDraft } = await review(t)
  const save = storage.setItem
  storage.setItem = (key, value) => {
    if (key.endsWith('one')) throw new Error('QuotaExceededError')
    save(key, value)
  }
  const result = await applyLabels([waiting, suggested], ['经典'])
  assert.equal(result.changed, 1)
  assert.deepEqual([...result.failed], ['one'])
  assert.equal(readDraft('one'), null)
  assert.deepEqual(readDraft('two').tag, ['艺术', '经典'])
})

test('四位序号只从默认名称中去掉，手写同名标题在批量保存后仍保留', async t => {
  const entry = { ...waiting, name: '0002 不发奶龙，从我做起.jpg', bytes: 8192 }
  const { reviewName, numberedSize, labelsFor, replaceDraft, applyLabels, readDraft, keepDraft } =
    await review(t, [entry])
  assert.equal(numberedSize(entry), '0002 · 8 KB')
  assert.equal(labelsFor(entry).name, '不发奶龙，从我做起')
  assert.equal(reviewName('1041  切换.狂暴模式.PNG'), '切换.狂暴模式')
  assert.equal(reviewName('0010　' + '图'.repeat(45) + '.jpeg'), '图'.repeat(40))
  for (const name of ['1234', '01 喝水', '2026年', '奶蛙 0002', 'IMG_0012']) {
    assert.equal(reviewName(name + '.jpg'), name)
    assert.equal(numberedSize({ ...entry, name: name + '.jpg' }), null)
  }

  const labels = { name: '0002 不发奶龙，从我做起', tag: ['经典'], series: '康神' }
  keepDraft(entry.digest, labels)
  assert.deepEqual(labelsFor(entry), labels)
  await applyLabels([entry], ['大笑'])
  assert.deepEqual(readDraft(entry.digest), { ...labels, tag: ['经典', '大笑'] })
  for (const name of ['0002 我自己写的标题', '自定义名称', null]) {
    replaceDraft(entry.digest, { ...labels, name })
    assert.equal(labelsFor(entry).name, name)
  }
})

test('待审状态、标签与合集叠加，进度按全部待审统计，排序稳定且不改变原队列', async t => {
  const { filterEntries, defaults, progress, replaceDraft } = await review(t)
  const entries = [
    { ...waiting, bytes: 80, width: 100, height: 50, imported_at: 1 },
    { ...suggested, bytes: 10, width: 300, height: 40, imported_at: 3, twin: 'one' },
    { ...waiting, digest: 'three', bytes: 40, similar: 5, imported_at: 2 },
  ]
  replaceDraft('one', { name: '修改过', tag: ['经典'], series: '世界名画' })
  const ids = (change, q) => filterEntries(entries, { ...defaults, ...change }, q).map(row => row.digest)
  assert.deepEqual(ids({ state: 'duplicate', series: '世界名画', tag: '艺术' }), ['two'])
  assert.deepEqual(ids({ state: 'tagged' }, '改过'), ['one'])
  assert.deepEqual(ids({ state: 'untagged' }), ['three'])
  assert.deepEqual(ids({ state: 'original' }), ['two', 'three'])
  assert.deepEqual(ids({ state: 'edited' }), ['one'])
  assert.deepEqual(ids({ order: 'high' }), ['two', 'one', 'three'])
  assert.deepEqual(ids({ order: 'low' }), ['one', 'two', 'three'])
  assert.deepEqual(ids({ order: 'large' }), ['one', 'three', 'two'])
  assert.deepEqual(ids({ order: 'newest' }), ['two', 'three', 'one'])
  assert.deepEqual(ids({ order: 'random', seed: 2 }), ids({ order: 'random', seed: 2 }))
  assert.deepEqual(ids({}), ['one', 'two', 'three'])
  const stats = progress(entries)
  assert.deepEqual([stats.tagged, stats.grouped, stats.duplicates], [2, 2, 2])
})

test('移除、替换、清除合集与撤销，跳过预览后或撤销前被修改的草稿', async t => {
  const { preview, savePlan, labelsFor, readDraft, replaceDraft } = await review(t)
  const rows = [waiting, suggested]
  const change = { mode: 'replace', tags: ['大笑'], series: null }
  const plan = preview(rows, change)
  replaceDraft('one', { name: '刚改', tag: [], series: null })
  const saved = await savePlan(plan)
  assert.deepEqual([...saved.failed], ['one'])
  assert.deepEqual(labelsFor(suggested).tag, ['大笑'])
  assert.equal(labelsFor(suggested).series, null)
  assert.equal(await saved.undo(), 1)
  assert.equal(readDraft('two'), null)
  assert.equal(labelsFor(suggested).series, '世界名画')
  const removal = await savePlan(preview(rows, { mode: 'remove', tags: ['艺术'] }))
  assert.deepEqual(labelsFor(suggested).tag, [])
  replaceDraft('two', { name: '新修改', series: null, tag: [] })
  assert.equal(await removal.undo(), 0)
  assert.equal(labelsFor(suggested).name, '新修改')
})

test('人工批量审核重新核对待审状态，部分失败只允许撤销已完成的操作', async t => {
  const { preview, decidePlan, api, replaceDraft, readDraft } = await review(t)
  const rows = [waiting, suggested]
  replaceDraft('one', { name: '笑', tag: ['大笑'], series: null })
  const rejected = t.mock.method(api, 'rejectWaiting', async entry => {
    if (entry.digest === 'two') throw new Error('已经处理')
    return { undo_token: 'first' }
  })
  const reopen = t.mock.method(api, 'undoRejection', async () => {})
  const rejection = await decidePlan(preview(rows), '重复了')
  assert.equal(rejected.mock.callCount(), 2)
  assert.deepEqual([...rejection.left], ['two'])
  assert.equal(await rejection.undo(), 1)
  assert.deepEqual(reopen.mock.calls[0].arguments, ['one', '重复了', 'first'])
  assert.equal(readDraft('one').name, '笑')
  api.inbox.mock.mockImplementation(async () => ({ pictures: [waiting, { ...suggested, state: 'rejected' }] }))
  const accept = t.mock.method(api, 'accept', async () => ({ status: 'imported', id: 53 }))
  const result = await decidePlan(preview(rows), null)
  assert.equal(accept.mock.callCount(), 1)
  assert.equal(accept.mock.calls[0].arguments[2], 'bulk')
  assert.equal(result.changed, 1)
  assert.equal(readDraft('one'), null)
  t.mock.method(api, 'pictures', async () => [{ ...waiting, id: 53, digest: 'changed' }])
  t.mock.method(api, 'takeDown', () => assert.fail('不能下架后来替换的图片'))
  assert.equal(await result.undo(), 0)
})

test('审核筛选和编辑共用完整词表，保留未用项、草稿与模型建议，同名只出现一次', async t => {
  const { reviewNames, progress, replaceDraft, filterEntries, defaults } = await review(t)
  const tags = Array.from({ length: 45 }, (_, i) => ({ name: '标签' + i, count: i }))
  const known = { tag: tags, series: [{ name: '馆藏', count: 0 }, { name: '世界名画', count: 8 }] }
  const rows = [waiting, suggested]
  replaceDraft('one', { name: null, tag: ['标签35', '只在草稿'], series: '草稿合集' })
  const stats = progress(rows)
  const result = reviewNames(known, stats)
  assert.deepEqual(result.tag.map(t => t.name), [...tags.map(t => t.name), ...stats.tag.filter(t => t !== '标签35')])
  assert.deepEqual(result.series.map(t => t.name), ['馆藏', '世界名画', '草稿合集'])
  assert.equal(result.tag.find(t => t.name === '标签35').count, 35)
  assert.equal(result.tag.filter(t => t.name === '标签35').length, 1)
  assert.equal(result.tag.filter(t => t.name === '艺术').length, 1)
  assert.equal(filterEntries(rows, { ...defaults, tag: '标签0' }).length, 0)
  assert.equal(filterEntries(rows, { ...defaults, series: '草稿合集' }).length, 1)
  assert.equal(reviewNames(known, progress([])).tag.length, 45)
  assert.equal(known.tag.length, 45)
})

test('网格改名保留已有标签和合集，可清空、搜索、撤销，且不改文件名', async t => {
  const { labelsFor, renamePlan, savePlan, defaults, filterEntries, applyLabels } = await review(t)
  const plan = text => renamePlan(suggested, labelsFor(suggested), text)
  assert.equal((await savePlan([plan('  新名字  ')])).changed, 1)
  assert.deepEqual(labelsFor(suggested), { name: '新名字', tag: ['艺术'], series: '世界名画' })
  assert.deepEqual(filterEntries([suggested], defaults, '新名字'), [suggested])
  assert.equal(suggested.name, '不发奶龙从我做起.jpg')
  const cleared = await savePlan([plan('  ')])
  assert.equal(labelsFor(suggested).name, null)
  assert.equal(await cleared.undo(), 1)
  assert.equal(labelsFor(suggested).name, '新名字')
  await savePlan([plan('')])
  await applyLabels([suggested], ['经典'])
  assert.deepEqual(labelsFor(suggested), { name: null, tag: ['艺术', '经典'], series: '世界名画' })
})

test('点击铅笔后其他窗口修改草稿、改文件名或移出队列均不覆盖', async t => {
  const entries = [waiting, suggested, { ...waiting, digest: 'gone' }]
  const { labelsFor, renamePlan, savePlan, replaceDraft, readDraft } = await review(t, entries)
  const plan = entries.map(entry => renamePlan(entry, labelsFor(entry), '输入中'))
  replaceDraft('one', { name: null, tag: ['其他窗口'], series: null })
  replaceDraft('two', plan[1].before)
  entries[1] = { ...suggested, name: '其他名称.jpg' }
  entries.pop()
  const result = await savePlan(plan)
  assert.deepEqual([...result.failed], ['one', 'two'])
  assert.equal(result.skipped, 1)
  assert.equal(result.changed, 0)
  assert.deepEqual(readDraft('one'), { name: null, tag: ['其他窗口'], series: null })
  assert.deepEqual(readDraft('two'), plan[1].before)
  assert.equal(readDraft('gone'), null)
})

test('云端建议仅作默认值，来源、旧清单、手写草稿和显式清空在批量预览与通过时保持一致', async t => {
  const suggestion = { answer: 'yes', name: '模型名称', series: '模型合集', tag: ['模型标签'], version: 'v1' }
  const row = digest => ({ ...waiting, digest, name: digest + '.jpg', suggestion })
  const rows = [row('普通'), { ...row('来源'), source_title: '来源名称' }, row('手写'), row('留空'), row('旧草稿')]
  const { api, preview, decidePlan, replaceDraft, labelsFor, isIn } = await review(t, rows)
  const draft = { name: '手写名称', series: '自选合集', tag: [] }
  const clear = { name: null, series: null, tag: [] }
  replaceDraft('手写', draft)
  replaceDraft('留空', clear)
  replaceDraft('旧草稿', { tag: ['保留'], series: null })
  const labels = { name: '模型名称', series: '模型合集', tag: ['模型标签'] }
  const expected = [labels, { ...labels, name: '来源名称' }, draft, clear,
    { name: '模型名称', series: null, tag: ['保留'] }]
  assert.deepEqual(rows.map(labelsFor), expected)
  assert.ok(rows.every(entry => !isIn('clear', entry)))
  const plan = preview(rows)
  assert.deepEqual(plan.map(({ before }) => before), expected)
  const accept = t.mock.method(api, 'accept', async entry => ({ status: 'imported', id: rows.indexOf(entry) }))
  assert.equal((await decidePlan(plan, null)).changed, rows.length)
  assert.deepEqual(accept.mock.calls.map(({ arguments: args }) => args[1]), expected)
})

test('云端建议迟到或在预览后变动，按人工预览的标注通过，明确清除的合集保持为空', async t => {
  const rows = [waiting, suggested]
  const { api, preview, savePlan, decidePlan, labelsFor } = await review(t, rows)
  await savePlan(preview([waiting], { mode: 'add', tags: [], series: null }))
  const before = preview(rows)
  const suggestion = { name: '模型名', series: '模型合集', tag: ['模型标签'], answer: 'yes', version: 'v1' }
  rows[0] = { ...waiting, suggestion }
  rows[1] = { ...suggested, suggestion }
  assert.equal(labelsFor(rows[0]).series, null)
  assert.equal(labelsFor(rows[1]).series, '模型合集')
  const accept = t.mock.method(api, 'accept', async entry => ({ status: 'imported', id: rows.indexOf(entry) }))
  assert.equal((await decidePlan(before, null)).changed, 2)
  assert.deepEqual(accept.mock.calls.map(({ arguments: args }) => args[1]), before.map(row => row.before))
})

test('图片页上传与审核页共用待审队列，未标注的接收模型建议，清单与手动清空不会被覆盖', async t => {
  const { load, labelsFor, readStoredDraft, takeBack } = await review(t)
  const { startUpload, openUploads } = await load('admin/features/pictures/uploads.ts')
  const manifest = { '清单.jpg': { name: null, tag: [], series: null }, '空标签.jpg': { tag: [] }, '空对象.jpg': {} }
  const names = ['清单.jpg', '空标签.jpg', '空对象.jpg', '手动.jpg', '普通.jpg']
  const files = names.map(name => new File([Uint8Array.of(255, 216, 255)], name))
  files.push(new File([JSON.stringify(manifest)], 'manifest.json'))
  const requests = []
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push(path)
    if (path === 'inbox/undo') return Response.json({ removed: JSON.parse(options.body).digests })
    const [endpoint, query] = path.split('?')
    const params = new URLSearchParams(query)
    assert.equal(endpoint, 'inbox')
    assert.equal(params.get('name'), options.body.name)
    assert.match(params.get('operation_id'), /^[A-Za-z0-9_-]{1,80}$/)
    assert.equal(options.method, 'POST')
    return Response.json({ digest: options.body.name, state: 'waiting', added: true, undo_token: 'undo' })
  })
  startUpload()
  const [upload] = openUploads.get()
  await upload.addFiles({ files, folders: 0 })
  await new Promise(resolve => setImmediate(resolve))
  const row = upload.state.get().rows.find(row => row.file.name === '手动.jpg')
  upload.edit(row.key, { name: '曾经写过' })
  upload.edit(row.key, { name: '' })
  const { uploaded, failed } = await upload.send()
  assert.equal(failed, 0)
  assert.equal(uploaded.length, names.length)
  assert.equal(requests.length, uploaded.length)
  const suggestion = { name: '模型名', tag: ['建议'], series: '模型合集', answer: 'yes', version: 'v1' }
  const labels = digest => labelsFor({ ...waiting, digest, name: digest, suggestion })
  for (const name of ['清单.jpg', '手动.jpg']) {
    assert.deepEqual(labels(name), { name: null, tag: [], series: null })
  }
  assert.deepEqual(labels('空标签.jpg').tag, [])
  for (const name of ['普通.jpg', '空对象.jpg']) {
    assert.equal(readStoredDraft(name), null)
    assert.deepEqual(labels(name), { name: '模型名', tag: ['建议'], series: '模型合集' })
  }
  const undo = await takeBack({ pictures: uploaded })
  assert.equal(undo.removed, 5)
  assert.equal(undo.restored, 2)
  assert.equal(readStoredDraft('手动.jpg').name, null)
})

test('网格输入期间模型返回，保留人工输入和明确清空，撤销后才显示建议', async t => {
  const rows = [waiting, { ...waiting, digest: 'empty', name: '0001.png' }]
  const { labelsFor, renamePlan, savePlan } = await review(t, rows)
  const names = ['编辑中', '']
  const plan = rows.map((row, i) => renamePlan(row, labelsFor(row), names[i]))
  rows.forEach((row, i) => {
    rows[i] = { ...row, suggestion: { name: '刚得到的建议', tag: ['笑'], series: '表情', answer: 'yes', version: '2' } }
  })
  const saved = await savePlan(plan)
  assert.equal(saved.changed, 2)
  assert.deepEqual(rows.map(row => labelsFor(row).name), ['编辑中', null])
  assert.equal(await saved.undo(), 2)
  assert.deepEqual(rows.map(row => labelsFor(row).name), ['刚得到的建议', '刚得到的建议'])
})

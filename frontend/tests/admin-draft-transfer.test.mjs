import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openPage } from './page.mjs'

const key = digest => 'naiwa:v1:' + digest
const ids = Array.from('abcdef0123456789', c => c.repeat(64))
const [a, b, c, d, e, f] = ids
const entry = (digest, state = 'waiting') => ({ digest, state, name: '0001 同名.图片.jpg' })
const record = (digest, labels) => ({ digest, tag: ['大笑'], series: null, ...labels })
const none = new Set()

async function setup(t) {
  const page = await openPage(t)
  const data = new Map()
  const storage = {
    get length() { return data.size },
    key: i => [...data.keys()][i],
    getItem: k => data.get(k) ?? null,
    setItem: (k, v) => data.set(k, v),
  }
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage })
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete globalThis.localStorage
  })
  return {
    ...await page.load('admin/data/draftTransfer.ts'),
    ...await page.load('admin/data/drafts.ts'),
    storage, data,
  }
}

test('导出所有有效草稿，不含其他浏览器数据，换浏览器和改名后仍能恢复', async t => {
  const { data, collectDrafts, draftFile, readDraftFile, previewDrafts, applyDrafts, readDraft, editedAt } = await setup(t)
  data.set('other', 'private')
  data.set(key(a), JSON.stringify({ tag: ['经典'], series: '名画' }))
  data.set(key(b), JSON.stringify({ tag: [], name: null, series: null, editedAt: 12345 }))
  data.set(key(c), JSON.stringify({ tag: ['捧腹'], name: '大笑 🐸', series: null }))
  data.set(key(d), '{')
  const { records, invalid, unmatched } = collectDrafts([entry(a)])
  assert.equal(records.length, 3)
  assert.deepEqual(invalid, [d])
  assert.equal(unmatched, 2)
  const file = draftFile(records)
  assert.doesNotMatch(await file.text(), /private/)
  assert.equal(data.get(key(d)), '{')
  data.clear()
  const incoming = await readDraftFile(file)
  const inbox = [{ ...entry(a), name: '已改名.jpg' }, entry(b), entry(c)]
  const preview = previewDrafts(incoming, inbox, none)
  assert.equal(data.size, 0)
  assert.deepEqual(applyDrafts(preview.additions, inbox, none), { saved: 3, failed: [] })
  assert.equal(readDraft(a, '已改名').name, '已改名')
  assert.equal(editedAt(a), 0)
  assert.equal(readDraft(b, '默认名').name, null)
  assert.equal(editedAt(b), 12345)
  assert.equal(readDraft(c).name, '大笑 🐸')
  assert.deepEqual(collectDrafts(inbox).records, records)
  assert.equal(previewDrafts(incoming, inbox, none).same.length, 3)
})

test('按摘要预览，已处理、未匹配、正在通过、损坏项都不写入，冲突须明确选择', async t => {
  const { data, previewDrafts, applyDrafts, collectDrafts } = await setup(t)
  data.set(key(a), JSON.stringify({ name: null, tag: ['大笑'], series: null }))
  data.set(key(b), JSON.stringify({ tag: ['大笑'], series: null, editedAt: 10 }))
  data.set(key(c), '{"tag":9}')
  const entries = [entry(a), entry(b), entry(c), entry(d, 'accepted'), entry(e, 'rejected'), entry(f), entry(ids[6])]
  const before = new Map(data)
  const plan = previewDrafts(ids.slice(0, 8).map(id => record(id)), entries, new Set([f]))
  assert.deepEqual(data, before)
  assert.deepEqual(plan.additions.map(row => row.incoming.digest), [ids[6]])
  assert.equal(plan.conflicts[0].local.name, null)
  assert.equal(plan.conflicts[0].incoming.name, undefined)
  assert.equal(plan.same.length, 1)
  assert.equal(plan.invalid.length, 1)
  assert.equal(plan.decided.length, 3)
  assert.deepEqual(plan.missing, [ids[7]])
  assert.equal(applyDrafts(plan.additions, entries, none).saved, 1)
  assert.equal(data.get(key(a)), before.get(key(a)))
  assert.equal(applyDrafts(plan.conflicts, entries, none).saved, 1)
  assert.deepEqual(collectDrafts(entries).records[0], record(a))
})

test('确认前重新核对状态和原值，跨窗口编辑、移出队列和空间不足不会误报成功', async t => {
  const { data, storage, previewDrafts, applyDrafts, onDraftElsewhere } = await setup(t)
  const rows = [a, b, c, d, e, f].map(id => record(id))
  const entries = rows.map(({ digest }) => entry(digest))
  const updates = []
  onDraftElsewhere(id => updates.push(id))
  data.set(key(a), '{"tag":[],"series":null}')
  const plan = previewDrafts(rows, entries, none)
  data.set(key(a), 'changed')
  data.set(key(b), 'new')
  const fresh = [entry(a), entry(b), entry(c, 'accepted'), entry(e), entry(f)]
  storage.setItem = (k, v) => {
    if (k === key(e)) throw new Error('quota')
    data.set(k, v)
  }
  const result = applyDrafts([...plan.additions, ...plan.conflicts], fresh, none)
  assert.equal(result.saved, 1)
  assert.equal(result.failed.length, 5)
  assert.deepEqual(updates, [f])
  assert.equal(data.get(key(a)), 'changed')
  assert.equal(data.get(key(b)), 'new')
  assert.equal(data.size, 3)
  const retry = previewDrafts(rows, fresh, none)
  assert.deepEqual(retry.additions.map(row => row.incoming.digest), [e])
  assert.equal(retry.same.length, 1)
})

test('格式、版本、文件大小、编码和条数限制在写入前检查', async t => {
  const { data, draftFile, readDraftFile } = await setup(t)
  const input = value => new File([value], '草稿.json')
  const valid = JSON.parse(await draftFile([]).text())
  await assert.rejects(readDraftFile(input('{}')), /审核/)
  await assert.rejects(readDraftFile(input('{')), /UTF-8/)
  await assert.rejects(readDraftFile(input(Uint8Array.of(255))), /UTF-8/)
  await assert.rejects(readDraftFile(input(JSON.stringify({ ...valid, version: 2 }))), /版本/)
  await assert.rejects(readDraftFile({ size: 16 * 1024 * 1024 + 1 }), /16 MB/)
  await assert.rejects(readDraftFile(input(JSON.stringify({ ...valid, records: Array(50001).fill(null) }))), /50,000/)
  assert.equal(data.size, 0)
})

test('拒绝重复摘要的所有副本和无效字段，不能把浏览器读取失败当作空草稿', async t => {
  const { storage, collectDrafts, previewDrafts } = await setup(t)
  const rows = [
    record(a), record(a, { name: '冲突' }), record(b, { name: '蛙'.repeat(41) }),
    record(c, { tag: [1] }), record(d, { series: '' }), record(e, { editedAt: -1 }),
    record(f, { extra: true }), null, record('bad'),
  ]
  const plan = previewDrafts(rows, ids.map(id => entry(id)), none)
  assert.equal(plan.invalid.length, rows.length)
  assert.equal(plan.additions.length, 0)
  Object.defineProperty(storage, 'length', { get() { throw new Error('denied') } })
  assert.throws(() => collectDrafts([]), /权限/)
  assert.throws(() => previewDrafts([], [], none), /权限/)
})

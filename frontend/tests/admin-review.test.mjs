import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openPage } from './page.mjs'

async function review(t, pictures = [waiting, suggested]) {
  const page = await openPage(t)
  globalThis.document = { createElement: () => ({}), querySelectorAll: () => [] }
  t.after(() => { delete globalThis.document })
  window.setTimeout = setTimeout
  window.clearTimeout = clearTimeout
  const { api } = await page.load('admin/data/api.ts')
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
    ...await page.load('admin/features/review/batch.ts'),
    ...await page.load('admin/features/review/opinion.ts'),
    ...await page.load('admin/data/drafts.ts'),
    ...await page.load('admin/features/review/intake.ts'),
    api,
    storage,
  }
}

const waiting = { digest: 'one', name: '不发奶龙从我做起.jpg', state: 'waiting' }
const suggested = { ...waiting, digest: 'two', model: { tag: ['艺术'], series: '世界名画' } }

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
  t.mock.method(api, 'addToInbox', async file => ({ digest: file.name, state: 'waiting', added: true }))
  t.mock.method(api, 'undoAdd', async removed => ({ removed }))
  await addToInbox(batch)
  assert.deepEqual(files.map(({ name }) => labelsFor({ ...waiting, name, digest: name }).name),
    [null, '0002 春天', '大笑'])
  await takeBack(batch)
  for (const { name } of files) assert.equal(readDraft(name), null)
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
  const { reviewName, labelsFor, keepDraft, suggestionFor, storage } = await review(t)
  assert.equal(labelsFor(waiting).name, '不发奶龙从我做起')
  assert.equal(reviewName('我.在.笑.JPEG'), '我.在.笑')
  assert.equal(reviewName('蛙'.repeat(39) + '🐸图.PNG'), '蛙'.repeat(39) + '🐸')
  storage.setItem('naiwa:v1:one', JSON.stringify({ tag: ['大笑'], series: null }))
  assert.equal(labelsFor(waiting).name, '不发奶龙从我做起')
  for (const name of ['自己起的名字', null]) {
    keepDraft('one', { name, tag: [], series: null }, suggestionFor(waiting))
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
  const { reviewName, numberedSize, labelsFor, replaceDraft, applyLabels, readDraft, keepDraft, suggestionFor } =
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
  keepDraft(entry.digest, labels, suggestionFor(entry))
  assert.deepEqual(labelsFor(entry), labels)
  await applyLabels([entry], ['大笑'])
  assert.deepEqual(readDraft(entry.digest), { ...labels, tag: ['经典', '大笑'] })
  for (const name of ['0002 我自己写的标题', '自定义名称', null]) {
    replaceDraft(entry.digest, { ...labels, name })
    assert.equal(labelsFor(entry).name, name)
  }
})

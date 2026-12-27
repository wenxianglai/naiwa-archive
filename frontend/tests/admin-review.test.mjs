import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openPage } from './page.mjs'

async function review(t) {
  const page = await openPage(t)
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
    storage,
  }
}

const waiting = { digest: 'one', name: '不发奶龙从我做起.jpg', state: 'waiting' }
const suggested = { ...waiting, digest: 'two', model: { tag: ['艺术'], series: '世界名画' } }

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
  t.mock.method(globalThis, 'fetch', () => assert.fail('保存草稿不应发送请求'))
  replaceDraft('one', { name: '手写名称', tag: ['经典'], series: '康神' })
  const others = ['accepted', 'rejected'].map(state => ({ ...waiting, digest: state, state }))
  const batch = [waiting, suggested, ...others]
  assert.equal(applyLabels(batch, ['大笑', '经典', '大笑']).changed, 2)
  assert.equal(applyLabels(batch, ['经典']).changed, 0)
  assert.deepEqual(labelsFor(waiting), { name: '手写名称', tag: ['经典', '大笑'], series: '康神' })
  assert.deepEqual(labelsFor(suggested), {
    name: '不发奶龙从我做起', tag: ['艺术', '大笑', '经典'], series: '世界名画',
  })
  assert.equal(applyLabels([waiting], [], '神圣奶蛙').changed, 1)
  assert.equal(applyLabels([waiting], ['思考']).changed, 1)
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
  const result = applyLabels([waiting, suggested], ['经典'])
  assert.equal(result.changed, 1)
  assert.deepEqual([...result.failed], ['one'])
  assert.equal(readDraft('one'), null)
  assert.deepEqual(readDraft('two').tag, ['艺术', '经典'])
})

test('待审文件的四位序号移到大小旁，旧默认草稿保留标签和合集，修改过的名称不变', async t => {
  const { reviewName, numberedSize, labelsFor, replaceDraft, applyLabels, readDraft } = await review(t)
  const entry = { ...waiting, name: '0002 不发奶龙，从我做起.jpg', bytes: 8192 }
  assert.equal(numberedSize(entry), '0002 · 8 KB')
  assert.equal(labelsFor(entry).name, '不发奶龙，从我做起')
  assert.equal(reviewName('1041  切换.狂暴模式.PNG'), '切换.狂暴模式')
  assert.equal(reviewName('0010　' + '图'.repeat(45) + '.jpeg'), '图'.repeat(40))
  for (const name of ['1234', '01 喝水', '2026年', '奶蛙 0002', 'IMG_0012']) {
    assert.equal(reviewName(name + '.jpg'), name)
    assert.equal(numberedSize({ ...entry, name: name + '.jpg' }), null)
  }

  const labels = { name: '0002 不发奶龙，从我做起', tag: ['经典'], series: '康神' }
  replaceDraft(entry.digest, labels)
  assert.deepEqual(labelsFor(entry), { ...labels, name: '不发奶龙，从我做起' })
  applyLabels([entry], ['大笑'])
  assert.equal(readDraft(entry.digest).name, '不发奶龙，从我做起')
  for (const name of ['0002 我自己写的标题', '自定义名称', null]) {
    replaceDraft(entry.digest, { ...labels, name })
    assert.equal(labelsFor(entry).name, name)
  }
})

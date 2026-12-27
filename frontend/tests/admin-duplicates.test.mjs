import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openPage } from './page.mjs'

async function record(t) {
  const page = await openPage(t)
  const { duplicates } = await page.load('admin/data/duplicates.ts')
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(options.headers['X-Naiwa-Admin'], '1')
    assert.equal(options.method, 'POST')
    calls.push([url, JSON.parse(options.body)])
    return Response.json({})
  })
  return { duplicates, calls }
}

const pair = { a: { id: 12 }, b: { id: 28 } }
const options = { target_id: 12, media_id: 28, metadata: { series: null, name: '大笑', tag: ['经典'] } }
const write = { revision: 'a'.repeat(64), operation_id: 'same-on-retry' }

test('手动选图的预览和提交保留相同选择，重试沿用原操作编号', async (t) => {
  const { duplicates, calls } = await record(t)
  await duplicates.preview(pair, options)
  await duplicates.commit(pair, options, write)
  await duplicates.commit(pair, options, write)
  assert.deepEqual(calls[0], ['merges/preview', { ids: [12, 28], ...options }])
  assert.deepEqual(calls[1], ['merges', { ...calls[0][1], ...write }])
  assert.deepEqual(calls[2], calls[1])
})

test('确认重复只提交复核决定，之后合并由后台按候选编号确定图片对', async (t) => {
  const { duplicates, calls } = await record(t)
  await duplicates.decide({ id: 3, revision: 'b'.repeat(32) }, 'confirm')
  assert.deepEqual(calls, [['duplicates/3/confirm', { revision: 'b'.repeat(32) }]])
  const confirmed = { ...pair, candidate: 3 }
  await duplicates.preview(confirmed, options)
  await duplicates.commit(confirmed, options, write)
  assert.deepEqual(calls[1], ['duplicates/3/merge/preview', options])
  assert.deepEqual(calls[2], ['duplicates/3/merge', { ...options, ...write }])
})

test('撤销需要单独预览，并沿用冲突处理选项', async (t) => {
  const { duplicates, calls } = await record(t)
  const resolve = { name: 'current', media: 'before' }
  await duplicates.previewUndo(4, resolve)
  await duplicates.undo(4, resolve, write)
  assert.deepEqual(calls, [
    ['merges/4/undo/preview', { resolve }],
    ['merges/4/undo', { resolve, ...write }],
  ])
})

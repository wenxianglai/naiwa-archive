import assert from 'node:assert/strict'
import { join } from 'node:path'
import { test } from 'node:test'
import { act, useState } from 'react'
import { createServer } from 'vite'
import { openPage } from './page.mjs'

async function gallery(t, mode, data) {
  const vite = await createServer({
    root: join(import.meta.dirname, '..'), mode, configFile: false, envFile: false,
    define: { 'import.meta.env.VITE_NAIWA_DATA': JSON.stringify(data) ?? 'undefined' },
    optimizeDeps: { noDiscovery: true },
    server: { middlewareMode: true, ws: false, watch: null },
  })
  t.after(() => vite.close())
  const { useExploreNeighbors } = await vite.ssrLoadModule('/src/data/exploreNeighbors.ts')
  const page = await openPage(t)
  return active => page.show(() => useExploreNeighbors(active, [{ id: 3 }], 40))
}

for (const [mode, data, enabled] of [
  ['demo', undefined, false],
  ['mock', undefined, false],
  ['demo', 'real', false],
  ['development', 'demo', false],
  ['development', 'mock', false],
  ['development', 'real', true],
  ['production', undefined, true],
]) {
  test(`探索页 --mode ${mode}，图库${data ?? '未指定'}，${enabled ? '读取' : '跳过'}当前图库的相似对`, async t => {
    const requests = []
    t.mock.method(globalThis, 'fetch', async url => {
      requests.push(url)
      return Response.json({ pairs: { 42: [7] }, total: 2, matched: 2 })
    })
    const show = await gallery(t, mode, data)
    const search = await show(false)
    assert.equal(search(), undefined)
    assert.deepEqual(requests, [])
    const current = await show(true)
    assert.deepEqual(requests, enabled ? ['/api/v1/explore-neighbors'] : [])
    assert.deepEqual(current()?.pairs, enabled ? new Map([[42, new Set([7])]]) : undefined)
  })
}

test('旧版后端没有接口时仍可浏览，换图库后不复用旧编号', async t => {
  const replies = [new Response(null, { status: 404 }),
    Response.json({ pairs: { 8: [2] }, total: 3, matched: 2 }),
    Response.json({ pairs: {}, total: 3, matched: 3 })]
  t.mock.method(globalThis, 'fetch', async () => replies.shift())
  const show = await gallery(t, 'production')
  assert.equal((await show(true))()?.pairs.size, 0)
  assert.deepEqual((await show(true))()?.pairs, new Map([[8, new Set([2])]]))
  assert.equal((await show(true))()?.pairs.size, 0)
  assert.equal(replies.length, 0)
})

test('上次离开前发出的请求不能替代这次进图库的请求', async t => {
  const first = Promise.withResolvers()
  let requests = 0
  t.mock.method(globalThis, 'fetch', async () => {
    if (++requests === 1) return first.promise
    return Response.json({ pairs: { 9: [5] }, total: 2, matched: 2 })
  })
  const show = await gallery(t, 'production')
  await show(true)
  await show(false)
  const current = await show(true)
  first.resolve(Response.json({ pairs: { 8: [1] }, total: 2, matched: 2 }))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(requests, 2)
  assert.deepEqual(current().pairs, new Map([[9, new Set([5])]]))
})

test('重建期间等首批就绪，网络失败保留已验证的图片，完成后停止请求', async t => {
  const show = await gallery(t, 'production')
  const replies = [
    new Response(null, { status: 503 }),
    Response.json({ pairs: {}, total: 3, matched: 0, ready_ids: [] }),
    Response.json({ pairs: { 2: [1] }, total: 3, matched: 2, ready_ids: [2, 1] }),
    new Response(null, { status: 503 }),
    Response.json({ pairs: { 3: [2] }, total: 3, matched: 3 }),
  ]
  const fetch = t.mock.method(globalThis, 'fetch', async () => replies.shift())
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const current = await show(true)
  assert.equal(current(), null)
  await act(async () => t.mock.timers.tick(3000))
  assert.deepEqual(current().ready, new Set())
  await act(async () => t.mock.timers.tick(750))
  const provisional = current()
  assert.deepEqual(provisional.ready, new Set([2, 1]))
  assert.deepEqual(provisional.pairs, new Map([[2, new Set([1])]]))
  await act(async () => t.mock.timers.tick(750))
  assert.equal(current(), provisional)
  await act(async () => t.mock.timers.tick(3000))
  assert.deepEqual(current().pairs, new Map([[3, new Set([2])]]))
  assert.equal(current().ready, undefined)
  await act(async () => t.mock.timers.tick(30_000))
  assert.equal(fetch.mock.callCount(), 5)
})

test('首屏先显示已核实的连续图片，遇到缺失编号或翻页仍等完整分页', async t => {
  const page = await openPage(t)
  const { readyPages } = await page.load('data/exploreNeighbors.ts')
  const pictures = Array.from({ length: 80 }, (_, i) => ({ id: 100 - i }))
  const list = { pictures, source: { first: 40 }, status: 'ready', hasMore: false }
  for (const count of [6, 16, 40, 56, 80]) {
    const ready = new Set(pictures.slice(0, count).map(item => item.id))
    const shown = readyPages(list, ready)
    assert.deepEqual(shown.pictures, pictures.slice(0, count === 56 ? 40 : count))
    assert.equal(shown.hasMore, count < 80)
  }
  assert.equal(readyPages(list, new Set([100, 98])).pictures.length, 0)
})

test('从详情返回多页时按实际编号等待整页，不跳过缺失图片或提前拉平末页', async t => {
  const page = await openPage(t)
  const { readyPages } = await page.load('data/exploreNeighbors.ts')
  const pictures = [10, 8, 6, 5, 2].map(id => ({ id }))
  const list = { pictures, source: { first: 2 }, status: 'ready', hasMore: false }
  assert.equal(readyPages(list, new Set()).pictures.length, 0)
  const partial = readyPages(list, new Set([10, 8, 5, 2]))
  assert.deepEqual(partial.pictures, pictures.slice(0, 2))
  assert.ok(partial.hasMore)
  assert.equal(partial.status, 'loading')
  assert.equal(readyPages(list, new Set([10, 8, 6, 5])).pictures.length, 4)
  assert.equal(readyPages(list, new Set([10, 8, 6, 5, 2])), list)
  assert.equal(readyPages(list), list)
})

test('GIF 无需索引，首批可先显示开头的 GIF，后续按混合列表的分页边界追加', async t => {
  const page = await openPage(t)
  const { readyPages } = await page.load('data/exploreNeighbors.ts')
  const pictures = [6, 5, 4, 3, 2, 1].map(id => ({
    id, record: id % 2 ? {} : { media_type: 'gif', animated: id !== 4 },
  }))
  const list = { pictures, source: { first: 4 }, status: 'ready', hasMore: false }
  const shown = (...ids) => readyPages(list, new Set(ids)).pictures.map(item => item.id)
  assert.deepEqual(shown(), [6])
  assert.deepEqual(shown(5), [6, 5, 4])
  assert.deepEqual(shown(6, 5, 2), [6, 5, 4]) // 旧索引仍含已换成 GIF 的 6 和 2
  assert.deepEqual(shown(5, 3), [6, 5, 4, 3])
  assert.equal(readyPages(list, new Set([5, 3, 1])), list)
})

test('无需为了 GIF 持续轮询静态图索引', async t => {
  const page = await openPage(t)
  const { useExploreNeighbors } = await page.load('data/exploreNeighbors.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ pairs: {}, total: 4, matched: 1, ready_ids: [2] }))
  t.mock.timers.enable({ apis: ['setTimeout'] })
  await page.show(() => useExploreNeighbors(true, [{ id: 3, record: { media_type: 'gif' } }, { id: 2 }], 2))
  await act(async () => t.mock.timers.tick(9000))
  assert.equal(fetch.mock.callCount(), 1)
})

test('尚未翻到下一页时暂停下载相似表，翻页后继续', async t => {
  const page = await openPage(t)
  const { useExploreNeighbors } = await page.load('data/exploreNeighbors.ts')
  const fetch = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ pairs: {}, total: 3, matched: 2, ready_ids: [1, 2] }))
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const next = await page.show(() => {
    const [pictures, setPictures] = useState([{ id: 1 }, { id: 2 }])
    useExploreNeighbors(true, pictures, 2)
    return () => setPictures([...pictures, { id: 3 }])
  })
  await act(async () => t.mock.timers.tick(9000))
  assert.equal(fetch.mock.callCount(), 1)
  await act(async () => next()())
  await act(async () => t.mock.timers.tick(3000))
  assert.equal(fetch.mock.callCount(), 2)
})

test('离开探索页或进入空图库后不再轮询', async t => {
  const show = await gallery(t, 'production')
  let total = 3
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ pairs: {}, total, matched: 0 }))
  t.mock.timers.enable({ apis: ['setTimeout'] })
  await show(true)
  await show(false)
  await act(async () => t.mock.timers.tick(30_000))
  assert.equal(fetch.mock.callCount(), 1)
  total = 0
  await show(true)
  await act(async () => t.mock.timers.tick(30_000))
  assert.equal(fetch.mock.callCount(), 2)
})

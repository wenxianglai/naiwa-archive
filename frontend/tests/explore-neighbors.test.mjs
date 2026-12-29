import assert from 'node:assert/strict'
import { join } from 'node:path'
import { test } from 'node:test'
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
  return active => page.show(() => useExploreNeighbors(active))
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
    assert.deepEqual(current(), enabled ? new Map([[42, new Set([7])]]) : undefined)
  })
}

test('索引请求失败不阻塞浏览，重进探索页可恢复，换图库后不复用旧编号', async t => {
  const replies = [new Response(null, { status: 503 }),
    Response.json({ pairs: { 8: [2] }, total: 3, matched: 2 }),
    Response.json({ pairs: {}, total: 3, matched: 3 })]
  t.mock.method(globalThis, 'fetch', async () => replies.shift())
  const show = await gallery(t, 'production')
  assert.equal((await show(true))()?.size, 0)
  assert.deepEqual((await show(true))(), new Map([[8, new Set([2])]]))
  assert.equal((await show(true))()?.size, 0)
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
  assert.deepEqual(current(), new Map([[9, new Set([5])]]))
})

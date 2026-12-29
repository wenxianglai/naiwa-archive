import assert from 'node:assert/strict'
import { copyFile, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { test } from 'node:test'
import { createServer } from 'vite'
import { openPage } from './page.mjs'

for (const [mode, data, enabled] of [
  ['demo', undefined, false],
  ['mock', undefined, false],
  ['demo', 'real', false],
  ['development', 'demo', false],
  ['development', 'mock', false],
  ['development', 'real', true],
  ['production', undefined, true],
]) {
  test(`探索页 --mode ${mode}，图库${data ?? '未指定'}，${enabled ? '加载' : '跳过'}相似图编号表`, async t => {
    // 在临时目录里让 Vite 匹配编号表，避免读写本机的真实图库索引。
    const root = await mkdtemp(join(import.meta.dirname, 'neighbors-'))
    t.after(() => rm(root, { recursive: true }))
    for (const file of ['exploreNeighbors.ts', 'store.ts']) {
      await copyFile(join(import.meta.dirname, '../src/data', file), join(root, file))
    }
    await writeFile(join(root, 'explore-neighbors.generated.json'), '{"1":[2]}')
    const vite = await createServer({
      root, mode, configFile: false, envFile: false,
      define: { 'import.meta.env.VITE_NAIWA_DATA': JSON.stringify(data) ?? 'undefined' },
      optimizeDeps: { noDiscovery: true },
      server: { middlewareMode: true, ws: false, watch: null },
    })
    t.after(() => vite.close())
    // 预热模块缓存，让异步加载在页面的 act 内完成。
    await vite.ssrLoadModule('/explore-neighbors.generated.json')
    const { useExploreNeighbors } = await vite.ssrLoadModule('/exploreNeighbors.ts')
    const page = await openPage(t)
    const current = await page.show(() => useExploreNeighbors(true))
    assert.deepEqual(current(), enabled ? new Map([[1, new Set([2])]]) : undefined)
  })
}

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { act, createElement, useState } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { openPage } from './page.mjs'

const production = {
  website: 'https://naiwa-archive.com',
  environment: 'Production',
  checked_at: '2026-12-30T01:00:00Z',
  commit: '13d28372',
  running: true,
  writes: false,
  checks: [
    { name: '公开 API', state: 'ok', detail: '响应符合预期', ms: 100 },
    { name: '数据库', state: 'down', detail: '无法读取图库', ms: null },
    { name: '查重模型', state: 'skip', detail: '未配置', ms: null },
  ],
}

test('服务器页面读后台 Health Check，分别显示各项结果和正式域名', async t => {
  const page = await openPage(t)
  const { api } = await page.load('admin/data/api.ts')
  const { HealthPanel } = await page.load('admin/features/server/HealthPanel.tsx')
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, 'checks/health')
    assert.equal(options.headers['X-Naiwa-Admin'], '1')
    return Response.json(production)
  })
  const html = renderToStaticMarkup(createElement(HealthPanel, { health: await api.health() }))
  for (const text of ['Production', production.website, production.commit, '100 ms', '无法读取图库', '未配置']) {
    assert.ok(html.includes(text), text)
  }
  assert.doesNotMatch(html, /127\.0\.0\.1/)
})

test('正式环境只发访客 GET，未登录的接口允许 401', async t => {
  const page = await openPage(t)
  const { api } = await page.load('admin/data/api.ts')
  const { useCalls } = await page.load('admin/features/server/useCalls.ts')
  const { CALLS, stateOf } = await page.load('admin/features/server/calls.ts')
  const gate = Promise.withResolvers()
  const call = t.mock.method(api, 'call', async path => {
    await gate.promise
    return { code: path.startsWith('/me/') || path === '/me' ? 401 : 200, ms: 15 }
  })
  const account = t.mock.method(api, 'callWithAccount', async () => ({}))
  const read = await page.show(() => useCalls(production, { picture: 9, avatar: 2, sort: 'newest', size: 320 }))
  await act(async () => gate.resolve())
  assert.equal(call.mock.callCount(), CALLS.filter(c => c.method === 'GET').length)
  assert.equal(account.mock.callCount(), 0)
  assert.equal(read().round.status, 'complete')
  for (const c of CALLS) {
    assert.equal(stateOf(c, read().answers[c.id], false), c.method === 'GET' ? 'ok' : 'skip')
  }
})

test('中途断开只记录已测接口，不把整页标红', async t => {
  const page = await openPage(t)
  const { api } = await page.load('admin/data/api.ts')
  const { useCalls } = await page.load('admin/features/server/useCalls.ts')
  const gate = Promise.withResolvers()
  t.mock.method(api, 'call', async () => gate.promise)
  t.mock.method(api, 'website', async () => ({ ...production, running: false }))
  const read = await page.show(() => useCalls(production, { picture: 1, avatar: 2, sort: 'newest', size: 320 }))
  await act(async () => gate.resolve({ code: 0, ms: 5000 }))
  assert.equal(read().round.status, 'interrupted')
  assert.equal(read().isRunning, false)
  assert.deepEqual(Object.keys(read().answers), ['list'])
})

test('全部测试中断后只留下本轮已收到的回答，重试可以跑完', async t => {
  const page = await openPage(t)
  const { api } = await page.load('admin/data/api.ts')
  const { useCalls } = await page.load('admin/features/server/useCalls.ts')
  const { useOutcome } = await page.load('admin/features/server/algorithms.ts')
  const { tests } = await page.load('admin/features/server/calls.ts')
  globalThis.document = { querySelectorAll: () => [] }
  t.after(() => { delete globalThis.document })
  Object.assign(window, { clearTimeout })
  let round = 1
  const gate = Promise.withResolvers()
  t.mock.method(api, 'call', async path => {
    await gate.promise
    if (round === 2 && path.startsWith('/suggestions')) throw new Error('模拟检查中断')
    return { code: path.startsWith('/me/') || path === '/me' ? 401 : 200, ms: 10 * round }
  })
  const options = { picture: 1, avatar: 2, sort: 'newest', size: 320 }
  const read = await page.show(() => {
    const [website, setWebsite] = useState(production)
    const calls = useCalls(website, options)
    const outcome = useOutcome(async () => ({ checks: [], data: round }), calls.round)
    return { ...calls, outcome, history: tests.use().runs, retry: () => setWebsite({ ...website }) }
  })
  await act(async () => gate.resolve())
  assert.equal(read().answers.suggestions.ms, 10)
  assert.equal(read().outcome?.data, 1)

  round = 2
  await act(async () => read().retry())
  assert.deepEqual(Object.keys(read().answers), ['list'])
  assert.equal(read().answers.list.ms, 20)
  assert.equal(read().round.status, 'interrupted')
  assert.equal(read().outcome, null)
  assert.equal(read().history.suggestions.at(-1).ms, 10)

  round = 3
  await act(async () => read().retry())
  assert.equal(read().round.status, 'complete')
  assert.equal(read().answers.suggestions.ms, 30)
  assert.equal(read().outcome?.data, 3)

  await act(async () => assert.rejects(read().refresh(async () => { throw new Error('无法刷新系统状态') })))
  assert.equal(read().round.status, 'interrupted')
  assert.deepEqual(read().answers, {})
  assert.equal(read().outcome, null)
})

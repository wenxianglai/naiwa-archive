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
  assert.deepEqual(Object.keys(read().answers), ['list', 'exploreNeighbors'])
  assert.equal(read().answers.list.ms, 20)
  assert.equal(read().answers.exploreNeighbors.ms, 20)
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

test('算法复查只在本轮共享，上轮迟到的结果不会让本轮跳过复测', async t => {
  const page = await openPage(t)
  const { api } = await page.load('admin/data/api.ts')
  const { useCalls } = await page.load('admin/features/server/useCalls.ts')
  const { useWebsiteOutcome, stateOfChecks } = await page.load('admin/features/server/algorithms.ts')
  const start = Promise.withResolvers()
  const first = Promise.withResolvers()
  const second = Promise.withResolvers()
  t.mock.method(api, 'call', async path => {
    await start.promise
    return { code: path.startsWith('/me/') || path === '/me' ? 401 : 200, ms: 15 }
  })
  t.mock.method(api, 'pictures', async () => [])
  t.mock.method(api, 'names', async () => ({ tag: [], series: [] }))
  const check = t.mock.method(api, 'website', () => second.promise)
  check.mock.mockImplementationOnce(() => first.promise)
  const algorithm = t.mock.fn(async () => ({ checks: [{ state: 'down' }], data: null }))
  const read = await page.show(() => {
    const [website, refresh] = useState(production)
    const calls = useCalls(website, { picture: 1, avatar: null, sort: 'newest', size: 320 })
    const outcome = useWebsiteOutcome(algorithm, calls)
    const testAll = () => calls.refresh(async () => refresh({ ...production }))
    return { ...calls, testAll, state: stateOfChecks(outcome) }
  })
  await act(async () => start.resolve())
  assert.equal(check.mock.callCount(), 1)
  const previous = read()
  await act(() => read().testAll())
  await act(async () => first.resolve(production))
  const concurrent = read().lookAgain()
  await act(async () => second.resolve(production))
  assert.equal(read().isRunning, true)
  assert.equal(read().state, 'down')
  assert.equal(algorithm.mock.callCount(), 3)
  assert.equal(await concurrent, true)
  assert.equal(await previous.lookAgain(), false)
  assert.equal(check.mock.callCount(), 2)
})

test('单项测试迟到时，不覆盖新一轮的回答和耗时记录', async t => {
  const page = await openPage(t)
  const { api } = await page.load('admin/data/api.ts')
  const { useCalls } = await page.load('admin/features/server/useCalls.ts')
  const { CALLS, tests } = await page.load('admin/features/server/calls.ts')
  const start = Promise.withResolvers()
  const late = Promise.withResolvers()
  const call = t.mock.method(api, 'call', () => start.promise)
  const read = await page.show(() => {
    const [website, refresh] = useState(production)
    const calls = useCalls(website, { picture: 1, avatar: null, sort: 'newest', size: 320 })
    return { ...calls, history: tests.use().runs, retry: () => refresh({ ...production }) }
  })
  await act(async () => start.resolve({ code: 200, ms: 10 }))
  call.mock.mockImplementationOnce(() => late.promise)
  const previous = read().testOne(CALLS.find(call => call.id === 'list'))
  await act(async () => read().retry())
  await act(async () => late.resolve({ code: 200, ms: 900 }))
  assert.equal(await previous, false)
  assert.equal(read().answers.list.ms, 10)
  assert.equal(read().history.list.at(-1).ms, 10)
})

test('接口列表显示实测耗时，正式图库把写操作留在没测的列表里', async t => {
  const page = await openPage(t)
  const { CallTiles } = await page.load('admin/features/server/CallTiles.tsx')
  const { CALLS } = await page.load('admin/features/server/calls.ts')
  const list = CALLS.find(call => call.id === 'list')
  const run = { code: 200, ms: 612 }
  const render = writes => renderToStaticMarkup(createElement(CallTiles, {
    answers: { list: run }, waiting: [], writes, avatar: 1, chosen: list,
    runsOf: call => call === list ? [run] : [], onChoose() {},
  }))
  const [active, skipped] = render(false).split('</summary>')
  assert.match(active, /浏览和搜索，有点慢，612 ms/)
  assert.match(active, /最近 1 次/)
  assert.doesNotMatch(active, /提交评论/)
  assert.match(skipped, /提交评论/)
  const demo = render(true)
  assert.doesNotMatch(demo, /<summary>/)
  assert.match(demo, /提交评论/)
})

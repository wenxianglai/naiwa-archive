import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, createNaiwa } from '../naiwa.ts'

for (const stage of ['发出请求', '读取响应']) {
  test(`点赞卡在${stage}时会中止，退出和登录仍按顺序发送`, async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    const calls = []
    const stalled = Promise.withResolvers()
    let signal
    t.mock.method(globalThis, 'fetch', async (url, options) => {
      calls.push(url)
      if (calls.length === 1) {
        signal = options.signal
        if (stage === '发出请求') return stalled.promise
        return { ok: true, json: () => stalled.promise }
      }
      return Response.json({ ok: true })
    })
    const api = createNaiwa()
    const like = api.setLiked(1, true)
    const logout = api.logout()
    const login = api.login(2, 'test-only')
    await new Promise((resolve) => setImmediate(resolve))
    assert.deepEqual(calls, ['/api/v1/memes/1/like'])
    assert.equal(signal?.aborted, false)
    t.mock.timers.tick(15_000)
    await assert.rejects(like, (error) => error instanceof ApiError && error.code === 'TIMEOUT')
    assert.equal(signal.aborted, true)
    await Promise.all([logout, login])
    stalled.resolve(Response.json({ ok: true }))
    assert.deepEqual(calls, ['/api/v1/memes/1/like', '/api/v1/auth/logout', '/api/v1/auth/login'])
  })
}

test('限流时保留 Retry-After 的秒数', async (t) => {
  const api = createNaiwa()
  const headers = new Headers()
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ error: { code: 'RATE_LIMITED', message: '稍后再试' } }, { status: 429, headers }))
  for (const [value, seconds] of [['60', 60], ['0', 0], ['-1', undefined], ['', undefined]]) {
    headers.set('Retry-After', value)
    await assert.rejects(api.me(), { status: 429, code: 'RATE_LIMITED', retryAfter: seconds })
  }
})

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, createNaiwa } from '../naiwa.ts'

test('只为读取媒体信息的接口请求版本，显示地址采用传入记录自己的版本', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const revision = new Headers(options.headers).get('X-Naiwa-Media-Revision')
    calls.push([url, revision])
    return Response.json({})
  })
  const api = createNaiwa()
  await api.list({ media_type: 'gif' })
  await api.detail(7)
  await api.related(7)
  await api.categories()
  await api.liked()
  await api.exploreNeighbors()
  await api.me()
  await api.tags()
  await api.setLiked(7, true)
  assert.deepEqual(calls, [
    ['/api/v1/memes?media_type=gif', '1'], ['/api/v1/memes/7', '1'],
    ['/api/v1/memes/7/related', '1'], ['/api/v1/categories', '1'], ['/api/v1/me/likes', '1'],
    ['/api/v1/explore-neighbors', null], ['/api/v1/me', null], ['/api/v1/tags', null],
    ['/api/v1/memes/7/like', null],
  ])
  const item = { id: 7, media_revision: 'ab'.repeat(16) }
  const url = '/api/v1/memes/7/image?size='
  assert.equal(api.image(item), url + 'original&revision=' + item.media_revision)
  assert.equal(api.image(item, 320), url + '320&revision=' + item.media_revision)
  assert.equal(api.image(item, 'original', true), url + 'original&download=true&revision=' + item.media_revision)
  assert.equal(api.image(7, 'original', true), url + 'original&download=true')
  assert.equal(api.image({ id: 7 }, 'original', true), url + 'original&download=true')
  assert.equal(api.image({ id: 7 }, 640), url + '640')
  assert.equal(api.image(7), url + 'original')
})

test('旧版跨域服务可以关闭媒体版本请求头', async t => {
  const api = createNaiwa('http://127.0.0.1:8000/api/v1/', undefined, { mediaRevisions: false })
  const fetch = t.mock.method(globalThis, 'fetch', async (_, options) => {
    assert.equal(new Headers(options.headers).has('X-Naiwa-Media-Revision'), false)
    return Response.json({})
  })
  await Promise.all([api.list(), api.detail(1), api.related(1), api.categories(), api.liked()])
  assert.equal(fetch.mock.callCount(), 5)
  assert.equal(api.image({ id: 1 }), 'http://127.0.0.1:8000/api/v1/memes/1/image?size=original')
})

test('注册、登录和找回密码逐次验证，失败不发送，退出不带验证令牌', async (t) => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([url, new Headers(options.headers).get('X-Turnstile-Token')])
    return Response.json({ ok: true })
  })
  let attempts = 0
  const api = createNaiwa('/api/v1', async action => {
    if (++attempts === 1) throw new Error('验证未通过')
    return action + attempts
  })
  await assert.rejects(api.login(1, 'test'), /验证未通过/)
  await api.register({ login_name: 'test', password: 'test' })
  await api.login(1, 'test')
  await api.resetPassword(1, 'test', 'new')
  await api.logout()
  assert.deepEqual(calls, [
    ['/api/v1/auth/register', 'register2'],
    ['/api/v1/auth/login', 'login3'],
    ['/api/v1/auth/reset-password', 'reset-password4'],
    ['/api/v1/auth/logout', null],
  ])
})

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

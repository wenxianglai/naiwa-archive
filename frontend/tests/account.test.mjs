import assert from 'node:assert/strict'
import { test } from 'node:test'
import { act, useState } from 'react'
import detail from '../../docs/mock/detail.json' with { type: 'json' }
import me from '../../docs/mock/me.json' with { type: 'json' }
import { openPage } from './page.mjs'

const member = () => Response.json(me)
const guest = () => Response.json({ error: { code: 'AUTH_REQUIRED' } }, { status: 401 })

test('首次查询账号失败时结束等待，再次查询失败时保留已登录账号', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  t.mock.method(globalThis, 'fetch', async (url) => url.endsWith('/login')
    ? member() : Response.json({ error: { code: 'FAILED' } }, { status: 503 }))
  assert.equal(account.getAccount(), undefined)
  await account.checkAccount()
  assert.equal(account.getAccount(), null)
  await account.logIn(me.data.id, 'test-only')
  await account.checkAccount()
  assert.deepEqual(account.getAccount(), me.data)
})

test('只有明确允许时才能上传自定义头像，旧接口仍可选官方头像', async (t) => {
  const page = await openPage(t)
  const { useAvatarChoices } = await page.load('data/account.ts')
  const data = [{ id: 1, name: '小蛙' }]
  let response = { data }
  t.mock.method(globalThis, 'fetch', async () => Response.json(response))
  const choices = await page.show(() => useAvatarChoices(true))
  assert.equal(choices().allowCustomAvatar, false)
  assert.deepEqual(choices().avatars, data)
  for (const allowed of [true, false]) {
    response = { data, allow_custom_avatar: allowed }
    await act(() => choices().reload())
    assert.equal(choices().allowCustomAvatar, allowed)
    assert.deepEqual(choices().avatars, data)
  }
})

test('重开头像设置后，迟到的旧响应不能重新允许上传', async (t) => {
  const page = await openPage(t)
  const { useAvatarChoices } = await page.load('data/account.ts')
  const { api } = await page.load('data/api.ts')
  const old = Promise.withResolvers()
  const latest = Promise.withResolvers()
  const requests = [old, latest]
  api.avatars = () => requests.shift().promise
  const choices = await page.show(() => {
    const [open, setOpen] = useState(true)
    return { ...useAvatarChoices(open), setOpen }
  })
  await act(() => choices().setOpen(false))
  await act(() => choices().setOpen(true))
  assert.equal(choices().allowCustomAvatar, false)
  await act(async () => latest.resolve({ data: [], allow_custom_avatar: false }))
  await act(async () => old.resolve({ data: [], allow_custom_avatar: true }))
  assert.equal(choices().allowCustomAvatar, false)
})

test('登录后，旧账号查询和旧点赞列表的 401 都不能清空新账号', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { api } = await page.load('data/api.ts')
  const old = Promise.withResolvers()
  t.mock.method(globalThis, 'fetch', async (url) => url.endsWith('/login') ? member() : old.promise.then(guest))
  const check = account.checkAccount()
  const likes = account.asMember(api.liked())
  await account.logIn(me.data.id, 'test-only')
  old.resolve()
  await check
  await assert.rejects(likes, { code: 'AUTH_REQUIRED' })
  assert.deepEqual(account.getAccount(), me.data)
})

test('退出以后，旧账号查询的成功响应不能恢复登录', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const old = Promise.withResolvers()
  t.mock.method(globalThis, 'fetch', async (url) => url.endsWith('/me') ? old.promise : member())
  await account.logIn(me.data.id, 'test-only')
  const check = account.checkAccount()
  await account.logOut()
  old.resolve(member())
  await check
  assert.equal(account.getAccount(), null)
})

test('别的标签页换了账号，旧账号修改资料的响应不能覆盖当前账号', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const old = Promise.withResolvers()
  const next = { ...me.data, id: me.data.id + 1 }
  t.mock.method(globalThis, 'fetch', async (url, { method }) => {
    if (method === 'PATCH') return old.promise
    return url.endsWith('/login') ? member() : Response.json({ data: next })
  })
  await account.logIn(me.data.id, 'test-only')
  const saved = account.saveProfile({ username: '奶蛙' })
  await account.checkAccount()
  old.resolve(member())
  await assert.rejects(saved, { code: 'ACCOUNT_CHANGED' })
  assert.deepEqual(account.getAccount(), next)
})

test('点赞卡住期间换账号，不把排队的赞发给新账号', { timeout: 3000 }, async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { api } = await page.load('data/api.ts')
  const writes = []
  const next = { ...me.data, id: me.data.id + 1 }
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.endsWith('/login')) return member()
    if (url.endsWith('/me')) return Response.json({ data: next })
    writes.push(url)
    if (writes.length === 1) return new Promise(() => {})
    return Response.json({ data: { id: 3, liked: true, likes: 1 } })
  })
  await account.logIn(me.data.id, 'test-only')
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const first = account.asMember(api.setLiked(1, true))
  const second = account.asMember(api.setLiked(2, true))
  await account.checkAccount()
  const third = account.asMember(api.setLiked(3, true))
  t.mock.timers.tick(15_000)
  await assert.rejects(first, { code: 'TIMEOUT' })
  await assert.rejects(second, { code: 'ACCOUNT_CHANGED' })
  await third
  assert.deepEqual(writes, ['/api/v1/memes/1/like', '/api/v1/memes/3/like'])
})

test('切换账号尚未返回时排队的旧赞不能发给新账号', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { api } = await page.load('data/api.ts')
  const likes = []
  let user
  t.mock.method(globalThis, 'fetch', async (url, { body }) => {
    if (url.endsWith('/login')) user = JSON.parse(body).user_id
    else likes.push([user, url])
    return Response.json({ data: { ...me.data, id: user } })
  })
  await account.logIn(1, 'test-only')
  const login = account.logIn(2, 'test-only')
  const old = account.asMember(api.setLiked(1, true))
  await login
  await assert.rejects(old, { code: 'ACCOUNT_CHANGED' })
  await account.asMember(api.setLiked(2, true))
  assert.deepEqual(likes, [[2, '/api/v1/memes/2/like']])
})

test('写入超时后重新查询当前账号', { timeout: 3000 }, async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  t.mock.timers.enable({ apis: ['setTimeout'] })
  t.mock.method(globalThis, 'fetch', async (url) => url.endsWith('/me') ? member() : new Promise(() => {}))
  const login = account.logIn(me.data.id, 'test-only')
  await Promise.resolve()
  t.mock.timers.tick(15_000)
  await assert.rejects(login, { code: 'TIMEOUT' })
  await new Promise((resolve) => setImmediate(resolve))
  assert.deepEqual(account.getAccount(), me.data)
})

test('登录后补赞，详情返回前已经换账号就不再写入', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { likeAfterLogin } = await page.load('data/pictures.ts')
  const old = Promise.withResolvers()
  const writes = []
  t.mock.method(globalThis, 'fetch', async (url, { method, body }) => {
    if (method === 'GET') return old.promise
    writes.push(url)
    if (url.endsWith('/login')) return Response.json({ data: { ...me.data, id: JSON.parse(body).user_id } })
    return member()
  })
  await account.logIn(me.data.id, 'test-only')
  const like = likeAfterLogin(1)
  await account.logOut()
  await account.logIn(me.data.id + 1, 'test-only')
  old.resolve(Response.json({ ...detail, liked_ids: [] }))
  await like
  assert.deepEqual(writes, ['/api/v1/auth/login', '/api/v1/auth/logout', '/api/v1/auth/login'])
})

test('点赞失败后马上重试成功，旧计时器不能撤销新点赞', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { usePicture } = await page.load('data/pictures.ts')
  let tries = 0
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.endsWith('/me')) return member()
    if (!url.endsWith('/like')) return Response.json({ ...detail, liked_ids: [] })
    if (++tries === 1) return new Response(null, { status: 503 })
    return Response.json({ data: { id: 1, liked: true, likes: detail.data.likes + 1 } })
  })
  await account.checkAccount()
  const shown = await page.show(() => usePicture(1).picture)
  t.mock.timers.enable({ apis: ['setTimeout'] })
  window.setTimeout = setTimeout
  await act(() => shown().toggleLiked())
  assert.equal(shown().likeNote, '没有成功')
  await act(() => shown().toggleLiked())
  assert.equal(shown().liked, true)
  await act(() => t.mock.timers.tick(1600))
  assert.equal(shown().likeNote, null)
  assert.equal(shown().liked, true)
  assert.equal(shown().likes, detail.data.likes + 1)
})

test('上传自定义头像使用二进制请求并更新本地账号头像地址', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const seen = []
  t.mock.method(globalThis, 'fetch', async (url, init = {}) => {
    seen.push({ url, method: init.method ?? 'GET', contentType: init.headers?.['Content-Type'] })
    if (url.endsWith('/login')) return member()
    if (url.endsWith('/me/avatar')) {
      return Response.json({
        data: { ...me.data, avatar_id: null, custom_avatar: '0123456789abcdef0123456789abcdef' },
      })
    }
    return member()
  })
  await account.logIn(me.data.id, 'test-only')
  await account.uploadAvatar(new Uint8Array([1, 2, 3]))
  assert.equal(seen.at(-1).url, '/api/v1/me/avatar')
  assert.equal(seen.at(-1).method, 'PUT')
  assert.equal(seen.at(-1).contentType, 'application/octet-stream')
  assert.equal(account.getAccount().avatar_id, null)
  assert.equal(account.getAccount().custom_avatar, '0123456789abcdef0123456789abcdef')
  assert.equal(
    account.avatarOf(account.getAccount()),
    '/api/v1/me/avatar?v=0123456789abcdef0123456789abcdef',
  )
  assert.equal(account.avatarOf({ avatar_id: 2, custom_avatar: null }), '/api/v1/avatars/2/image')
  assert.equal(account.avatarOf({ avatar_id: null, custom_avatar: null }), '/images/avatar-empty.svg')
})

test('注册、修改和重置密码共用 6 到 128 个 Unicode 码点的限制，包含空格', async t => {
  const page = await openPage(t)
  const { checkNewPassword } = await page.load('features/auth/authValidation.ts')
  assert.ok(checkNewPassword('蛙'.repeat(5)))
  assert.equal(checkNewPassword(' 蛙蛙蛙蛙 '), '')
  assert.equal(checkNewPassword('🐸'.repeat(128)), '')
  assert.ok(checkNewPassword('🐸'.repeat(129)))
})

test('退出所有设备只发送当前会话，清空资料并取消排队的点赞', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { api } = await page.load('data/api.ts')
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url.endsWith('/login')) return member()
    calls.push([url, options.method, options.credentials, options.body])
    return Response.json({ ok: true })
  })
  await account.logIn(me.data.id, 'test-only')
  const logout = account.logOutAll()
  const pending = account.asMember(api.setLiked(1, true))
  await logout
  await assert.rejects(pending, { code: 'ACCOUNT_CHANGED' })
  assert.deepEqual(calls, [['/api/v1/me/logout-all', 'POST', 'include', undefined]])
  assert.equal(account.getAccount(), null)
})

test('拒绝常见密码时说明原因，找回另一账号不清空当前资料', async (t) => {
  const page = await openPage(t)
  const account = await page.load('data/account.ts')
  const { explain } = await page.load('data/api.ts')
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.endsWith('/login')) return member()
    if (url.endsWith('/reset-password')) return Response.json({ data: { ...me.data, id: me.data.id + 1 }, recovery_code: 'new' })
    return Response.json({ error: { code: 'WEAK_PASSWORD' } }, { status: 422 })
  })
  await account.logIn(me.data.id, 'test-only')
  await assert.rejects(account.changePassword('current', 'new'), error => /太常见/.test(explain(error)))
  await account.resetPassword(me.data.id + 1, 'code', 'new')
  assert.deepEqual(account.getAccount(), me.data)
})

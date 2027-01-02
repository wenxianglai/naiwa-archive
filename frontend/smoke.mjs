// Node 24+。仅用于本机 Phase 3.3.1 Mock。模拟浏览器自动保存和回传 Cookie。
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { createNaiwa, ApiError } from './naiwa.ts'
import { searchQuery } from './tests/search-query.ts'

const raw = globalThis.fetch
const port = Number(process.env.NAIWA_SMOKE_PORT ?? 8000)
const base = `http://127.0.0.1:${port}`
const spec = await (await raw(base + '/openapi.json')).json()
assert.match(spec.info.description, /本地 Mock/, '请先启动 Naiwa: API (Mock)，避免修改真实图库')
let cookie = ''
globalThis.fetch = async (url, init) => {
  const headers = new Headers(init?.headers)
  headers.set('Origin', 'http://127.0.0.1:5173')
  if (cookie && init?.credentials === 'include') headers.set('Cookie', cookie)
  const response = await raw(url, {...init, headers})
  assert.equal(response.headers.get('access-control-allow-credentials'), 'true')
  const token = response.headers.get('set-cookie')
  if (token) cookie = token.split(';')[0]
  return response
}
const client = createNaiwa(base + '/api/v1/')
assert.deepEqual(await client.exploreNeighbors(), { pairs: {}, matched: 0, total: 0 })
const detail = (await client.detail(1)).data
assert.equal(detail.name, '捧腹大笑的奶蛙')
assert.deepEqual([detail.width, detail.height], [900, 600])
assert.equal(detail.created_at, '2026-01-01T00:00:00Z')
assert.equal((await client.detail(2)).data.name, null)
assert.deepEqual((await client.list({q:'向日葵'})).data.map(row => row.id), [9])
assert.deepEqual((await client.list(searchQuery)).data.map(row => row.id), [3, 1, 17])
const query = {tag:['经典','艺术'], limit:1}
const first = await client.list(query)
assert.equal(first.data[0].id, 9)
assert.equal((await client.list({...query,cursor:first.next_cursor})).data[0].id, 4)
assert.deepEqual((await client.tags()).data[0], {name:'经典', count:9})
assert.deepEqual((await client.series()).data[0], {name:'画廊', count:5})
const categories = await client.categories()
assert.deepEqual(categories.tags[0], {name:'经典', count:9, covers:[3]})
assert.deepEqual(categories.series[0], {name:'画廊', count:5, covers:[4,9,21]})
assert.equal((await client.related(1)).data[0].id, 17)
await assert.rejects(client.detail(999), e => e instanceof ApiError && e.code === 'NOT_FOUND')
// The lifecycle test changes passwords and deletes its own disposable user.
const password = randomBytes(10).toString('base64url')
const next = randomBytes(10).toString('base64url')
await assert.rejects(client.liked(), e => e.status === 401 && e.code === 'AUTH_REQUIRED')
const avatars = await client.avatars()
assert.equal(typeof avatars.allow_custom_avatar, 'boolean')
const avatar_id = avatars.data[0].id
const username = 'Frog_' + randomBytes(6).toString('hex')
const registered = await client.register({username,login_name:username,password,avatar_id})
assert.equal(registered.data.login_name, username.toLowerCase())
const userID = registered.data.id
assert.equal((await client.me()).data.id, userID)
assert.equal(registered.data.display_name, `${username}#${userID}`)
const updated = await client.updateProfile({username:'新的名字'})
assert.equal(updated.data.username, '新的名字')
assert.equal(updated.data.login_name, registered.data.login_name)
assert.equal(updated.data.display_name, `新的名字#${userID}`)
assert.equal((await fetch(client.avatarImage(avatar_id))).headers.get('content-type'),'image/png')
const before = (await client.detail(23)).data.likes
try {
  const upload = await (await fetch(client.avatarImage(avatar_id))).blob()
  const pending = await client.submitPicture(upload)
  assert.equal(pending.status, 'pending')
  assert.equal(pending.meme_id, null)
  assert.equal((await client.submissions()).data[0].id, pending.id)
  assert.equal((await client.submissions(undefined, pending.id)).data[0].id, pending.id)
  await assert.rejects(client.submitPicture(upload), e => e.status === 409)
  const comment = await client.addComment(23, '这条评论等待审核')
  assert.equal(comment.status, 'pending')
  assert.equal(comment.author.id, userID)
  assert.equal((await client.comments(23)).data[0].text, comment.text)
  assert.equal((await client.comments(23, 'hot', 0, comment.id)).total, 1)
  assert.deepEqual(await client.notifications(), {user_id: userID, unread: 0, data: [], next_before: null})
  assert.equal((await client.notifications({include_likes: true, include_reviews: true, limit: 0})).unread, 0)
  for (const category of ['all', 'likes', 'comments', 'reviews']) {
    assert.deepEqual((await client.notifications({category, unread_only: true})).data, [])
    assert.equal((await client.readNotifications({through: 1, category})).ok, true)
  }
  assert.equal((await client.readNotifications({through: 1, include_likes: true, include_reviews: true})).ok, true)
  assert.equal((await client.readNotifications({through: 1})).ok, true)
  await assert.rejects(client.addComment(23, '不能回复待审评论', comment.id), e => e.status === 404)
  await assert.rejects(client.voteComment(comment.id, 'up'), e => e.status === 404)
  await client.deleteComment(comment.id)
  assert.equal((await client.comments(23)).total, 0)
  await Promise.all([client.setLiked(23,true), client.setLiked(24,true)])
  assert.equal((await client.setLiked(23,true)).data.likes, before + 1)
  assert.deepEqual((await client.liked()).liked_ids, [24,23])
  await assert.rejects(client.publicProfile(userID), e => e.status === 404)
  await client.updateProfile({profile_public: true, bio: '喜欢奶蛙'})
  assert.equal((await client.publicProfile(userID)).profile.likes, null)
  assert.deepEqual((await client.publicProfile(userID, {include_comments: true})).data, [])
  await client.updateProfile({likes_public: true})
  const page = await client.publicProfile(userID, {tab: 'like', limit: 1})
  assert.equal(page.profile.likes, 2)
  assert.equal(page.profile.bio, '喜欢奶蛙')
  assert.equal((await client.picturePeople(23)).likers[0].id, userID)
  assert.equal((await client.publicProfile(userID, {tab: 'like', cursor: page.next_cursor})).data.length, 1)
  await client.updateProfile({profile_public: false})
  assert.equal((await client.picturePeople(23)).likers.length, 0)
} finally {
  await client.setLiked(23,false)
  await client.setLiked(24,false)
}
assert.equal((await client.liked()).total, 0)
const image = await fetch(client.image(1, 'original', true))
assert.match(image.headers.get('content-disposition'), /^attachment/)
assert.equal(image.headers.get('content-type'), 'image/jpeg')
await client.logout()
await client.login(username, password)
await client.logoutAll()
await assert.rejects(client.me(), e => e.status === 401)
await client.login(userID, password)
const rotated = await client.renewRecoveryCode(password)
assert.notEqual(rotated.recovery_code, registered.recovery_code)
await client.resetPassword(username, rotated.recovery_code, next)
await assert.rejects(client.me(), e => e.status === 401)
await client.login(userID, next)
await client.changePassword(next, password)
await client.login(userID, password)
await client.deleteAccount(password)
await assert.rejects(client.me(), e => e.status === 401)
console.log('TypeScript client OK')

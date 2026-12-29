import assert from 'node:assert/strict'
import { test } from 'node:test'
import library from '../demo/library.json' with { type: 'json' }
import { openPage } from './page.mjs'

const { pictures } = library

test('普通模式不提供示例用户和评论', async (t) => {
  const page = await openPage(t)
  const { sampleProfiles, sampleComments } = await page.load('data/samples.ts')
  assert.deepEqual(sampleProfiles, [])
  assert.deepEqual(sampleComments, [])
})

test('每位示例作者和回复者的头像、昵称与主页一致，动态只引用图库中的图片', async (t) => {
  const page = await openPage(t, 'demo')
  const { sampleProfiles, sampleComments, profileActivity } = await page.load('data/samples.ts')
  const profiles = new Map(sampleProfiles.map(person => [person.handle, person]))
  assert.ok(sampleComments.length)
  assert.equal(profiles.size, sampleProfiles.length)
  for (const { author, sample } of sampleComments) {
    const person = profiles.get(sample.handle)
    assert.equal(person.name, author.display_name)
    assert.equal(person.face, sample.face)
    assert.ok(!sample.face.includes('undefined'))
  }
  for (const person of sampleProfiles) {
    const { feed, posts, likes } = profileActivity(person, pictures)
    assert.ok(feed.every((item, index) => !index || item.at <= feed[index - 1].at))
    for (const [kind, grid] of [['post', posts], ['like', likes]]) {
      const ids = person.feed.filter(row => row.kind === kind).flatMap(row => row.pictures)
      assert.deepEqual(grid.map(p => p.id), ids)
    }
  }
})

test('共用的示例回复只出现一次，优先回到来源图片，移走的图片不再展示', async (t) => {
  const page = await openPage(t, 'demo')
  const { sampleProfiles, profileActivity } = await page.load('data/samples.ts')
  const person = sampleProfiles.find(p => p.handle === 'yumi')
  const { feed, posts, likes } = profileActivity(person, pictures, 47)
  const replies = feed.filter(row => row.replyTo === '苹果很甜')
  assert.equal(replies.length, 1)
  assert.equal(replies[0].pictures[0].id, 47)
  assert.equal(posts.reduce((sum, p) => sum + p.likes, 0), 356)
  assert.equal(likes.length, 17)
  const remaining = profileActivity(person, pictures.filter(p => p.id === 4), 47)
  assert.equal(remaining.posts.length, 0)
  assert.equal(remaining.feed.find(row => row.replyTo).pictures[0].id, 4)
  assert.deepEqual(profileActivity(person, []), { feed: [], posts: [], likes: [] })
})

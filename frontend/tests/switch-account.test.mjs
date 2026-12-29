import assert from 'node:assert/strict'
import { test } from 'node:test'
import { act } from 'react'
import detail from '../../docs/mock/detail.json' with { type: 'json' }
import me from '../../docs/mock/me.json' with { type: 'json' }
import { openPage } from './page.mjs'

const A = 1
const B = 2

/** 图库里只有 1 号图片。点的赞马上算数，但是调用 answerLike 以后才有回音 */
function fakeServer(likedBefore) {
  const likedBy = new Set(likedBefore)
  const { promise: likeAnswered, resolve: answerLike } = Promise.withResolvers()
  const server = { user: A, answerLike }

  const picture = () => ({ ...detail.data, likes: likedBy.size })
  const likedIds = () => (likedBy.has(server.user) ? [1] : [])
  const answers = {
    'GET /api/v1/me': () => ({ data: { ...me.data, id: server.user } }),
    'GET /api/v1/memes': () => ({ data: [picture()], liked_ids: likedIds(), total: 1, next_cursor: null }),
    'GET /api/v1/memes/1': () => ({ data: picture(), liked_ids: likedIds() }),
    'PUT /api/v1/memes/1/like': async () => {
      likedBy.add(server.user)
      const answer = { data: { id: 1, liked: true, likes: likedBy.size } }
      await likeAnswered
      return answer
    },
  }
  globalThis.fetch = async (url, { method }) => Response.json(await answers[`${method} ${url.split('?')[0]}`]())
  return server
}

const places = {
  列表: ({ usePictures, allPictures }) => usePictures(allPictures()).pictures[0],
  详情: ({ usePicture }) => usePicture(1).picture,
}
// 接口已经收到了 A 的赞，所以 B 看到的点赞数里也有它
const cases = [
  { name: 'B 点过赞', likedBefore: [B], expected: { liked: true, heart: 'thumb-up-filled', likes: 2 } },
  { name: 'B 没有点过赞', likedBefore: [], expected: { liked: false, heart: 'thumb-up', likes: 1 } },
]

for (const [place, usePlace] of Object.entries(places)) {
  for (const { name, likedBefore, expected } of cases) {
    test(`A 的赞还没有回音就换成 B，${place}要和接口给 B 的一样：${name}`, async (t) => {
      const server = fakeServer(likedBefore)
      const page = await openPage(t)
      const { checkAccount } = await page.load('data/account.ts')
      const pictures = await page.load('data/pictures.ts')
      await act(checkAccount)
      const shown = await page.show(() => usePlace(pictures))

      await act(() => shown().toggleLiked())
      server.user = B
      await act(checkAccount)
      await act(server.answerLike)

      const { liked, heart, likes } = shown()
      assert.deepEqual({ liked, heart, likes }, expected)
    })
  }
}

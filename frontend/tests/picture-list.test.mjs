import assert from 'node:assert/strict'
import { test } from 'node:test'
import { act } from 'react'
import { useSearchParams } from 'react-router-dom'
import detail from '../../docs/mock/detail.json' with { type: 'json' }
import { openPage } from './page.mjs'

test('详情刷新时复用没变的图片，标签顺序、收录时间和个人点赞仍会更新', async (t) => {
  const page = await openPage(t)
  const { allPictures, usePicture, usePictures } = await page.load('data/pictures.ts')
  const data = { ...detail.data, id: 1, tag: ['大笑', '经典'], likes: 1 }
  let liked = false
  globalThis.fetch = async url => Response.json(url.endsWith('/memes/1')
    ? { data, liked_ids: liked ? [1] : [] }
    : { data: [data], liked_ids: [], total: 1, next_cursor: null })
  const shown = await page.show(() => ({ ...usePictures(allPictures()), ...usePicture(1) }))
  const first = shown().pictures
  await act(() => shown().retry())
  assert.equal(shown().pictures, first)
  data.tag.reverse()
  await act(() => shown().retry())
  assert.deepEqual(shown().pictures[0].tags, data.tag)
  data.created_at = '2027-02-03T12:00:00Z'
  await act(() => shown().retry())
  assert.equal(shown().picture.record.created_at, data.created_at)
  liked = true
  await act(() => shown().retry())
  assert.equal(shown().pictures[0].liked, true)
  assert.equal(shown().pictures[0], shown().picture)
})

test('只改搜索框网址时复用图墙，下一页到达时更新图片', async (t) => {
  const page = await openPage(t)
  const { allPictures, usePictures } = await page.load('data/pictures.ts')
  globalThis.fetch = async (url) => {
    const next = url.includes('cursor=')
    return Response.json({
      data: [{ ...detail.data, id: next ? 2 : 1 }],
      liked_ids: next ? [2] : [],
      total: 2,
      next_cursor: next ? null : 'second',
    })
  }
  const shown = await page.show(() => {
    const [, change] = useSearchParams()
    return { ...usePictures(allPictures({}, 1)), change }
  })
  const first = shown().pictures
  assert.deepEqual(first.map(item => item.id), [1])
  await act(() => shown().change({ q: '新' }, { replace: true }))
  assert.equal(shown().pictures, first)
  await act(() => shown().loadMore())
  assert.deepEqual(shown().pictures.map(item => [item.id, item.liked]), [[1, false], [2, true]])
})

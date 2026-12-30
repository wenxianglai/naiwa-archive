import assert from 'node:assert/strict'
import { test } from 'node:test'
import { act } from 'react'
import { useSearchParams } from 'react-router-dom'
import detail from '../../docs/mock/detail.json' with { type: 'json' }
import { openPage } from './page.mjs'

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

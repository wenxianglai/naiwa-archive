import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createTourTransition } from '../src/features/landing/tourTransition.ts'

function setup(t) {
  const timeline = { currentTime: 10 }
  let pending
  globalThis.document = { timeline }
  globalThis.requestAnimationFrame = draw => { pending = draw; return 1 }
  globalThis.cancelAnimationFrame = () => { pending = undefined }
  t.after(() => {
    delete globalThis.document
    delete globalThis.requestAnimationFrame
    delete globalThis.cancelAnimationFrame
  })
  const section = () => {
    const nodes = new Map()
    return {
      querySelector(key) {
        if (!nodes.has(key)) nodes.set(key, { style: {} })
        return nodes.get(key)
      },
    }
  }
  const albums = section()
  const tour = section()
  const transition = createTourTransition(albums, tour)
  return {
    ring: albums.querySelector('.ring-box').style,
    row: tour.querySelector('.tour-row').style,
    move(y, direct = false) {
      timeline.currentTime += 16
      transition.update(-y, 900 - y, direct)
    },
    settle() {
      for (let i = 0; i < 45 && pending; i++) {
        const frame = pending
        pending = undefined
        timeline.currentTime += 16
        frame(timeline.currentTime)
      }
      assert.equal(pending, undefined)
    },
  }
}

test('分类和导览双向翻页时平摊大幅位移，停靠后清除临时样式', t => {
  const { ring, row, move, settle } = setup(t)
  for (const [from, to, style] of [[0, 899.8, ring], [900, .2, row]]) {
    const jump = (to - from) / 3
    move(from + jump)
    const shift = parseFloat(style.transform.split('(')[1])
    assert.ok(Math.abs(shift - jump) < 30)
    move(to)
    assert.ok(style.transform)
    settle()
    for (const node of [ring, row]) assert.deepEqual(node, { transform: '', opacity: '' })
  }
})

test('从导览回到分类时，即使首帧已过中点，视频也从原处开始移动', t => {
  const { ring, row, move, settle } = setup(t)
  move(900)
  move(300)
  assert.ok(+row.opacity > .99)
  assert.ok(+ring.opacity < .01)
  assert.ok(Math.abs(parseFloat(row.transform.split('(')[1]) + 600) < 10)
  move(0)
  settle()
  assert.equal(ring.transform, '')
})

test('触摸时按实际位置过渡，反向回到中点的画面一致，离开区间取消补帧', t => {
  const { ring, row, move, settle } = setup(t)
  move(450, true)
  const halfway = [ring.transform, row.transform]
  assert.ok(+ring.opacity > .5 && +row.opacity > .5)
  move(800, true)
  move(450, true)
  assert.deepEqual([ring.transform, row.transform], halfway)
  move(200)
  move(-50)
  settle()
  assert.equal(ring.transform, '')
  assert.equal(row.transform, '')
})

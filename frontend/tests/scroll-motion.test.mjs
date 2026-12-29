import assert from 'node:assert/strict'
import { test } from 'node:test'
import { revealInPage, scrollToTop } from '../src/scrollMotion.ts'

// 手动推进画面，检查滚动途中接手时会不会误收起已经展开的内容。
function setup(t, y = 2400) {
  const preference = Object.assign(new EventTarget(), { matches: false })
  const frames = new Map()
  let id = 0
  const page = Object.assign(new EventTarget(), {
    scrollY: y,
    innerHeight: 800,
    matchMedia: () => preference,
    scrollTo({ top }) { this.scrollY = Math.round(top) },
  })
  Object.assign(globalThis, {
    window: page,
    document: { documentElement: { scrollHeight: 4200 } },
    getComputedStyle: () => ({ scrollMarginTop: '80px', scrollMarginBottom: '96px' }),
    requestAnimationFrame(callback) {
      frames.set(++id, callback)
      return id
    },
    cancelAnimationFrame: key => frames.delete(key),
  })
  t.after(() => {
    page.dispatchEvent(new Event('pointerdown'))
    delete globalThis.window
    delete globalThis.document
    delete globalThis.getComputedStyle
    delete globalThis.requestAnimationFrame
    delete globalThis.cancelAnimationFrame
  })
  const start = performance.now()
  return {
    page,
    reduce() {
      preference.matches = true
      preference.dispatchEvent(new Event('change'))
    },
    frame(elapsed) {
      for (const [key, callback] of [...frames]) {
        frames.delete(key)
        callback(start + elapsed)
      }
    },
  }
}

test('回到顶部后才收起列表，途中用滚轮、手指或键盘接手就留在原处', t => {
  const { page, frame } = setup(t)
  let arrivals = 0
  for (const type of ['wheel', 'pointerdown', 'keydown']) {
    page.scrollY = 2400
    scrollToTop(() => arrivals++)
    frame(90)
    const halfway = page.scrollY
    assert.ok(halfway > 0 && halfway < 2400)
    page.dispatchEvent(Object.assign(new Event(type), { key: 'Escape' }))
    frame(600)
    assert.equal(page.scrollY, halfway)
    assert.equal(arrivals, 0)
  }
  scrollToTop(() => arrivals++)
  frame(600)
  assert.equal(page.scrollY, 0)
  assert.equal(arrivals, 1)
})

test('新的定位替代旧目标，开启减少动态效果时只完成当前操作一次', t => {
  const { page, frame, reduce } = setup(t)
  let arrivals = 0
  const cancelOld = scrollToTop(() => assert.fail('旧操作已取消'))
  frame(80)
  scrollToTop(() => arrivals++)
  cancelOld()
  reduce()
  assert.equal(page.scrollY, 0)
  frame(600)
  assert.equal(arrivals, 1)
  page.scrollY = 600
  scrollToTop(() => arrivals++)
  assert.equal(page.scrollY, 0)
  assert.equal(arrivals, 2)
})

test('显示操作区时避开顶栏和底栏，已经可见的内容不动', t => {
  const { page, reduce } = setup(t, 400)
  reduce()
  function reveal(top, bottom) {
    revealInPage({ getBoundingClientRect: () => ({ top, bottom }) })
    return page.scrollY
  }
  assert.equal(reveal(100, 300), 400)
  assert.equal(reveal(20, 130), 340)
  assert.equal(reveal(600, 750), 386)
  assert.equal(reveal(-50, 1000), 386)
})

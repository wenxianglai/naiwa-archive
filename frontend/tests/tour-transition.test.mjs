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
    const classes = new Set()
    return Object.assign(new EventTarget(), {
      classes,
      classList: { add: name => classes.add(name), remove: name => classes.delete(name) },
      replace(key) { nodes.delete(key) },
      querySelector(key) {
        if (!nodes.has(key)) nodes.set(key, { style: {} })
        return nodes.get(key)
      },
    })
  }
  const albums = section()
  const tour = section()
  const transition = createTourTransition(albums, tour)
  return {
    albums, tour,
    clear: transition.clear,
    ring: albums.querySelector('.ring-box').style,
    row: tour.querySelector('.tour-row').style,
    move(y, direct = false, elapsed = 16) {
      timeline.currentTime += elapsed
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

test('最后一项的新箭头随分类退场，导览停稳后才通知播放器，折返或取消时不启动', t => {
  const { albums, tour, row, move, settle, clear } = setup(t)
  let ready = 0
  tour.addEventListener('tourready', () => {
    assert.equal(row.transform, '')
    assert.ok(!tour.classes.has('paging'))
    ready++
  })
  move(0)
  albums.replace('.next')
  const arrow = albums.querySelector('.next').style
  move(450, true)
  assert.equal(arrow.opacity, '0')
  assert.ok(tour.classes.has('paging'))
  move(900)
  assert.equal(ready, 0)
  move(0)
  settle()
  assert.equal(ready, 0)
  assert.equal(arrow.opacity, '')
  move(350)
  move(900)
  clear()
  settle()
  assert.equal(ready, 0)
  move(0)
  move(350)
  move(900)
  assert.equal(ready, 0)
  settle()
  assert.equal(ready, 1)
  assert.ok(!tour.classes.has('paging'))
})

test('翻页中途偶尔丢帧时不跳过数帧，连续低帧率时仍能跟上', t => {
  const { row, move } = setup(t)
  const position = () => parseFloat(row.transform.split('(')[1])
  move(450, true, 8)
  move(900, false, 8)
  const before = position()
  move(900, false, 70)
  const after = position()
  assert.ok(before - after > 0 && before - after < 21)
  move(900, false, 33)
  assert.ok(after - position() > 35)
})

test('从导览回滚只取一次当前帧，折返到导览或中断后释放画布', t => {
  const { tour, move, clear } = setup(t)
  const video = tour.querySelector('video')
  const still = tour.querySelector('.film-still')
  let captures = 0
  let pauses = 0
  let ready = 0
  Object.assign(video, {
    videoWidth: 1280, videoHeight: 900, readyState: 4,
    pause() { pauses++ },
  })
  still.hidden = true
  still.getContext = () => ({
    drawImage(source) {
      assert.equal(source, video)
      captures++
    },
  })
  tour.addEventListener('tourready', () => { ready++ })
  move(900)
  move(780, true)
  move(350, true)
  move(680, true)
  assert.equal(captures, 1)
  assert.equal(pauses, 1)
  assert.equal(still.hidden, false)
  assert.deepEqual([still.width, still.height], [1280, 900])
  move(900, true)
  assert.equal(ready, 1)
  assert.equal(still.hidden, true)
  assert.equal(still.width, 0)
  move(700, true)
  assert.equal(captures, 2)
  clear()
  assert.equal(still.hidden, true)
  assert.equal(still.width, 0)
})

test('视频还没解码或正在跳转时，回滚保留原有画面', t => {
  const { tour, move } = setup(t)
  const video = tour.querySelector('video')
  for (const state of [{ readyState: 1 }, { readyState: 4, seeking: true }]) {
    Object.assign(video, { videoWidth: 1280, ...state })
    move(900)
    move(680, true)
    move(0, true)
    assert.ok(!tour.classes.has('paging'))
  }
})

test('翻页时模糊层保持原尺寸，照片和登录卡片同步缩放，回滚和取消都能还原', t => {
  const { albums, ring, move, clear } = setup(t)
  const photos = albums.querySelector('.tilt').style
  for (const end of [0, 900, null]) {
    albums.replace('.in-front')
    const login = albums.querySelector('.in-front').style
    for (const y of [180, 450, 720, 450]) {
      move(y, true)
      assert.match(ring.transform, /scale\(1\)$/)
      assert.equal(login.scale, photos.scale)
      assert.ok(+photos.scale > .54 && +photos.scale < 1)
      if (y === 450) assert.equal(+photos.scale, .77)
    }
    if (end === null) clear()
    else move(end, true)
    assert.equal(photos.scale, '')
    assert.equal(login.scale, '')
  }
})

test('导览中段等速展开，分类和导览的透明度连续单向变化', t => {
  const { ring, row, move } = setup(t)
  let previous = [1, 0]
  const position = []
  for (let y = 9; y < 900; y += 9) {
    move(y, true)
    const opacity = [+ring.opacity, +row.opacity]
    assert.ok(previous[0] >= opacity[0] && previous[1] <= opacity[1])
    assert.ok(opacity.every((value, i) => Math.abs(value - previous[i]) < .035))
    assert.ok(opacity[0] + opacity[1] >= .99)
    if (y >= 225 && y <= 675) position.push(parseFloat(row.transform.split('(')[1]) - y)
    previous = opacity
  }
  for (let i = 2; i < position.length; i++) {
    assert.ok(Math.abs(position[i] - 2 * position[i - 1] + position[i - 2]) < .001)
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

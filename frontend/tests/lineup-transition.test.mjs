import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createLineupTransition } from '../src/features/landing/lineupTransition.ts'

function setup(t, { frogLefts = [0, 100, 200, 300, 400], stickyEnter = false, lineupHeight = 900, tailHeight = lineupHeight, withFooter = false, viewportHeight = 900 } = {}) {
  const timeline = { currentTime: 10 }
  let pending
  globalThis.document = { timeline }
  globalThis.requestAnimationFrame = draw => { pending = draw; return 1 }
  globalThis.cancelAnimationFrame = () => { pending = undefined }
  const prevGetComputedStyle = globalThis.getComputedStyle
  globalThis.getComputedStyle = node => ({
    display: node.display ?? 'block',
    position: node.position ?? 'static',
  })
  t.after(() => {
    delete globalThis.document
    delete globalThis.requestAnimationFrame
    delete globalThis.cancelAnimationFrame
    if (prevGetComputedStyle === undefined) delete globalThis.getComputedStyle
    else globalThis.getComputedStyle = prevGetComputedStyle
  })

  const makeNode = (extra = {}) => ({ style: {}, ...extra })
  const makeSection = (nodes = {}) => {
    const classes = new Set()
    const map = new Map(Object.entries(nodes))
    return Object.assign(new EventTarget(), {
      classes,
      classList: { add: name => classes.add(name), remove: name => classes.delete(name) },
      querySelector(key) {
        if (!map.has(key)) map.set(key, makeNode())
        return map.get(key)
      },
      querySelectorAll(key) {
        return map.get(key) ?? []
      },
    })
  }

  const endLines = [makeNode(), makeNode()]
  const frogs = frogLefts.map(left => makeNode({
    offsetLeft: left,
    getBoundingClientRect: () => ({ left }),
  }))
  const tour = makeSection()
  const lineup = makeSection({
    '.big': {
      style: {},
      querySelectorAll: () => endLines,
    },
  })
  const gallery = makeSection({
    '.lineup-row > div': frogs,
  })
  const enter = makeNode({ position: stickyEnter ? 'sticky' : 'static' })
  const footer = withFooter ? makeNode() : null
  const transition = createLineupTransition(tour, lineup, enter, gallery, footer)

  return {
    tour,
    lineup,
    gallery,
    enter: enter.style,
    footer: footer?.style,
    endLines: endLines.map(n => n.style),
    frogs: frogs.map(n => n.style),
    tourRow: tour.querySelector('.tour-row').style,
    tourHeading: tour.querySelector('.big').style,
    tourNext: tour.querySelector('.next').style,
    clear: transition.clear,
    isActive: transition.isActive,
    move(scrollTop, direct = false, elapsed = 16) {
      timeline.currentTime += elapsed
      const tourTop = -scrollTop
      const lineupTop = viewportHeight - scrollTop
      transition.update(tourTop, lineupTop, lineupTop + tailHeight, viewportHeight, direct)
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

test('导览和合影双向翻页时平摊大幅位移，停靠后清除临时样式和 paging 类', t => {
  const { tour, lineup, gallery, tourRow, endLines, enter, frogs, move, settle, isActive } = setup(t)
  for (const [from, to, style] of [[0, 899.8, tourRow], [900, .2, frogs[2]]]) {
    const jump = (to - from) / 3
    move(from + jump)
    assert.ok(isActive())
    assert.ok(tour.classes.has('paging'))
    assert.ok(lineup.classes.has('paging'))
    assert.ok(gallery.classes.has('paging'))
    const shift = parseFloat(style.transform.split('(')[1])
    assert.ok(Number.isFinite(shift))
    move(to)
    settle()
    assert.ok(!isActive())
    assert.ok(!tour.classes.has('paging'))
    assert.ok(!lineup.classes.has('paging'))
    assert.ok(!gallery.classes.has('paging'))
    for (const node of [tourRow, enter, ...endLines, ...frogs]) {
      assert.deepEqual(node, { transform: '', opacity: '' })
    }
  }
})

test('回到导览停稳后才派发 tourready，前往合影或中途取消不派发', t => {
  const { tour, tourRow, move, settle, clear } = setup(t)
  let ready = 0
  tour.addEventListener('tourready', () => {
    assert.equal(tourRow.transform, '')
    assert.ok(!tour.classes.has('paging'))
    ready++
  })

  // 向下进入合影不触发
  move(0)
  move(350)
  move(900)
  settle()
  assert.equal(ready, 0)

  // 中途取消不触发
  move(900)
  move(550)
  move(0)
  clear()
  settle()
  assert.equal(ready, 0)

  // 正常返回导览并在停稳后触发一次
  move(900)
  move(550)
  move(0)
  assert.equal(ready, 0)
  settle()
  assert.equal(ready, 1)
})

test('偶尔丢帧限制单帧位移，连续低帧率仍能跟上进度', t => {
  const { tourRow, frogs, move } = setup(t)
  const tourPos = () => parseFloat(tourRow.transform.split('(')[1])
  const frogPos = () => parseFloat(frogs[2].transform.split('(')[1])
  move(450, true, 8)
  move(900, false, 8)
  const beforeTour = tourPos()
  const beforeFrog = frogPos()
  move(900, false, 70)
  const droppedTour = beforeTour - tourPos()
  const droppedFrog = beforeFrog - frogPos()
  assert.ok(droppedTour > 0 && droppedTour < 32)
  assert.ok(droppedFrog > 0)
  const afterTour = tourPos()
  const afterFrog = frogPos()
  move(900, false, 33)
  assert.ok(afterTour - tourPos() > droppedTour * 1.5)
  assert.ok(afterFrog - frogPos() > droppedFrog * 1.4)
})

test('拖动停在极近端点时直接吸附并清理样式，clear 无条件清空桌面按钮样式', t => {
  const { tour, enter, move, settle, isActive } = setup(t)
  move(450, true)
  assert.ok(enter.transform)
  move(897, false)
  settle()
  assert.ok(!isActive())
  assert.ok(!tour.classes.has('paging'))
  assert.equal(enter.transform, '')
  assert.equal(enter.opacity, '')
})

test('奶蛙按视觉横向位置从中间向两侧依次升起，兼容手机端 CSS order 重排', t => {
  // 模拟手机端 DOM 顺序与视觉顺序不同：视觉中心是 index 2（left=200），两侧是 index 0（left=400）和 index 4（left=0）
  const { frogs, move } = setup(t, { frogLefts: [400, 100, 200, 300, 0] })
  move(360, true)
  const centerOpacity = Number(frogs[2].opacity)
  const leftOuterOpacity = Number(frogs[4].opacity)
  const rightOuterOpacity = Number(frogs[0].opacity)
  assert.ok(centerOpacity > leftOuterOpacity)
  assert.ok(Math.abs(leftOuterOpacity - rightOuterOpacity) < .001)
})

test('触摸直接跟手且中点对称，离开区间清除全部样式', t => {
  const { tourRow, endLines, frogs, move, settle, isActive } = setup(t)
  move(450, true)
  const halfway = [tourRow.transform, endLines[0].transform, frogs[2].transform]
  assert.ok(Number(tourRow.opacity) > 0 && Number(tourRow.opacity) < 1)
  assert.ok(Number(frogs[2].opacity) > 0 && Number(frogs[2].opacity) < 1)
  // 中点时合影元素位于自然位置下方或原位，不会提前上冲压到导览内容。
  assert.ok(parseFloat(endLines[0].transform.split('(')[1]) >= 0)
  assert.ok(parseFloat(frogs[2].transform.split('(')[1]) >= 0)
  move(800, true)
  move(450, true)
  assert.deepEqual([tourRow.transform, endLines[0].transform, frogs[2].transform], halfway)
  move(200)
  move(-50)
  settle()
  assert.ok(!isActive())
  assert.equal(tourRow.transform, '')
  assert.equal(frogs[2].transform, '')
})

test('矮屏导览未进入合影前保持空闲，进入后才启用转场', t => {
  const { tour, move, isActive } = setup(t, { viewportHeight: 600, lineupHeight: 600 })
  move(-200, true)
  assert.ok(!isActive())
  assert.ok(!tour.classes.has('paging'))
  move(0, true)
  assert.ok(!isActive())
  move(200, true)
  assert.ok(isActive())
  assert.ok(tour.classes.has('paging'))
})

test('手机地址栏收起时合影仍能抵达终点，sticky 按钮不由脚本修改样式', t => {
  const { enter, tourRow, frogs, move, settle, isActive } = setup(t, {
    stickyEnter: true,
    viewportHeight: 900,
    lineupHeight: 820,
  })
  move(410, true)
  assert.ok(isActive())
  assert.equal(enter.transform, undefined)
  assert.equal(enter.opacity, undefined)
  assert.ok(Number(tourRow.opacity) < 1)
  assert.ok(Number(frogs[2].opacity) > 0)
  move(820, true)
  settle()
  assert.ok(!isActive())
  assert.equal(enter.transform, '')
  assert.equal(enter.opacity, '')
  assert.equal(tourRow.transform, '')
  assert.equal(frogs[2].transform, '')
})

test('从导览前往合影时冻结当前视频帧到画布，停靠、取消或折返时清空并按需恢复播放', t => {
  const { tour, move, settle, clear } = setup(t)
  let pauses = 0
  let draws = 0
  let ready = 0
  const video = { videoWidth: 1280, videoHeight: 900, readyState: 2, seeking: false, pause: () => { pauses++ } }
  const still = { hidden: true, width: 0, height: 0, getContext: () => ({ drawImage: () => { draws++ } }) }
  const originalQuery = tour.querySelector.bind(tour)
  tour.querySelector = key => (key === 'video' ? video : key === '.film-still' ? still : originalQuery(key))
  tour.addEventListener('tourready', () => { ready++ })

  // 抵达合影：冻结一次、暂停视频、停稳后释放画布，不派发 tourready
  move(0)
  move(350)
  assert.equal(draws, 1)
  assert.equal(pauses, 1)
  assert.equal(still.hidden, false)
  assert.equal(still.width, 1280)
  assert.equal(still.height, 900)
  move(900)
  settle()
  assert.equal(still.hidden, true)
  assert.equal(still.width, 0)
  assert.equal(still.height, 0)
  assert.equal(ready, 0)

  // 中途取消同样清空画布
  move(0)
  move(350)
  assert.equal(still.hidden, false)
  clear()
  assert.equal(still.hidden, true)
  assert.equal(still.width, 0)
  assert.equal(still.height, 0)

  // 折返到导览：清空画布并派发 tourready
  move(0)
  move(350)
  move(0)
  settle()
  assert.equal(still.hidden, true)
  assert.equal(still.width, 0)
  assert.equal(still.height, 0)
  assert.equal(ready, 1)
})

test('合影低于视口时按含页脚的总高度完成转场，页脚同步位移并在停靠或取消时清理样式', t => {
  const { tour, tourRow, footer, move, settle, clear, isActive } = setup(t, {
    lineupHeight: 620,
    tailHeight: 920,
    withFooter: true,
    viewportHeight: 900,
  })
  // 旧逻辑在这里会误判到达 endTop = 280 并提前 clear，导致导览闪回。
  move(620, true)
  assert.ok(isActive())
  assert.ok(tour.classes.has('paging'))
  assert.ok(Number(tourRow.opacity) < 1)
  const shift = parseFloat(footer.transform.split('(')[1])
  assert.ok(Number.isFinite(shift))
  const footerOpacity = Number(footer.opacity)
  assert.ok(footerOpacity > 0 && footerOpacity < 1)

  move(900, false)
  settle()
  assert.ok(!isActive())
  assert.ok(!tour.classes.has('paging'))
  assert.deepEqual(footer, { transform: '', opacity: '' })

  // 中途取消同样重置页脚样式
  move(0, true)
  move(620, true)
  assert.ok(footer.transform)
  clear()
  assert.deepEqual(footer, { transform: '', opacity: '' })
})

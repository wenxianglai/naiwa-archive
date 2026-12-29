// 首页的滚轮和触控板，由各种各样的手来推。时间是算出来的，所以不用等，也不用开服务器
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createAlbumBoundary, createPushDetector } from '../src/features/landing/wheelPush.ts'

const TRAVEL = 540 // 页面走一节用多久，毫秒

test('开场快滚、滚动结束后才到的惯性和每次换组的余量都不能越过分类', () => {
  const edge = 1209
  const boundary = createAlbumBoundary(0, edge)
  assert.equal(boundary.constrain(545, edge), 545)
  assert.equal(boundary.constrain(3069, edge), edge)
  for (let i = 0; i < 6; i++) {
    boundary.cancelExit()
    assert.equal(boundary.constrain(edge + 930, edge), edge)
  }
  boundary.allowExit()
  assert.equal(boundary.constrain(edge + .5, edge), edge + .5)
  assert.equal(boundary.constrain(edge + 12, edge), edge + 12)
  boundary.cancelExit()
  assert.equal(boundary.constrain(edge + 930, edge), edge + 930)
  assert.equal(boundary.constrain(edge, edge), edge)
  assert.equal(boundary.constrain(edge + 930, edge), edge)
})

test('恢复导览位置不回跳，回到开场后重新限制滚动，取消导航不会放行后续惯性', () => {
  const boundary = createAlbumBoundary(2100, 1170)
  assert.equal(boundary.constrain(2000, 1170), 2000)
  assert.equal(boundary.constrain(0, 1170), 0)
  boundary.allowExit()
  assert.equal(boundary.constrain(800, 1170), 800)
  boundary.cancelExit()
  assert.equal(boundary.constrain(2100, 950), 950)
})

test('分类内每次独立滚动走一项，浏览完六项再翻页，反向同样逐项返回', () => {
  for (const sign of [1, -1]) {
    const push = createPushDetector()
    for (let i = 0; i < 6; i++) {
      const time = 1000 + i * 380
      assert.equal(push(sign * 110, time, 'arrived', time), true, `第 ${i + 1} 次`)
    }
  }
})

test('分类快速折返时第一格立即生效，同向余量和轻微回弹不能多走一项', () => {
  const push = createPushDetector()
  for (let i = 0; i < 10; i++) {
    const sign = i % 2 ? -1 : 1
    const t = 1000 + 70 * i
    assert.equal(push(sign * 110, t, 'arrived', t), true)
    assert.equal(push(sign * 48, t + 12, 'arrived', t + 12), false)
    assert.equal(push(-sign * 2, t + 24, 'arrived', t + 24), false)
    assert.equal(push(sign * 28, t + 36, 'arrived', t + 36), false)
  }
})

test('分类反方向的小幅输入只累加本次折返的距离', () => {
  const push = createPushDetector()
  assert.equal(push(100, 1000, 'arrived', 1000), true)
  assert.equal(push(-8, 1010, 'arrived', 1010), false)
  assert.equal(push(-12, 1020, 'arrived', 1020), true)
  assert.equal(push(-80, 1030, 'arrived', 1030), false)
})

test('最后一项也消化本次滚动剩下的惯性，再推一次才翻页', () => {
  const push = createPushDetector()
  assert.equal(push(100, 1000, 'arrived', 1000), true)
  for (let time = 1020; time < 2200; time += 20) {
    assert.equal(push(time < 1800 ? 45 : 2, time, 'arrived', time), false)
  }
  assert.equal(push(100, 2500, 'arrived', 2500), true)
})

/** 滚轮一格接一格地转。每个事件是 [什么时候, 滚了多远] */
const turn = (size, interval, length, start = 0) =>
  Array.from({ length: Math.ceil(length / interval) }, (_, i) => [start + i * interval, size])

/** 触控板上滑一次。手指越来越快，松开以后惯性越来越慢，decay 毫秒降到三分之一左右 */
function swipe(fastest, decay, start = 0) {
  const events = []
  for (let time = 0; time < 100 || fastest * Math.exp((100 - time) / decay) > 0.5; time += 16) {
    events.push([start + time, fastest * (time < 100 ? (time + 16) / 116 : Math.exp((100 - time) / decay))])
  }
  return events
}

/** 页面在哪些时刻走了一节 */
function movesOf(events) {
  const isPush = createPushDetector()
  const moves = []
  for (const [time, size, seen = time] of events) {
    const now = 1000 + seen
    if (isPush(size, 1000 + time, now < moves.at(-1) + TRAVEL ? 'moving' : 'ready', now)) moves.push(now)
  }
  return moves
}

/** 页面每到一节，停了多久才再走 */
const restsOf = (moves) => moves.slice(1).map((move, i) => move - moves[i] - TRAVEL)

test('两个方向抵达分类时先停在首项，持续等幅滚动按节拍逐项前进', () => {
  for (const [size, interval] of [[110, 16], [110, 40], [110, 90], [100, 100], [-100, 42]]) {
    const isPush = createPushDetector()
    const fired = []
    for (const [time, delta] of turn(size, interval, 4000, 1000)) {
      if (isPush(delta, time, time < 1500 ? 'moving' : 'arrived', time)) fired.push(time)
    }
    assert.ok(fired.length >= 1, `${size}/${interval} 应继续前进`)
    assert.ok(fired[0] >= 2000, `${size}/${interval} 抵达后需先停够 HOLD，实际 ${fired[0]}`)
    for (let i = 1; i < fired.length; i++) {
      assert.ok(fired[i] - fired[i - 1] >= 450, `${size}/${interval} 步进过快：${fired[i] - fired[i - 1]}`)
    }
    assert.equal(isPush(size, 5400, 'ready', 5400), true)
  }
})

for (const [name, gaps] of [
  ['匀速慢滚', [336, 342, 341, 342, 337]],
  ['逐格减速', [184, 204, 268, 313, 357]],
]) {
  test(`${name}，第四格抵达分类后停手再滚才进入导览`, () => {
    const isPush = createPushDetector()
    let time = 1000
    for (const [i, gap] of [0, ...gaps].entries()) {
      time += gap
      assert.equal(isPush(100, time, i < 4 ? 'moving' : 'arrived', time), false, `第 ${i + 1} 格`)
    }
    assert.equal(isPush(100, time + 550, 'arrived', time + 550), true)
  })
}

test('折返后第一格到分类，停手再滚可以进入导览', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(-48, 1000, 'moving', 1000), false)
  assert.equal(isPush(50, 1410, 'moving', 1410), false)
  assert.equal(isPush(100, 1755, 'arrived', 1755), true)
})

test('在分类前停下，重新起步第一格就到分类，先吸收到达惯性再按节拍前进', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(100, 3000, 'moving', 3000), false)
  const fired = []
  for (const [time, delta] of turn(100, 60, 1500, 3060)) {
    if (isPush(delta, time, 'arrived', time)) fired.push(time)
  }
  assert.ok(fired.length >= 1, '持续推动应继续前进')
  assert.ok(fired[0] >= 3560, `抵达后需先停够 HOLD，实际 ${fired[0]}`)
  for (let i = 1; i < fired.length; i++) {
    assert.ok(fired[i] - fired[i - 1] >= 450, `步进过快：${fired[i] - fired[i - 1]}`)
  }
})

test('分类连续等幅滚轮（120px/120ms）走完六项不卡死', () => {
  const isPush = createPushDetector()
  let steps = 0
  let time = 1000
  for (let i = 0; i < 4 && steps === 0; i++, time += 120) {
    assert.equal(isPush(120, time, 'moving', time), false)
  }
  const fired = []
  for (let i = 0; i < 40; i++, time += 120) {
    if (isPush(120, time, 'arrived', time)) {
      steps++
      fired.push(time)
    }
  }
  assert.ok(steps >= 6, `至少应走完 6 项，实际 ${steps}`)
  assert.ok(fired[0] >= 1480 + 480, `抵达后首项需停留，实际 ${fired[0]}`)
  for (let i = 1; i < fired.length; i++) {
    assert.ok(fired[i] - fired[i - 1] >= 450, `步进过快：${fired[i] - fired[i - 1]}`)
  }
})

test('分类中速滚轮（120px/350ms）落位后持续前进不卡死', () => {
  const isPush = createPushDetector()
  let time = 1000
  for (let i = 0; i < 3; i++, time += 350) {
    assert.equal(isPush(120, time, 'moving', time), false)
  }
  const arrival = time
  assert.equal(isPush(120, arrival, 'arrived', arrival), false)
  const fired = []
  for (let i = 0; i < 15; i++) {
    time += 350
    if (isPush(120, time, 'arrived', time)) fired.push(time)
  }
  assert.ok(fired.length >= 6, `至少应走完 6 项，实际 ${fired.length}`)
  assert.ok(fired[0] - arrival >= 500, `抵达后首项需停留，实际 ${fired[0] - arrival}`)
})

test('分类细小连续滚动（40px/50ms）落位后持续前进不卡死', () => {
  const isPush = createPushDetector()
  let time = 1000
  for (let i = 0; i < 10; i++, time += 50) {
    assert.equal(isPush(40, time, 'moving', time), false)
  }
  const arrival = time
  const fired = []
  for (let i = 0; i < 80; i++, time += 50) {
    if (isPush(40, time, 'arrived', time)) fired.push(time)
  }
  assert.ok(fired.length >= 6, `至少应走完 6 项，实际 ${fired.length}`)
  assert.ok(fired[0] - arrival >= 500, `抵达后首项需停留，实际 ${fired[0] - arrival}`)
})

test('已在分类时持续滚动（120px/120ms）第一格立即生效并继续前进', () => {
  const isPush = createPushDetector()
  const fired = []
  for (let i = 0; i < 20; i++) {
    const time = 1000 + i * 120
    if (isPush(120, time, 'arrived', time)) fired.push(time)
  }
  assert.equal(fired[0], 1000)
  assert.ok(fired.length >= 4, `持续滚动应继续步进，实际 ${fired.length} 次：${fired}`)
})

test('离开分类后的反向翻页在 150ms 内立即生效，不受同向冷却限制', () => {
  const push = createPushDetector()
  assert.equal(push(-120, 1000, 'ready', 1000), true)
  assert.equal(push(120, 1150, 'ready', 1150), true)
})

test('抵达分类后连续快滚，减速再加速也要等停手后才能继续', () => {
  const isPush = createPushDetector()
  const burst = turn(90, 45, 24 * 45, 1000)
  const tail = turn(2, 27, 13 * 27, 2080)
  for (const [time, delta] of [...burst, ...tail, [2431, 145]]) {
    assert.equal(isPush(delta, time, time < 1500 ? 'moving' : 'arrived', time), false, `${time} 毫秒`)
  }
  assert.equal(isPush(100, 2981, 'arrived', 2981), true)
})

test('分类慢滚每格 320 毫秒，最后一格间隔 430 毫秒仍停在分类', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(90, 1000, 'moving', 1000), false)
  assert.equal(isPush(90, 1320, 'moving', 1320), false)
  assert.equal(isPush(145, 1750, 'arrived', 1750), false)
  assert.equal(isPush(100, 2300, 'arrived', 2300), true)
})

test('卷入分类时接住停手后的一格，持续惯性不能触发第二次换组', () => {
  const push = createPushDetector()
  assert.equal(push(550, 1000, 'moving', 1000), false)
  assert.equal(push(2400, 1030, 'moving', 1030), false)
  assert.equal(push(110, 1320, 'folding', 1320), true)
  for (let t = 1340; t <= 2080; t += 20) {
    assert.equal(push(t < 1600 ? 110 : 4, t, t < 1550 ? 'folding' : 'arrived', t), false)
  }
  assert.equal(push(110, 2370, 'arrived', 2370), true)
})

test('卷入分类时过滤衰减的尾段和迟到的输入', () => {
  const push = createPushDetector()
  assert.equal(push(2400, 1000, 'moving', 1000), false)
  assert.equal(push(120, 1060, 'folding', 1060), false)
  assert.equal(push(30, 1360, 'folding', 1590), false)
  assert.equal(push(110, 1610, 'folding', 1610), false)
  assert.equal(push(110, 1900, 'arrived', 1900), true)
})

test('卷入圆环时已经开始衰减的惯性，即使最后一格较大也不能换组', () => {
  const push = createPushDetector()
  assert.equal(push(2200, 1000, 'moving', 1000), false)
  assert.equal(push(230, 1030, 'folding', 1030), false)
  assert.equal(push(150, 1060, 'folding', 1060), false)
  assert.equal(push(90, 1350, 'folding', 1350), false)
  assert.equal(push(6, 1370, 'folding', 1370), false)
  assert.equal(push(110, 1650, 'folding', 1650), true)
})

test('分类快滚停手 280 毫秒后，第一格就进入导览', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(100, 1000, 'moving', 1000), false)
  assert.equal(isPush(100, 1050, 'arrived', 1050), false)
  assert.equal(isPush(100, 1330, 'arrived', 1330), true)
})

test('减少动态效果时直接翻到分类，停手 275 毫秒后第一格就进入导览', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(100, 1000, 'ready', 1000), true)
  assert.equal(isPush(100, 1275, 'arrived', 1275), true)
})

test('触控板惯性消退后重新轻推，从新手势第一帧开始累计', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(90, 1000, 'moving', 1000), false)
  assert.equal(isPush(12, 1016, 'arrived', 1016), false)
  assert.equal(isPush(1, 1032, 'arrived', 1032), false)
  assert.equal(isPush(6, 1300, 'arrived', 1300), false)
  assert.equal(isPush(14, 1316, 'arrived', 1316), true)
})

test('分类不放行延迟到达的惯性或卡顿后积压的输入', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(110, 1000, 'moving', 1000), false)
  assert.equal(isPush(90, 1020, 'arrived', 1020), false)
  assert.equal(isPush(30, 1320, 'arrived', 1580), false)
  assert.equal(isPush(100, 1640, 'arrived', 1640), false)
  assert.equal(isPush(100, 2200, 'arrived', 2200), true)
})

test('分类停留期间多滚的距离不计入停手后的轻触', () => {
  const isPush = createPushDetector()
  assert.equal(isPush(90, 1000, 'moving', 1000), false)
  assert.equal(isPush(90, 1050, 'arrived', 1050), false)
  assert.equal(isPush(2, 1600, 'arrived', 1600), false)
  assert.equal(isPush(18, 1616, 'arrived', 1616), true)
})

const oneMove = {
  ...Object.fromEntries([20, 33, 67, 100, 120, 300, 900].map((size) => [`滚轮转一格，${size} 像素`, [[0, size]]])),
  '很快地转了五格': turn(100, 40, 200),
  ...Object.fromEntries([8, 40, 110, 260].flatMap((fastest) => [100, 330, 600].map((decay) => [`触控板滑一次，最快 ${fastest}，惯性 ${decay}`, swipe(fastest, decay)]))),
  '惯性还没完，页面卡住了 300 毫秒': swipe(110, 330).map(([time, size]) => [time, size, time > 640 && time < 940 ? 940 : time]),
}
for (const [name, events] of Object.entries(oneMove)) {
  test(`${name}：走一节`, () => assert.equal(movesOf(events).length, 1))
}

test('只碰了一下：不走', () => assert.deepEqual(movesOf([[0, 6], [16, 6]]), []))

test('页面到了以后，惯性还没完，手又滑了一次：走两节', () => {
  const first = swipe(110, 330).filter(([time]) => time < 800)
  assert.equal(movesOf([...first, ...swipe(110, 330, 800)]).length, 2)
})

test('往下滑，页面到了以后马上往上滑：来回各走一节', () => {
  const back = swipe(110, 330, 800).map(([time, size]) => [time, -size])
  assert.equal(movesOf([...swipe(110, 330).filter(([time]) => time < 800), ...back]).length, 2)
})

const goesOn = {
  '一直转着滚轮': turn(100, 60, 6000),
  '慢慢地转': turn(100, 200, 6000),
  '先很快，后来慢了一半': [...turn(300, 60, 300), ...turn(100, 120, 6000, 300)],
  '两个手指慢慢地拖': turn(4, 16, 6000),
}
for (const [name, events] of Object.entries(goesOn)) {
  test(`${name}：每到一节停一会儿，再走下一节`, () => {
    const rests = restsOf(movesOf(events))
    assert.ok(rests.length >= 2 && rests.every((rest) => rest > 300 && rest < 1300), `停了 ${rests}`)
  })
}

for (const [size, interval] of [[25, 200], [4, 200], [4, 400], [2, 16]]) {
  test(`滚得很慢，每 ${interval} 毫秒 ${size} 像素：加起来够了就走`, () => assert.ok(movesOf(turn(size, interval, 2400)).length >= 1))
}

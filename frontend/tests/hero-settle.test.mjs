import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createAlbumEdge, createHeroSettle, foldProgress, releaseOffset, rowMotion, ROW_REST } from '../src/features/landing/heroSettle.ts'

const end = 1000
const row = end * ROW_REST

test('分类按实际锚点到站，停稳后几像素的回摆不重新展开圆环', () => {
  const atEdge = createAlbumEdge()
  for (const top of [17.5, 2.1875, 1.1875]) assert.equal(atEdge(top), false)
  for (const top of [.1875, 1.1875, 2.1875, 4.5, -.5, 1.5]) assert.equal(atEdge(top), true)
  assert.equal(atEdge(6), false)
  assert.equal(atEdge(1.1875), false)
  assert.equal(atEdge(.5), true)
})

test('从弧线卷成圆环时中段等距转动，两端平缓接入，折返沿用同一路径', () => {
  assert.equal(foldProgress(-.1), 0)
  assert.equal(foldProgress(0), 0)
  assert.equal(foldProgress(1), 1)
  const steps = Array.from({ length: 100 }, (_, i) => foldProgress((i + 1) / 100) - foldProgress(i / 100))
  assert.ok(steps.every(step => step > 0 && step < .013))
  assert.ok(steps[0] < .001 && steps.at(-1) < .001)
  for (const step of steps.slice(20, 70)) assert.ok(Math.abs(step - steps[50]) < 1e-12)
  for (let i = 100; i > 0; i--) assert.ok(foldProgress((i - 1) / 100) < foldProgress(i / 100))
})

test('弧线只在停靠点完全对齐，连续滚动经过弧线时每像素都推进', () => {
  for (const distance of [1118, 1170, 1226]) {
    const center = Math.round(distance * ROW_REST)
    assert.equal(rowMotion(0, distance).progress, 0)
    assert.equal(rowMotion(distance, distance).progress, 1)
    assert.deepEqual(rowMotion(center, distance), {
      rowAt: center / distance, progress: .5, drift: 0, spread: 1,
    })
    let last = rowMotion(center - 150, distance)
    for (let y = center - 149; y <= center + 150; y++) {
      const next = rowMotion(y, distance)
      assert.ok(next.progress > last.progress)
      assert.ok(next.drift < last.drift && next.spread < last.spread)
      last = next
    }
  }
})

function gesture(start, steps, interval = 260) {
  const motion = createHeroSettle(start)
  steps.forEach((y, i) => motion.record(y, i * interval))
  const plan = motion.plan(end)
  return { ...plan, to: steps.at(-1) + plan.offset }
}

test('慢滚几小步后停在原地，离开弧线也不会跳到下一节', () => {
  assert.equal(gesture(0, [3, 6, 9, 12]).to, 12)
  assert.equal(gesture(row, [470, 480]).to, 480)
  assert.equal(gesture(end, [990, 980]).to, 980)
  assert.equal(gesture(row, [450, 440]).to, 440)
})

test('靠近弧线时照片可以对齐，两端留出距离让按钮在实际到达时启用', () => {
  assert.equal(gesture(0, [430]).to, row)
  assert.equal(gesture(row, [430]).to, 430)
  assert.equal(gesture(end, [490]).to, row)
  assert.equal(gesture(row, [490]).to, 490)
  assert.equal(gesture(row, [980]).to, 985)
  assert.equal(gesture(row, [20]).to, 15)
  for (const y of [31, 240, 429, 491, 790, 969]) {
    assert.equal(gesture(0, [y]).to, y)
    assert.equal(gesture(end, [y]).to, y)
  }
})

test('松手时几像素的抖动不算掉头，连续往回滚则立即改向', () => {
  assert.equal(gesture(0, [370, 440, 438, 437]).to, row)
  assert.equal(gesture(0, [370, 440, 438, 436, 434]).to, 434)
  assert.equal(gesture(end, [940, 960, 980]).to, 985)
})

test('慢滚给下一步留时间，快滚更早、更快归位', () => {
  const slow = gesture(310, [350, 390, 430], 300)
  const fast = gesture(310, [350, 390, 430], 16)
  assert.equal(slow.to, row)
  assert.equal(fast.to, row)
  assert.ok(slow.delay > fast.delay)
  assert.ok(slow.delay + slow.duration < 180)
  assert.ok(slow.duration > fast.duration)
})

test('越过弧线中心后保留实际进度，快速滚动也不会跳过折叠', () => {
  assert.equal(gesture(0, [500]).to, 500)
  assert.equal(gesture(end, [420]).to, 420)
  assert.equal(gesture(500, [502]).to, 502)
  assert.equal(gesture(378, [375]).to, 375)
  assert.equal(gesture(0, [490, 510, 520], 290).to, 520)
  assert.equal(gesture(0, [310, 420, 520], 16).to, 520)
})

test('打断自动归位后，前一段的方向和速度不影响下一步', () => {
  const motion = createHeroSettle(0)
  motion.record(160, 10)
  motion.reset(300)
  motion.record(290, 390)
  const fresh = createHeroSettle(300)
  fresh.record(290, 390)
  assert.deepEqual(motion.plan(end), fresh.plan(end))
  assert.equal(motion.plan(end).offset, 0)
})

test('归位途中再向下滚两像素，也不能退回开场', () => {
  const motion = createHeroSettle(0)
  motion.record(434, 0)
  assert.equal(motion.plan(end).offset, 26)
  motion.reset(434)
  motion.record(436, 420)
  assert.equal(motion.plan(end).offset, 0)
  assert.equal(gesture(0, [3]).to, 3)
  assert.equal(gesture(0, [100, 102]).to, 102)
  assert.equal(gesture(980, [982]).to, 982)
  assert.equal(gesture(20, [18]).to, 18)
})

test('大屏上照片最多偏移 32 像素', () => {
  const motion = createHeroSettle(0)
  motion.record(887, 0)
  assert.equal(motion.plan(2000).offset, 0)
  motion.record(888, 20)
  assert.equal(motion.plan(2000).offset, 32)
})

test('继续或反向滚动时照片立即跟手，已有偏移逐步消失', () => {
  for (const offset of [-32, -6, 0, 6, 32]) {
    for (const delta of [-150, -4, -1, 1, 4, 150]) {
      const next = releaseOffset(offset, delta)
      const ratio = (delta + next - offset) / delta
      assert.ok(ratio >= .75 && ratio <= 1.25)
      assert.ok(Math.abs(next) <= Math.abs(offset))
      if (Math.abs(delta) >= 128) assert.ok(next === 0)
    }
  }
})

test('从任意位置滚动，停靠不会反向，也不会超过手势本身的距离', () => {
  for (let y = 1; y < end; y++) {
    for (const step of [1, 3, 6, 100]) {
      const down = gesture(Math.max(0, y - step), [y]).to - y
      const up = y - gesture(Math.min(end, y + step), [y]).to
      assert.ok(down >= 0 && down <= Math.min(step, 30))
      assert.ok(up >= 0 && up <= Math.min(step, 30))
    }
  }
})

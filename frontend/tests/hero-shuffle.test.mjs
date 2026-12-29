import assert from 'node:assert/strict'
import { test } from 'node:test'
import { shuffleDealDelay, shuffleFollowerPose, shuffleMainPose } from '../src/features/landing/heroShuffle.ts'

const BASE_MAIN = {
  boxWidth: 1440,
  boxHeight: 900,
  stacked: false,
  parentScale: 1,
}

test('主卡在 progress = 0 时完全衔接开场坐标、角度与尺寸', () => {
  for (let index = 0; index < 7; index++) {
    const offset = index - 3
    const startX = -300 + index * 100
    const startY = -120 + (index % 2 ? 80 : -60)
    const startSize = 90 + index * 7
    const startTilt = -12 + index * 4
    const endX = offset * 180
    const endY = -20
    const endSize = 160 + Math.abs(offset) * 18
    const facing = -12 * offset
    const dealDelay = shuffleDealDelay(index, offset, 0.055)
    const pose = shuffleMainPose({
      ...BASE_MAIN,
      progress: 0,
      dealDelay,
      index,
      offset,
      startX,
      startY,
      startSize,
      startTilt,
      endX,
      endY,
      endSize,
      facing,
    })
    assert.equal(pose.x, startX)
    assert.equal(pose.y, startY)
    assert.equal(pose.roll, startTilt)
    assert.equal(pose.yaw, 0)
    assert.equal(pose.size, startSize)
    assert.equal(pose.align, 0)
  }
})

test('主卡中段呈现洗牌交错、扇面倾斜与三维翻折，且相邻帧连续', () => {
  const delays = Array.from({ length: 7 }, (_, i) => shuffleDealDelay(i, i - 3, 0.02))
  assert.ok(delays[2] < delays[0] && delays[4] < delays[6], '偶数组中心先于外侧')
  assert.ok(delays[3] < delays[1] && delays[3] < delays[5], '奇数组中心先于外侧')
  assert.ok(delays[1] > delays[2] && delays[5] > delays[4], '奇偶交错错开')
  assert.ok(Math.max(...delays) <= 0.071)

  const evenMid = shuffleMainPose({
    ...BASE_MAIN,
    progress: 0.2,
    dealDelay: shuffleDealDelay(2, -1, 0),
    index: 2,
    offset: -1,
    startX: -120,
    startY: 0,
    startSize: 120,
    startTilt: 0,
    endX: -180,
    endY: 0,
    endSize: 165,
    facing: 12,
  })
  const oddMid = shuffleMainPose({
    ...BASE_MAIN,
    progress: 0.2,
    dealDelay: shuffleDealDelay(3, 0, 0),
    index: 3,
    offset: 0,
    startX: -120,
    startY: 0,
    startSize: 120,
    startTilt: 0,
    endX: -180,
    endY: 0,
    endSize: 165,
    facing: 12,
  })
  assert.notEqual(evenMid.roll, 0)
  assert.notEqual(evenMid.yaw, 0)
  assert.notEqual(oddMid.yaw, 0)
  assert.ok(evenMid.yaw * oddMid.yaw < 0, '奇偶两组应朝相反方向错开倾角')
  assert.ok(Math.abs(evenMid.y - oddMid.y) > 10, '奇偶两组中段应有明显纵向错层')

  for (let index = 0; index < 7; index++) {
    const offset = index - 3
    const dealDelay = shuffleDealDelay(index, offset, 0.055)
    let previous = shuffleMainPose({
      ...BASE_MAIN,
      progress: 0,
      dealDelay,
      index,
      offset,
      startX: offset * 90,
      startY: 80,
      startSize: 120,
      startTilt: 10,
      endX: offset * 180,
      endY: 0,
      endSize: 170,
      facing: -12 * offset,
    })
    for (let step = 1; step <= 43; step++) {
      const progress = step * 0.01
      const next = shuffleMainPose({
        ...BASE_MAIN,
        progress,
        dealDelay,
        index,
        offset,
        startX: offset * 90,
        startY: 80,
        startSize: 120,
        startTilt: 10,
        endX: offset * 180,
        endY: 0,
        endSize: 170,
        facing: -12 * offset,
      })
      assert.ok(Math.hypot(next.x - previous.x, next.y - previous.y) < 35)
      assert.ok(Math.abs(next.roll - previous.roll) < 6)
      assert.ok(Math.abs(next.yaw - previous.yaw) < 10)
      previous = next
    }
  }
})

test('随行卡在 progress = 0 保持原位，中段按序扇形收拢并淡出，0.43 前全部隐藏', () => {
  const count = 4
  for (let slot = 0; slot < count; slot++) {
    const start = shuffleFollowerPose({
      progress: 0,
      offset: 3,
      slot,
      count,
      itemDelay: 0.055,
      startX: -200 + slot * 40,
      startY: 90,
      startScale: 0.65,
      startTilt: -8,
      itemWidth: 130,
      parentX: 0,
      parentY: 0,
      parentSize: 160,
      baseAlpha: 0.4,
      solid: 0,
    })
    assert.equal(start.hidden, false)
    assert.equal(start.x, -200 + slot * 40)
    assert.equal(start.y, 90)
    assert.equal(start.roll, -8)
    assert.equal(start.scale, 0.65)
    assert.equal(start.alpha, 0.4)
  }

  // 验证按 slot 顺序依次收拢并在隐藏前先平滑淡出
  const hideTimes = []
  for (let slot = 0; slot < count; slot++) {
    let lastVisibleAlpha = 1
    let hiddenAt = -1
    for (let i = 0; i <= 430; i++) {
      const progress = i / 1000
      const fp = shuffleFollowerPose({
        progress,
        offset: 3,
        slot,
        count,
        itemDelay: 0.055,
        startX: 50,
        startY: 40,
        startScale: 0.7,
        startTilt: 6,
        itemWidth: 130,
        parentX: 120,
        parentY: 0,
        parentSize: 170,
        baseAlpha: 1,
        solid: 1,
      })
      if (fp.hidden) {
        hiddenAt = progress
        break
      }
      lastVisibleAlpha = fp.alpha
    }
    assert.ok(hiddenAt > 0 && hiddenAt < 0.43, `slot ${slot} 隐藏时机应早于 0.43，实际 ${hiddenAt}`)
    assert.ok(lastVisibleAlpha < 0.05, `slot ${slot} 隐藏前应淡出，实际 ${lastVisibleAlpha}`)
    hideTimes.push(hiddenAt)
  }
  for (let i = 1; i < hideTimes.length; i++) {
    assert.ok(hideTimes[i] > hideTimes[i - 1], '随行卡应按 slot 顺序依次收进')
  }
})

test('0.425 与 0.43 处所有主卡精确落位，所有随行卡已隐藏', () => {
  for (const progress of [0.425, 0.43]) {
    for (let index = 0; index < 7; index++) {
      const offset = index - 3
      const endX = offset * 200
      const endY = -12
      const endSize = 154 + offset * offset * 8
      const facing = -12 * offset
      const dealDelay = shuffleDealDelay(index, offset, 0.055)
      const pose = shuffleMainPose({
        ...BASE_MAIN,
        progress,
        dealDelay,
        index,
        offset,
        startX: offset * 70,
        startY: 140,
        startSize: 95,
        startTilt: 14,
        endX,
        endY,
        endSize,
        facing,
      })
      assert.ok(Math.abs(pose.x - endX) < 1e-9)
      assert.ok(Math.abs(pose.y - endY) < 1e-9)
      assert.ok(Math.abs(pose.roll) < 1e-9)
      assert.ok(Math.abs(pose.yaw - facing) < 1e-9)
      assert.ok(Math.abs(pose.size - endSize) < 1e-9)
      assert.equal(pose.align, 1)
    }

    for (let offset = -3; offset <= 3; offset++) {
      for (let slot = 0; slot < 6; slot++) {
        const fp = shuffleFollowerPose({
          progress,
          offset,
          slot,
          count: 6,
          itemDelay: 0.055,
          startX: 0,
          startY: 0,
          startScale: 0.7,
          startTilt: 0,
          itemWidth: 130,
          parentX: 0,
          parentY: 0,
          parentSize: 160,
          baseAlpha: 1,
          solid: 1,
        })
        assert.equal(fp.hidden, true)
      }
    }
  }
})

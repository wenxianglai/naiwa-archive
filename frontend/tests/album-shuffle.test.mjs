import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  cardShufflePose,
  cardSwitchShufflePose,
  computeStackRanks,
  formatCardTransform,
  interpolateCardPose,
  normalizeAngle,
  ringCardPose,
  SHUFFLE_CUT_MS,
  SHUFFLE_CYCLE_MS,
  SHUFFLE_GATHER_MS,
  SHUFFLE_HOLD_MS,
  SHUFFLE_RIFFLE_MS,
  SWITCH_GATHER_MS,
  SWITCH_SHUFFLE_MS,
  SWITCH_SWAP_MS,
} from '../src/features/landing/albumShuffle.ts'

const CARD_COUNT = 10
const DEPTH = 372
const CARD_WIDTH = 196

test('周期起点与终点严格还原圆环基准姿态', () => {
  const ringAngle = -137
  const ranks = computeStackRanks(CARD_COUNT, ringAngle)
  for (let i = 0; i < CARD_COUNT; i++) {
    const rest = ringCardPose(i, CARD_COUNT, DEPTH)
    const startPose = cardShufflePose({
      index: i,
      rank: ranks[i],
      cardCount: CARD_COUNT,
      ringAngle,
      depth: DEPTH,
      cardWidth: CARD_WIDTH,
      elapsedMs: 0,
    })
    const endPose = cardShufflePose({
      index: i,
      rank: ranks[i],
      cardCount: CARD_COUNT,
      ringAngle,
      depth: DEPTH,
      cardWidth: CARD_WIDTH,
      elapsedMs: SHUFFLE_CYCLE_MS,
    })
    assert.deepEqual(startPose, rest)
    assert.deepEqual(endPose, rest)
  }
})

test('任意圆环转角下合拢叠牌都沿最短路径正对观众，并按 rank 依次叠深', () => {
  for (const ringAngle of [0, -90, -180, 217, -315]) {
    const ranks = computeStackRanks(CARD_COUNT, ringAngle)
    const sorted = Array.from({ length: CARD_COUNT }, (_, i) => i).sort((a, b) => ranks[a] - ranks[b])
    const zByRank = []

    for (const index of sorted) {
      const rest = ringCardPose(index, CARD_COUNT, DEPTH)
      const stacked = cardShufflePose({
        index,
        rank: ranks[index],
        cardCount: CARD_COUNT,
        ringAngle,
        depth: DEPTH,
        cardWidth: CARD_WIDTH,
        elapsedMs: SHUFFLE_GATHER_MS,
      })
      assert.ok(
        Math.abs(normalizeAngle(stacked.orbitYaw + ringAngle)) < 1e-6,
        `ringAngle=${ringAngle} card=${index} 未正对观众`,
      )
      assert.ok(
        Math.abs(stacked.orbitYaw - rest.orbitYaw) <= 180 + 1e-6,
        `ringAngle=${ringAngle} card=${index} 未走最短角路径`,
      )
      zByRank.push(stacked.z)
    }

    for (let r = 1; r < zByRank.length; r++) {
      assert.ok(zByRank[r] < zByRank[r - 1], `rank=${r} 的 z 应小于前一张`)
    }
  }
})

test('交错洗牌阶段将奇偶两组牌分向左右两侧', () => {
  const ranks = computeStackRanks(CARD_COUNT, 0)
  const holdEnd = SHUFFLE_GATHER_MS + SHUFFLE_HOLD_MS
  const splitTime = holdEnd + SHUFFLE_RIFFLE_MS * 0.40
  for (let i = 0; i < CARD_COUNT; i++) {
    const stacked = cardShufflePose({
      index: i,
      rank: ranks[i],
      cardCount: CARD_COUNT,
      ringAngle: 0,
      depth: DEPTH,
      cardWidth: CARD_WIDTH,
      elapsedMs: SHUFFLE_GATHER_MS,
    })
    const held = cardShufflePose({
      index: i,
      rank: ranks[i],
      cardCount: CARD_COUNT,
      ringAngle: 0,
      depth: DEPTH,
      cardWidth: CARD_WIDTH,
      elapsedMs: SHUFFLE_GATHER_MS + SHUFFLE_HOLD_MS * 0.5,
    })
    assert.deepEqual(held, stacked, `卡片 ${i} 在叠牌停顿阶段应保持静止`)
    const pose = cardShufflePose({
      index: i,
      rank: ranks[i],
      cardCount: CARD_COUNT,
      ringAngle: 0,
      depth: DEPTH,
      cardWidth: CARD_WIDTH,
      elapsedMs: splitTime,
    })
    if (ranks[i] % 2 === 0) {
      assert.ok(pose.x < -50, `偶数位 rank=${ranks[i]} 应向左分开，实际 ${pose.x}`)
    } else {
      assert.ok(pose.x > 50, `奇数位 rank=${ranks[i]} 应向右分开，实际 ${pose.x}`)
    }
  }
})

test('过手切牌阶段在发回圆环前交换前后半叠的 Z 顺序', () => {
  const ranks = computeStackRanks(CARD_COUNT, 0)
  const afterRiffle = SHUFFLE_GATHER_MS + SHUFFLE_HOLD_MS + SHUFFLE_RIFFLE_MS
  const afterCut = afterRiffle + SHUFFLE_CUT_MS
  const half = Math.floor(CARD_COUNT / 2)

  // 找到 riffleSlot 为 0（最前）和 half（后半叠首张）的卡片
  const frontIndex = ranks.findIndex((r) => Math.min(CARD_COUNT - 1, Math.floor(r / 2) * 2 + (1 - (r % 2))) === 0)
  const backIndex = ranks.findIndex((r) => Math.min(CARD_COUNT - 1, Math.floor(r / 2) * 2 + (1 - (r % 2))) === half)

  const frontBefore = cardShufflePose({
    index: frontIndex, rank: ranks[frontIndex], cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: afterRiffle,
  })
  const backBefore = cardShufflePose({
    index: backIndex, rank: ranks[backIndex], cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: afterRiffle,
  })
  assert.ok(frontBefore.z > backBefore.z, '切牌前前半叠应在最前')

  const frontAfter = cardShufflePose({
    index: frontIndex, rank: ranks[frontIndex], cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: afterCut - 0.01,
  })
  const backAfter = cardShufflePose({
    index: backIndex, rank: ranks[backIndex], cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: afterCut - 0.01,
  })
  assert.ok(backAfter.z > frontAfter.z, '切牌后原后半叠应翻到最前')
})

test('interpolateCardPose 与 formatCardTransform 在还原终点精确一致', () => {
  const from = { orbitYaw: 18, x: 42, y: -12, z: 220, cardYaw: -15, roll: 9 }
  const to = ringCardPose(2, CARD_COUNT, DEPTH)
  assert.deepEqual(interpolateCardPose(from, to, 0), from)
  assert.deepEqual(interpolateCardPose(from, to, 1), to)
  const mid = interpolateCardPose(from, to, 0.5)
  assert.ok(Math.abs(mid.x - 21) < 1e-12)
  assert.ok(formatCardTransform(to).includes('rotateY(72.000deg)'))
})

test('cardSwitchShufflePose 起点终点连续，叠牌正对观众，切图点分向两侧且支持反向与中途接续', () => {
  for (const ringAngle of [0, -120, 217]) {
    const ranks = computeStackRanks(CARD_COUNT, ringAngle)
    const sorted = Array.from({ length: CARD_COUNT }, (_, i) => i).sort((a, b) => ranks[a] - ranks[b])
    for (const index of sorted) {
      const rest = ringCardPose(index, CARD_COUNT, DEPTH)
      const start = cardSwitchShufflePose({
        index, rank: ranks[index], cardCount: CARD_COUNT,
        ringAngle, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: 0,
      })
      const end = cardSwitchShufflePose({
        index, rank: ranks[index], cardCount: CARD_COUNT,
        ringAngle, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: SWITCH_SHUFFLE_MS,
      })
      assert.deepEqual(start, rest)
      assert.deepEqual(end, rest)

      const stacked = cardSwitchShufflePose({
        index, rank: ranks[index], cardCount: CARD_COUNT,
        ringAngle, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: SWITCH_GATHER_MS,
      })
      assert.ok(
        Math.abs(normalizeAngle(stacked.orbitYaw + ringAngle)) < 1e-6,
        `切换叠牌 ringAngle=${ringAngle} card=${index} 未正对观众`,
      )
    }
  }

  const ranks = computeStackRanks(CARD_COUNT, 0)
  const frontIdx = ranks.indexOf(0)
  const nextIdx = ranks.indexOf(1)
  const fwd0 = cardSwitchShufflePose({
    index: frontIdx, rank: 0, cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: SWITCH_SWAP_MS, direction: 1,
  })
  const fwd1 = cardSwitchShufflePose({
    index: nextIdx, rank: 1, cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: SWITCH_SWAP_MS, direction: 1,
  })
  const bwd0 = cardSwitchShufflePose({
    index: frontIdx, rank: 0, cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: SWITCH_SWAP_MS, direction: -1,
  })
  assert.ok(fwd0.x < -50 && fwd1.x > 50, `正向切图时刻应左右分开: ${fwd0.x}, ${fwd1.x}`)
  assert.ok(bwd0.x > 50, `反向切图时刻分堆方向应翻转: ${bwd0.x}`)

  const customFrom = { orbitYaw: 25, x: 80, y: -20, z: 240, cardYaw: -18, roll: 12 }
  const resumed = cardSwitchShufflePose({
    index: frontIdx, rank: 0, cardCount: CARD_COUNT,
    ringAngle: 0, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: 0, fromPose: customFrom,
  })
  assert.deepEqual(resumed, customFrom)
})

test('60 FPS 逐帧采样下空闲洗牌与切换洗牌均连续无跳变', () => {
  const ringAngle = -73
  const ranks = computeStackRanks(CARD_COUNT, ringAngle)
  const cases = [
    ['空闲洗牌', SHUFFLE_CYCLE_MS, cardShufflePose],
    ['切换洗牌', SWITCH_SHUFFLE_MS, cardSwitchShufflePose],
  ]

  for (const [name, totalMs, poseFn] of cases) {
    for (let i = 0; i < CARD_COUNT; i++) {
      let prev = poseFn({
        index: i, rank: ranks[i], cardCount: CARD_COUNT,
        ringAngle, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: 0,
      })
      for (let t = 16; t <= totalMs; t += 16) {
        const curr = poseFn({
          index: i, rank: ranks[i], cardCount: CARD_COUNT,
          ringAngle, depth: DEPTH, cardWidth: CARD_WIDTH, elapsedMs: t,
        })
        assert.ok(Math.abs(curr.orbitYaw - prev.orbitYaw) < 28, `${name} card=${i} t=${t} orbitYaw 跳变`)
        assert.ok(Math.abs(curr.x - prev.x) < 32, `${name} card=${i} t=${t} x 跳变: ${curr.x - prev.x}`)
        assert.ok(Math.abs(curr.y - prev.y) < 16, `${name} card=${i} t=${t} y 跳变: ${curr.y - prev.y}`)
        assert.ok(Math.abs(curr.z - prev.z) < 36, `${name} card=${i} t=${t} z 跳变: ${curr.z - prev.z}`)
        assert.ok(Math.abs(curr.roll - prev.roll) < 6, `${name} card=${i} t=${t} roll 跳变: ${curr.roll - prev.roll}`)
        prev = curr
      }
    }
  }
})

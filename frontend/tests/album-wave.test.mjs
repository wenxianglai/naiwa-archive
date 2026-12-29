import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createWaveState, stepWave, tickRowPos, tickVisual, tickWaveWeight } from '../src/features/landing/albumWave.ts'

test('静止时波峰左右对称，并在半径外归零', () => {
  const state = createWaveState(2)
  assert.equal(tickWaveWeight(2, state), 1)
  assert.equal(tickWaveWeight(2 - 0.78, state), 0)
  assert.equal(tickWaveWeight(2 + 0.78, state), 0)
  assert.equal(tickWaveWeight(0, state), 0)
  assert.equal(tickWaveWeight(4, state), 0)

  const left = tickWaveWeight(2 - 0.35, state)
  const right = tickWaveWeight(2 + 0.35, state)
  assert.ok(left > 0.2 && left < 0.8)
  assert.ok(Math.abs(left - right) < 1e-12)

  // 居中行坐标映射
  assert.equal(tickRowPos(4, 9), 0)
  assert.equal(tickRowPos(13, 9), 1)
})

test('tickVisual 将缩放与透明度严格限制在合理区间', () => {
  const low = tickVisual(-1)
  assert.deepEqual(low, { scaleX: 0.28, scaleY: 1, opacity: 0.18 })

  const high = tickVisual(2)
  assert.deepEqual(high, { scaleX: 1, scaleY: 3, opacity: 1 })

  const mid = tickVisual(0.5)
  assert.ok(mid.scaleX > 0.28 && mid.scaleX < 1)
  assert.ok(mid.scaleY > 1 && mid.scaleY < 3)
  assert.ok(mid.opacity > 0.18 && mid.opacity < 1)
})

test('弹簧从第 0 行平滑收敛到第 4 行，并钳制异常 dt', () => {
  const state = createWaveState(0)
  let elapsed = 0
  let moving = true
  // 模拟首帧异常大 dt（例如标签页切回）
  moving = stepWave(state, 4, null, 2)
  assert.ok(Number.isFinite(state.pos) && Number.isFinite(state.vel))
  assert.ok(state.pos < 4)
  elapsed += 0.05

  while (moving && elapsed < 1.2) {
    moving = stepWave(state, 4, null, 1 / 60)
    elapsed += 1 / 60
  }

  assert.equal(moving, false)
  assert.equal(state.pos, 4)
  assert.equal(state.vel, 0)
  assert.ok(elapsed <= 0.7, `期望 700ms 内停稳，实际 ${Math.round(elapsed * 1000)}ms`)
})

test('中途换向时从当前位置连续折返，不瞬移', () => {
  const state = createWaveState(0)
  for (let i = 0; i < 6; i++) stepWave(state, 4, null, 1 / 60)
  const before = state.pos
  assert.ok(before > 0.3 && before < 3.5)

  stepWave(state, 1, null, 1 / 60)
  assert.ok(Math.abs(state.pos - before) < 0.35, '换向第一帧不应跳变')

  let moving = true
  let steps = 0
  while (moving && steps < 120) {
    moving = stepWave(state, 1, null, 1 / 60)
    steps++
  }
  assert.equal(moving, false)
  assert.equal(state.pos, 1)
})

test('高速移动时后侧拖尾更宽并出现轻微尾波', () => {
  const state = createWaveState(2)
  state.vel = 8 // 向大行号方向高速运动

  const behind = tickWaveWeight(2 - 0.55, state)
  const ahead = tickWaveWeight(2 + 0.55, state)
  assert.ok(behind > ahead, `后侧 ${behind} 应大于前侧 ${ahead}`)

  const wake = tickWaveWeight(2 - 1.0, state)
  assert.ok(wake > 0.05 && wake < 0.15, `尾波权重应在柔和区间内，实际 ${wake}`)
})

test('悬停涟漪轻柔提示目标行且不压过主波峰', () => {
  const state = createWaveState(4)
  let moving = true
  for (let i = 0; i < 40 && moving; i++) {
    moving = stepWave(state, 4, 2, 1 / 60)
  }

  const hoverWeight = tickWaveWeight(2, state)
  const mainWeight = tickWaveWeight(4, state)
  assert.ok(hoverWeight > 0.3 && hoverWeight <= 0.45, `悬停权重实际 ${hoverWeight}`)
  assert.equal(mainWeight, 1)

  // 移开悬停后逐渐归零
  for (let i = 0; i < 80; i++) stepWave(state, 4, null, 1 / 60)
  assert.equal(state.hoverMix, 0)
  assert.equal(tickWaveWeight(2, state), 0)
})

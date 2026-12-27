import assert from 'node:assert/strict'
import { test } from 'node:test'
import { followAnchor, followPhotos, turnOffset, wheelInterval } from '../src/features/landing/heroFollow.ts'
import { releaseOffset } from '../src/features/landing/heroSettle.ts'

test('滚轮一格分多帧到达，正常帧率下耗时一致', () => {
  for (const fps of [60, 120, 144]) {
    const sample = followPhotos(0, 110, 0, 110, 0)
    let previous = 0
    for (let i = 1; i <= fps; i++) {
      const time = i * 1000 / fps
      const { value, velocity } = sample(time)
      assert.ok(value > 0 && value >= previous && value - previous < 15)
      if (time >= 120) assert.ok(value >= 90)
      if (time >= 160) assert.ok(value >= 107)
      if (time < 320) assert.ok(value < 110 && velocity > 0)
      if (time >= 340) assert.deepEqual({ value, velocity }, { value: 110, velocity: 0 })
      previous = value
    }
  }
})

test('慢滚每格有足够的中间帧，刷新率翻倍时动作时长不变', () => {
  // 只统计相当于 60 Hz 下每帧至少移动 0.4 像素的帧，避免把几乎静止的尾段算进去。
  for (const fps of [60, 120, 144]) {
    for (const [step, minMs] of [[12, 110], [-26, 150], [110, 190]]) {
      let pose = { value: 0, velocity: 0 }
      for (let i = 1; i <= 3; i++) {
        const sample = followPhotos(pose.value, i * step, pose.velocity, step, 0, i === 1 ? Infinity : 245)
        let frames = 0
        for (let f = 1; f * 1000 / fps < 245; f++) {
          const next = sample(f * 1000 / fps)
          if (Math.abs(next.value - pose.value) * fps >= 24) frames++
          pose = next
        }
        assert.ok(frames * 1000 / fps >= minMs, `${fps} Hz，步长 ${step}，第 ${i} 格只有 ${frames} 帧`)
        pose = sample(245)
      }
    }
  }
})

test('第一格没有历史节奏，下一格来到前仍在移动，接手时位置和速度连续', () => {
  for (const step of [12, -26, 80, 110, -110, 150]) {
    for (const gap of [180, 235, 270, 300, 320]) {
      const first = followPhotos(0, step, 0, step, 0)
      let pose = first(0)
      for (let t = 5; t <= gap; t += 5) {
        const next = first(t)
        assert.ok((next.value - pose.value) * step > 0)
        assert.ok((step - next.value) * step > 0)
        if (t >= 160 && Math.abs(step) <= 110) assert.ok(Math.abs(step - next.value) <= 3)
        pose = next
      }
      assert.ok(Math.abs(pose.velocity) > .003)
      const second = followPhotos(pose.value, 2 * step, pose.velocity, step, gap, gap)
      assert.deepEqual(second(gap), pose)
      assert.ok((second(gap + 16).value - pose.value) * step > 0)
      assert.deepEqual(second(2 * gap + 20), { value: 2 * step, velocity: 0 })
      const reverse = followPhotos(pose.value, 0, pose.velocity, -step, gap, gap, true)
      assert.ok((reverse(gap + 8).value - pose.value) * step < 0)
    }
  }
})

test('单格到达开场或分类边界时不额外等待下一格', () => {
  for (const step of [-110, 110]) {
    const sample = followPhotos(110, 110 + step, 0, step, 0, Infinity, false, true)
    for (let t = 16; t <= 192; t += 16) sample(t)
    assert.deepEqual(sample(192), { value: 110 + step, velocity: 0 })
  }
})

test('分类前最后一格从上一帧的速度接手，遇到慢帧也不跳到终点', () => {
  for (const gap of [90, 170, 245]) {
    const first = followPhotos(993, 1103, 0, 110, 0, Infinity, false, false, 1222)
    for (let t = 8; t < gap; t += 8) first(t)
    let pose = first(gap)
    if (gap === 170) {
      assert.ok(pose.value > 1090 && pose.value < 1103)
      assert.ok(pose.velocity > .2, '下一格前照片已经停下')
    }
    const close = followPhotos(pose.value, 1222, pose.velocity, 119, gap, gap, false, true, 1222)
    assert.deepEqual(close(gap), pose)
    for (let t = 16; t <= 288; t += 16) {
      if (t === 32 || t === 48) continue
      const next = close(gap + t)
      assert.ok(next.value >= pose.value && next.value <= 1222)
      assert.ok(next.value - pose.value < 21, '慢帧后仍应逐帧合拢')
      pose = next
    }
    assert.deepEqual(pose, { value: 1222, velocity: 0 })
  }
})

test('一把滚到分类时，七张照片在弧线中持续移动多帧，最后收进圆环', () => {
  for (const fps of [30, 60, 120]) {
    const distance = 1170
    const sample = followPhotos(0, distance, 0, distance, 0)
    let previous = 0
    let rowFrames = 0
    for (let i = 1; i <= fps * 1.2; i++) {
      const { value } = sample(i * 1000 / fps)
      if (previous < distance) assert.ok(value > previous && value - previous < 55)
      if (value >= distance * .36 && value <= distance * .53) rowFrames++
      previous = value
    }
    assert.ok(rowFrames >= Math.floor(fps * .11))
    assert.equal(previous, distance)
  }
})

test('滚动条已到分类时，快滚的照片立即跟进并及时停稳', () => {
  const distance = 1209
  for (const fps of [60, 120, 144]) {
    for (const firstStep of [0, 70, 604]) {
      const { value, velocity } = followPhotos(0, firstStep, 0, firstStep, 0)(16)
      const sample = followPhotos(value, distance, velocity, distance - firstStep, 0, firstStep ? 16 : Infinity, false, true)
      let pose = { value, velocity }
      for (let frame = 1; frame <= Math.ceil(fps * .72); frame++) {
        const t = frame * 1000 / fps
        const next = sample(t)
        assert.ok(next.value >= pose.value && next.value <= distance)
        if (t >= 150) assert.ok(next.value >= distance * .18, '起步太慢')
        if (t >= 300) assert.ok(next.value >= distance * .42, '弧线出现太晚')
        if (t >= 500) assert.ok(next.value >= distance * .73, '卷入圆环时落后太多')
        pose = next
      }
      assert.deepEqual(pose, { value: distance, velocity: 0 })
    }
  }
})

test('快滚分成多次输入时，照片保持当前速度接手，正反向都留够时间经过弧线和折叠', () => {
  const distance = 1209
  for (const direction of [1, -1]) {
    for (const [gap, steps] of [[16, [70, 1139]], [32, [604, 605]], [64, [950, 120, 139]]]) {
      let target = direction > 0 ? 0 : distance
      let pose = { value: target, velocity: 0 }
      let cadence = Infinity
      let row = 0
      let fold = 0
      for (const [i, step] of steps.entries()) {
        target += direction * step
        const last = i === steps.length - 1
        if (i) cadence = wheelInterval(cadence, gap, steps[i - 1], step)
        const sample = followPhotos(pose.value, target, pose.velocity, direction * step, 0, cadence, false, last)
        if (i) assert.ok(Math.abs(sample(0).velocity - pose.velocity) < 1e-9)
        for (let t = 16; t <= (last ? 1200 : gap); t += 16) {
          const next = sample(t)
          assert.ok((next.value - pose.value) * direction >= 0)
          if (next.value >= distance * .36 && next.value < distance * .53) row += 16
          if (next.value >= distance * .53 && next.value < distance * .9) fold += 16
          pose = next
        }
      }
      assert.ok(fold >= 200, `${steps} 折叠只有 ${fold} 毫秒`)
      assert.ok(row >= 80, `${steps} 弧线只有 ${row} 毫秒`)
      assert.deepEqual(pose, { value: target, velocity: 0 })
    }
  }
})

test('点击锚点时原生滚动跳过弧线，画面仍逐帧经过弧线，正反向都不超过页面位置', () => {
  for (const [from, to] of [[0, 1170], [1170, 0], [540, 1170]]) {
    const sample = followAnchor(from, to, 0)
    let previous = from
    let rowFrames = 0
    for (let t = 16; t <= 1200; t += 16) {
      const scroll = from + (to - from) * Math.min(1, (t / 190) ** 3)
      const value = sample(t, scroll)
      assert.ok((value - previous) * (to - from) >= 0)
      assert.ok((scroll - value) * (to - from) >= 0)
      assert.ok(Math.abs(value - previous) < 35)
      if (value > 1170 * .36 && value < 1170 * .53) rowFrames++
      previous = value
    }
    if (from !== 540) assert.ok(rowFrames >= 7)
    assert.equal(previous, to)
  }
})

test('照片还在收拢时点击首页，从当前画面折返，不跳到滚动条的位置', () => {
  const sample = followAnchor(340, 0, 0, 980)
  assert.equal(sample(0, 980), 340)
  const first = sample(16, 950)
  assert.ok(first < 340 && first > 320)
  for (let t = 32; t <= 600; t += 16) sample(t, Math.max(0, 980 - 3 * t))
  assert.equal(sample(610, 0), 0)
})

test('进入分类持续掉帧时，照片仍及时合拢，不把剩余动画拖到下一次滚动', () => {
  for (const interval of [50, 70, 85]) {
    const distance = 1216
    const sample = followPhotos(0, distance, 0, distance, 0, Infinity, false, true)
    const anchor = followAnchor(0, distance, 0)
    let anchored = 0
    let previous = 0
    let row = false
    for (let time = interval; time <= 950; time += interval) {
      const { value } = sample(time)
      anchored = anchor(time, distance)
      assert.ok(value >= previous && value - previous < distance * .14)
      if (value >= distance * .36 && value <= distance * .53) row = true
      previous = value
    }
    assert.ok(row)
    assert.equal(previous, distance)
    assert.equal(anchored, distance)
  }
})

test('长滑丢帧后逐渐追上，不在下一帧补完所有位移', () => {
  const sample = followPhotos(0, 1170, 0, 1170, 0)
  sample(16)
  const late = sample(116)
  const next = sample(124)
  assert.ok(next.value > late.value && next.value - late.value < 20)
  for (let t = 132; t <= 1100; t += 8) sample(t)
  assert.equal(sample(1100).value, 1170)
})

test('单格遇到慢帧也不会一步走完三分之一', () => {
  const sample = followPhotos(0, 110, 0, 110, 0)
  let previous = 0
  for (let t = 40; t <= 360; t += 40) {
    const { value } = sample(t)
    assert.ok(value >= previous && value - previous < 26)
    if (t >= 240) assert.ok(110 - value < 3)
    previous = value
  }
  assert.equal(previous, 110)
})

test('连续丢帧时限制首帧跳幅，后续帧及时追上滚轮', () => {
  const sample = followPhotos(0, 110, 0, 110, 0)
  let previous = 0
  for (const time of [70, 140, 210, 280]) {
    const { value } = sample(time)
    assert.ok(value > previous && value - previous < 36)
    if (time === 70) assert.ok(value < 22)
    if (time === 210) assert.ok(value > 110 * .75)
    previous = value
  }
  assert.ok(110 - previous < 3)
  assert.deepEqual(sample(350), { value: 110, velocity: 0 })
})

test('首帧慢时也不会直接跳到终点', () => {
  const sample = followPhotos(100, 0, 0, -100, 10)
  assert.equal(sample(5).value, 100)
  const delayed = sample(240)
  assert.ok(delayed.value > 80 && delayed.value < 100)
  assert.deepEqual(sample(240), delayed)
  for (let i = 1; i <= 22; i++) sample(240 + i * 16)
  assert.deepEqual(sample(600), { value: 0, velocity: 0 })
})

test('连续滚动从当前进度和速度接续，反向后立即掉头', () => {
  const first = followPhotos(0, 110, 0, 110, 0)
  first(20)
  first(40)
  const pose = first(60)
  const forward = followPhotos(pose.value, 220, pose.velocity, 110, 60)
  assert.equal(forward(60).value, pose.value)
  assert.ok(Math.abs(forward(60).velocity - pose.velocity) < 1e-9)
  const reverse = followPhotos(pose.value, 0, pose.velocity, -110, 60, 60, true)
  assert.deepEqual(reverse(60).value, pose.value)
  assert.ok(reverse(60).velocity < 0)
  assert.ok(reverse(76).value < pose.value)
})

test('反向滚动小于上一格的剩余位移时，第一帧就折返，滚到边界时余差归零', () => {
  for (const sign of [-1, 1]) {
    const visual = 500 - sign * 70
    const step = -sign * 8
    const position = 500 + step
    const offset = turnOffset(visual, position, 0, step, 1000)
    const reverse = followPhotos(visual, position + offset, sign, step, 0, 40, true)
    assert.ok((reverse(8).value - visual) * sign < 0)
    for (let t = 16; t <= 80; t += 8) reverse(t)
    assert.deepEqual(reverse(96), { value: position + offset, velocity: 0 })
    assert.equal(Math.abs(releaseOffset(offset, -sign * 492, 492)), 0)
  }
})

test('收拢途中大幅折返，第一帧就掉头，沿原路平滑经过弧线', () => {
  const distance = 1170
  for (const fps of [30, 60, 120]) {
    for (const from of [720, 960, distance]) {
      const turn = followPhotos(from, 0, 1, -distance, 0, Infinity, true, true)
      const glide = followPhotos(from, 0, 0, -from, 0, Infinity, false, true)
      let previous = from
      let arc = 0
      for (let i = 1; i <= fps * 1.2; i++) {
        const time = i * 1000 / fps
        const { value } = turn(time)
        if (previous > 0) assert.ok(value < previous && previous - value < 55)
        assert.equal(value, glide(time).value)
        if (value >= distance * .36 && value <= distance * .53) arc++
        previous = value
      }
      assert.ok(arc >= Math.floor(fps * .1))
      assert.equal(previous, 0)
    }
  }
})

test('连续滚动按间隔分配位移，180 毫秒后最多剩 15%，没等到下一格就收住', () => {
  for (const step of [12, 26, 110, -110, -150]) {
    for (const interval of [80, 120, 180, 245, 280]) {
      const sample = followPhotos(0, step, 0, step, 0, interval)
      assert.ok(Math.abs(step - sample(180).value) <= Math.abs(step) * .15 + 1e-8)
      assert.ok(Math.abs(step - sample(interval).value) < Math.abs(step) * .05)
      assert.deepEqual(sample(interval + 20), { value: step, velocity: 0 })
      assert.deepEqual(sample(interval + 200), { value: step, velocity: 0 })
    }
  }
})

test('慢滚每格从上一格末速接续，主段保持匀速', () => {
  for (const [step, interval] of [[12, 230], [-26, 175], [110, 240], [-100, 280]]) {
    let pose = { value: 0, velocity: 0 }
    for (let i = 1; i <= 6; i++) {
      const sample = followPhotos(pose.value, step * i, pose.velocity, step, 0, interval)
      assert.equal(sample(0).value, pose.value)
      if (i > 1) assert.equal(sample(0).velocity, pose.velocity)
      assert.equal(sample(40).velocity, sample(70).velocity)
      pose = sample(interval)
      assert.ok(Math.abs(step * i - pose.value) < Math.abs(step) * .05)
    }
  }
})

test('连续推滚轮时，两格之间不会突然降到极低速度再猛冲', () => {
  for (const interval of [60, 100, 150, 185, 210, 235, 240]) {
    for (const step of [-110, 110]) {
      let pose = { value: 0, velocity: 0 }
      for (let i = 1; i <= 5; i++) {
        const sample = followPhotos(pose.value, i * step, pose.velocity, step, 0, i === 1 ? Infinity : interval)
        const speeds = []
        for (let t = 0; t <= interval; t++) speeds.push(Math.abs(sample(t).velocity))
        if (i >= 3) {
          assert.ok(Math.max(...speeds) < 3 * Math.min(...speeds), `间隔 ${interval} 毫秒，第 ${i} 格`)
        }
        pose = sample(interval)
      }
    }
  }
})

test('间隔轻微波动时平滑过渡，变速、停顿或反向后立即换节奏', () => {
  assert.equal(wheelInterval(200, 210, 80, 80), 203.5)
  assert.equal(wheelInterval(200, 90, 80, 80), 90)
  assert.equal(wheelInterval(200, 500, 80, 80), Infinity)
  assert.equal(wheelInterval(200, 165, 80, -80), Infinity)
  assert.equal(wheelInterval(200, 200, 80, 4), Infinity)
  assert.equal(wheelInterval(200, 200, 80, 60), Infinity)
  assert.equal(wheelInterval(180, 250, 80, 80), Infinity)
  const forward = followPhotos(0, 100, 0, 100, 0, 200)
  const pose = forward(80)
  const reverse = followPhotos(pose.value, 0, pose.velocity, -100, 80, 200, true)
  assert.ok(reverse(80).velocity < 0)
  for (let now = 88; now < 190; now += 8) assert.ok(reverse(now).value < pose.value)
  assert.deepEqual(reverse(190), { value: 0, velocity: 0 })
})

test('高速接近目标时不会越过它或回弹', () => {
  for (const to of [99, 100, 101]) {
    const sample = followPhotos(100, to, 20 * (to - 100), 2, 0)
    let gap = Math.abs(to - 100)
    for (let now = 0; now < 400; now += 8) {
      const { value } = sample(now)
      assert.ok(value >= Math.min(100, to) && value <= Math.max(100, to))
      assert.ok(Math.abs(to - value) <= gap)
      gap = Math.abs(to - value)
    }
    assert.equal(gap, 0)
  }
})

test('规律慢滚时两格之间持续向目标移动，不越过目标', () => {
  for (const [step, interval] of [[12, 230], [-26, 175], [110, 240], [-100, 280]]) {
    let pose = { value: 0, velocity: 0 }
    for (let i = 1; i <= 6; i++) {
      const target = step * i
      const sample = followPhotos(pose.value, target, pose.velocity, step, 0, interval)
      for (let t = 10; t < interval; t += 10) {
        const next = sample(t)
        assert.ok((next.value - pose.value) * step > 0)
        assert.ok((target - next.value) * step > 0)
        pose = next
      }
      pose = sample(interval)
      assert.ok(pose.velocity * step > 0)
    }
  }
})

test('加速成连续小步时，画面延迟不会随滚动距离累积', () => {
  let pose = { value: 0, velocity: 0 }
  for (let i = 1; i <= 120; i++) {
    const target = 8 * i
    const sample = followPhotos(pose.value, target, pose.velocity, 8, 0, 16)
    pose = sample(16)
    assert.ok(target - pose.value < 12 && target >= pose.value)
    if (i === 120) {
      sample(32)
      assert.deepEqual(sample(48), { value: target, velocity: 0 })
    }
  }
})

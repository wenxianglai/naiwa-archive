// 分类刻度尺的驻留波浪动画：每个刻度固定在原位，随波峰经过依次平滑舒展、加粗、变深，并带轻微尾波与悬停涟漪。

export interface WaveState {
  pos: number;
  vel: number;
  hover: number | null;
  hoverPos: number;
  hoverMix: number;
}

const STIFFNESS = 265;
const DAMPING = 25.5; // ζ ≈ 0.78，略微欠阻尼，波峰响应利落且柔和有弹性
const REST_RADIUS = 0.78;
const HOVER_RADIUS = 0.66;
const HOVER_STRENGTH = 0.42;

export function createWaveState(album: number): WaveState {
  return {
    pos: album,
    vel: 0,
    hover: null,
    hoverPos: album,
    hoverMix: 0,
  };
}

/** 将第 index 根刻度的位置映射到合集行坐标，使第 k 个合集的正中恰好为 k。 */
export function tickRowPos(index: number, perRow: number): number {
  return (index + 0.5) / perRow - 0.5;
}

/** 推进一帧波浪物理状态；返回 true 表示仍在运动，false 表示已完全静止。 */
export function stepWave(state: WaveState, target: number, hover: number | null, dt: number): boolean {
  const step = Math.min(Math.max(dt, 0), 0.05);

  const acc = (target - state.pos) * STIFFNESS - state.vel * DAMPING;
  state.vel += acc * step;
  state.pos += state.vel * step;

  let active = true;
  if (Math.abs(target - state.pos) < 0.0008 && Math.abs(state.vel) < 0.002) {
    state.pos = target;
    state.vel = 0;
    active = false;
  }

  state.hover = hover;
  const wantHover = hover !== null && hover !== target;
  if (wantHover) {
    if (state.hoverMix < 0.01) {
      state.hoverPos = hover;
    } else {
      state.hoverPos += (hover - state.hoverPos) * (1 - Math.exp(-18 * step));
    }
    state.hoverMix += (1 - state.hoverMix) * (1 - Math.exp(-14 * step));
    if (1 - state.hoverMix < 0.002 && Math.abs(hover - state.hoverPos) < 0.002) {
      state.hoverMix = 1;
      state.hoverPos = hover;
    } else {
      active = true;
    }
  } else {
    state.hoverMix += (0 - state.hoverMix) * (1 - Math.exp(-14 * step));
    if (state.hoverMix < 0.002) {
      state.hoverMix = 0;
    } else {
      active = true;
    }
  }

  return active;
}

/** 计算某个行坐标处的波浪权重（0..1），包含行进不对称波峰、尾波与悬停涟漪。 */
export function tickWaveWeight(rowPos: number, state: WaveState): number {
  const d = rowPos - state.pos;
  const absVel = Math.abs(state.vel);
  const speed = Math.min(1, absVel / 8);

  let radius = REST_RADIUS;
  let ripple = 0;
  if (absVel > 0.05) {
    const dir = Math.sign(state.vel);
    const trailing = d * dir < 0;
    radius = trailing ? REST_RADIUS + 0.34 * speed : REST_RADIUS - 0.06 * speed;

    if (speed > 0.05) {
      const trail = -d * dir;
      if (trail > 0.45 && trail < 1.55) {
        ripple = 0.11 * speed * Math.pow(Math.sin(((trail - 0.45) / 1.1) * Math.PI), 1.5);
      }
    }
  }

  const u = Math.min(1, Math.abs(d) / radius);
  const base = 0.5 * (1 + Math.cos(Math.PI * u));
  const primary = base * Math.sqrt(base);

  let hoverWeight = 0;
  if (state.hoverMix > 0.001) {
    const hu = Math.min(1, Math.abs(rowPos - state.hoverPos) / HOVER_RADIUS);
    const hb = 0.5 * (1 + Math.cos(Math.PI * hu));
    hoverWeight = HOVER_STRENGTH * state.hoverMix * hb * Math.sqrt(hb);
  }

  return Math.min(1, Math.max(primary + ripple, hoverWeight));
}

export function tickVisual(weight: number): { scaleX: number; scaleY: number; opacity: number } {
  const w = Math.min(1, Math.max(0, weight));
  return {
    scaleX: 0.28 + 0.72 * w,
    scaleY: 1 + 2 * w,
    opacity: 0.18 + 0.82 * w,
  };
}

// 弧线完整出现、停稳、开始卷起的位置，占开场滚动距离的比例。
export const ROW_START = .36;
export const ROW_REST = .46;
export const ROW_END = .53;

const SLOP = 5; // 忽略手指松开时几像素的回摆

// 停靠只调整照片。继续滚动时，每走 4 像素消去 1 像素偏移，正反方向都不会跳回去。
export function releaseOffset(offset: number, delta: number, room = Infinity) {
  // 快速折返时余差可能较大，最迟在滚到边界时消完。
  const rate = Math.max(.25, Math.abs(offset) / Math.max(1, room));
  return Math.sign(offset) * Math.max(0, Math.abs(offset) - Math.abs(delta) * rate);
}

export function createHeroSettle(initial: number) {
  let position = initial;
  let origin = initial;
  let furthest = initial;
  let previousTime: number | undefined;
  let speed = 0;

  function reset(y: number) {
    position = origin = furthest = y;
    previousTime = undefined;
    speed = 0;
  }

  function record(y: number, now: number) {
    const delta = y - position;
    if (!delta) return;
    const direction = Math.sign(furthest - origin);
    const reversed = direction * (furthest - y) >= SLOP;
    if (reversed) {
      origin = furthest;
      speed = 0;
    }
    if (reversed || direction * (y - furthest) >= 0) furthest = y;

    // 用实际滚动速度（像素/毫秒）平滑滚轮和触控板的离散输入。
    const dt = previousTime === undefined ? 120 : Math.max(8, now - previousTime);
    const weight = Math.exp(-dt / 100);
    speed = speed * weight + Math.abs(delta) / dt * (1 - weight);
    previousTime = now;
    position = y;
  }

  function plan(distance: number) {
    const row = Math.round(distance * ROW_REST);
    const pace = Math.min(1, speed / 1.5);
    // 弧线可以完全对齐。两端留出足够距离消去偏移，避免画面提前到达、按钮却还不能点。
    const direction = Math.sign(furthest - origin);
    const reach = Math.min(distance * .03, 32, direction * (position - origin));
    const target = [0, row, distance].find((target) => {
      const gap = direction * (target - position);
      return gap > 0 && gap <= reach;
    }) ?? position;
    const offset = (target - position) * (target === row ? 1 : .25);
    return {
      offset,
      delay: 80 - 30 * pace,
      duration: (64 + Math.abs(offset)) * (1 - .25 * pace),
    };
  }

  return { reset, record, plan };
}

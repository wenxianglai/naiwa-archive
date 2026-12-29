// 照片在这个位置完整排成弧线，继续滚动就开始卷起。
export const ROW_REST = .46;

function rowPosition(distance: number) {
  return Math.round(distance * ROW_REST);
}

// 收拢和卷起在同一个像素交接。折叠角速度为零时，整排仍随滚动上移和收窄。
export function rowMotion(visual: number, distance: number) {
  const row = rowPosition(distance);
  const offset = (row - visual) / distance;
  return {
    rowAt: row / distance,
    progress: .5 + .5 * (visual - row) / (visual < row ? row : distance - row),
    drift: .56 * offset,
    spread: 1 + .52 * offset,
  };
}

// 对平滑变速曲线积分。两端短暂加减速，中段每滚动一格转过相同的角度。
export function foldProgress(t: number) {
  if (t <= 0) return 0;
  if (t >= 1) return 1;
  const start = .18;
  const end = .26;
  const speed = 1 / (1 - start / 2 - end / 3);
  if (t < start) {
    const x = t / start;
    return speed * start * x * x * x * (1 - x / 2);
  }
  // 滚轮本身也会减速，末段用较短的制动曲线，最后一格仍能看见圆环转动。
  if (t > 1 - end) {
    const x = (1 - t) / end;
    return 1 - speed * end * x * x * (1 - x / 3);
  }
  return speed * (t - start / 2);
}

const SLOP = 5; // 忽略手指松开时几像素的回摆

// 导航和照片共用同一个到站判断。30vh 的留白可能带小数，不能用取整后的 offsetTop 判断。
export function createAlbumEdge() {
  let reached = false;
  return (top: number) => {
    reached = top <= (reached ? SLOP : 1);
    return reached;
  };
}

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
    const row = rowPosition(distance);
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

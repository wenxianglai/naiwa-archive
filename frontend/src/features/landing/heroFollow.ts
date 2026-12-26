export const WHEEL_PAUSE = 360;

// 反向输入可能比上一格尚未走完的距离小。以屏幕上的位置为准，余差随后续滚动消去。
export function turnOffset(visual: number, position: number, offset: number, step: number, distance: number) {
  if ((position + offset - visual) * step > 0) return offset;
  const room = step < 0 ? visual : distance - visual;
  const move = Math.min(Math.abs(step) / 2, room / 2);
  return visual + Math.sign(step) * move - position;
}

// 同向、相近步长才沿用滚轮节奏。过滤几毫秒的抖动，大幅变速则立即跟随。
export function wheelInterval(previous: number, interval: number, lastStep: number, step: number) {
  if (interval < 55) return interval;
  const ratio = lastStep ? step / lastStep : 0;
  // 松手时常见的尾段：步长缩小或间隔突然拉长。最后一格用短响应，不再延长跟随。
  if (interval >= WHEEL_PAUSE || ratio < .8 || ratio > 1.6) return Infinity;
  if (previous >= 55 && interval > previous * 1.3 && ratio <= 1) return Infinity;
  if (!Number.isFinite(previous) || previous < 55 || Math.abs(interval - previous) > previous * .25) return interval;
  return previous + (interval - previous) * .35;
}

// 对平滑变速曲线 3t² - 2t³ 积分。换速时加速度从零起步，平顺接入匀速段。
function rampMotion(from: number, initial: number, final: number, duration: number, time: number) {
  const t = time / duration;
  const delta = final - initial;
  return {
    value: from + time * (initial + delta * t * t * (1 - t / 2)),
    velocity: initial + delta * t * t * (3 - 2 * t),
  };
}

// 只限制起步时慢帧的跳幅，余下的路程按实际时间追上。
function frameClock(start: number, lead: number, limit: number, tailLimit = 56) {
  let elapsed = 0;
  let last = start;
  return (now: number) => {
    if (now > last) {
      // 连续丢帧时从第二帧起至少跟上实际帧间隔的三分之二，仍限制单帧跳幅。
      const advance = elapsed ? Math.min(limit * 1.5, Math.max(limit, (now - last) * 2 / 3)) : limit;
      elapsed = Math.min(now - start, elapsed + (elapsed < lead ? advance : tailLimit));
      last = now;
    }
    return elapsed;
  };
}

// 第一格还没有节奏可参考。先完成主要位移，只留很短的一段路衔接第二格，不预滚。
// 后续按实测间隔分配位移，下一格没来就用最多 20 毫秒收住。
function pacedMotion(from: number, to: number, velocity: number, start: number, cadence: number) {
  const span = to - from;
  const travel = Math.abs(span);
  const first = cadence >= WHEEL_PAUSE;
  const interval = first ? 320 : cadence;
  // 小步也给足中间帧。连续输入按实测间隔接手，不把多格排队播放。
  const lead = first ? Math.max(120 + travel * .36, 50 + travel) : Math.min(180, interval);
  const brake = Math.min(20, interval * .12);
  const tailTime = interval - lead + brake / 2;
  const average = span / interval;
  const reserve = first
    ? Math.sign(span) * Math.min(2.75, travel * .12)
    : span * Math.min(.75 * tailTime / interval, travel <= 36 ? .08 : .15);
  // 第一格余下的几像素先用约四帧从五倍巡航速度降到匀速（按 60 Hz 计）。
  // 这段平均速度是巡航速度的三倍，积分时要多算两段时间。
  const coast = first ? 64 : 0;
  const cruise = reserve / (tailTime + 2 * coast);
  const exit = first ? 5 * cruise : cruise;
  const initial = first ? .72 * span / lead : velocity * span > 0
    ? Math.sign(span) * Math.min(Math.abs(velocity), 2 * Math.abs(average))
    : average * .55;
  const ramp = first ? lead * .2 : Math.min(40, lead / 4);
  const blend = lead * (first ? .36 : .48);
  const speed = (span - reserve - (initial * ramp + exit * blend) / 2) / (lead - (ramp + blend) / 2);
  // 进入减速段后剩余位移很小，按真实时间收尾，避免慢帧把第一格拖到下一格之后。
  const clock = first ? frameClock(start, lead - blend, Math.max(17, lead / 6), Infinity) : null;
  return (now: number) => {
    const t = clock ? clock(now) : Math.max(0, now - start);
    if (t >= interval + brake) return { value: to, velocity: 0 };
    if (t < ramp) return rampMotion(from, initial, speed, ramp, t);
    if (t < lead - blend) return { value: from + speed * t + (initial - speed) * ramp / 2, velocity: speed };
    if (t < lead) return rampMotion(to - reserve - (speed + exit) * blend / 2, speed, exit, blend, t - lead + blend);
    if (t < lead + coast) return rampMotion(to - reserve, exit, cruise, coast, t - lead);
    if (t < interval) return { value: to - cruise * (interval + brake / 2 - t), velocity: cruise };
    return rampMotion(to - cruise * brake / 2, cruise, 0, brake, t - interval);
  };
}

// 单次大幅滚动要留够时间让照片经过弧线。连续输入沿用当前速度，掉头立即响应。
export function followPhotos(
  from: number, to: number, velocity: number, step: number, start: number, interval = Infinity, reversed = false,
  atBoundary = false,
) {
  const span = to - from;
  const travel = Math.abs(span);
  const single = !reversed && !velocity && interval >= WHEEL_PAUSE;
  // 到达两端后直接交还飞行或圆环动画，不等下一格。
  const firstStep = single && !atBoundary && travel > 4 && travel <= 180;
  const inRhythm = !reversed && Math.abs(step) <= 180 && interval >= 55 && interval < WHEEL_PAUSE;
  if (firstStep || inRhythm) {
    return pacedMotion(from, to, velocity, start, interval);
  }
  const response = Math.min(120, 40 + travel * .8, Math.max(34, interval * 1.3 + 20));
  // 小幅折返立即收住。距离超过一格时，从屏幕上的位置沿用正向长滑的时长和起速。
  const glide = Math.min(1080, 46 + travel * .94 + Math.min(32, travel * .32));
  const blend = single ? 1 : reversed ? Math.max(0, Math.min(1, (travel - 36) / (180 - 36))) : 0;
  const duration = single || reversed ? glide * blend + Math.min(88, response) * (1 - blend)
    : Math.max(response, Math.min(360, travel * .36));
  const lead = duration * .76;
  const tail = duration - lead;
  const remaining = .09;
  // 前段用三次 Hermite 插值，末端速度与后段的匀减速起点一致。限制斜率，避免回弹。
  const endSlope = 2 * remaining * lead / tail;
  const maxSlope = 3 * (1 - remaining) - endSlope;
  const initial = .62 * blend + .85 * (1 - blend);
  const slope = velocity * span > 0 && !reversed ? Math.min(maxSlope, velocity * lead / span) : initial;
  const frameLimit = Math.min(48, Math.max(17, lead / (single ? 5 : 3)));
  const clock = frameClock(start, lead, Math.abs(step) <= 32 ? 42 : frameLimit);
  return (now: number) => {
    const elapsed = clock(now);
    if (elapsed >= duration || !span) return { value: to, velocity: 0 };
    if (elapsed >= lead) {
      const left = (duration - elapsed) / tail;
      return {
        value: to - span * remaining * left * left,
        velocity: span * remaining * 2 * left / tail,
      };
    }
    const t = elapsed / lead;
    const u = 1 - t;
    return {
      value: from + span * ((1 - remaining) * t * t * (3 - 2 * t) + slope * t * u * u - endSlope * t * t * u),
      velocity: span / lead * (6 * (1 - remaining) * t * u + slope * u * (1 - 3 * t) + endSlope * t * (3 * t - 2)),
    };
  };
}

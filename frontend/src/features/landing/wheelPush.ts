// 滚轮和触控板送来的是一连串小小的滚动，不说手推了几下。这里把它们分成一下一下的，页面每一下走一节。
//
// 刚到分类时，同向连续滚动要停手再推才能走。其他时候，下面几种情况算新的一下：
//   手停了一会儿（PAUSE），或者换了方向
//   慢下来以后又快了起来。触控板松手以后还有一段惯性，惯性只会越来越慢，所以这是手又滑了一次
//   页面到了一节，停了一会儿（HOLD），滚轮还在转，又没有越来越慢。那不是惯性，是手一直在推
//
// 页面走着的时候推的不算，还没推完的，也要等页面停够 HOLD。
// 改了这里就跑 npm test，里面有各种各样的手。

const PUSH = 20; // 滚了这么远才算推，再少就只是碰了一下，像素
export const PAUSE = 250; // 毫秒
const MAX_ALBUM_PAUSE = 500;
const HOLD = 500; // 毫秒

// 记录开场快滚的有效期，只用于延后圆环首次自动换组。
export function albumArrivalHold(delta: number, gap: number, height: number) {
  const speed = gap <= 120 ? delta / Math.max(16, gap) : 0;
  const pace = Math.max(delta / Math.max(480, height * .5), speed / 3);
  if (pace <= .35) return 0;
  return Math.round(300 + 280 * Math.min(1, (pace - .35) / .65));
}

/** 返回一个函数。每来一个滚轮事件就调用它，页面该走一节的时候，它返回 true */
export function createPushDetector() {
  let direction = 0; // 1 往下，-1 往上
  let lastTime = 0; // 上一个事件发生的时间
  let lastSeen = 0; // 收到上一个事件的时间
  let previousGap = 0;
  let previousSize = 0;
  let speed = 0; // 最近 100 毫秒左右的平均速度，像素每毫秒
  let distance = 0; // 还没有用掉的距离
  let isUsed = false; // 这一下已经走过一节了，或者是页面走着的时候推的
  let usedAt = -Infinity; // 上一次让页面走的时间
  let slowest = 0; // 这一下用掉以后，最慢的速度
  let compared = { time: 0, speed: 0 }; // 上一次比较速度的时候

  function use(time: number) {
    isUsed = true;
    distance = 0;
    slowest = speed;
    compared = { time, speed };
  }

  return (delta: number, time: number, phase: 'moving' | 'arrived' | 'ready', now = performance.now()): boolean => {
    const size = Math.abs(delta);
    const isTurned = Math.sign(delta) !== direction;
    // 从收到上一个事件的时候算起。页面卡住时，事件会晚到，那不是手停了
    const pause = time - lastSeen;
    const gap = Math.max(1, time - lastTime);
    // 快滚后短暂停手就能再推。慢滚要明显打破上一格的节奏，衰减中的惯性多等一会儿。
    const fading = size < previousSize * .8;
    const albumPause = fading ? MAX_ALBUM_PAUSE : Math.min(MAX_ALBUM_PAUSE, Math.max(PAUSE, previousGap * 1.5));
    const stopped = phase === 'arrived' && previousGap > 0 ? pause >= albumPause : pause >= PAUSE;
    if (isTurned || stopped) isUsed = false;
    if (isTurned || pause > 1000) distance = 0; // 滚得很慢时，中间会停一停，距离接着加

    previousGap = isTurned || pause >= MAX_ALBUM_PAUSE ? 0 : gap;
    previousSize = size;
    speed += (size / gap - speed) * (1 - Math.exp(-gap / 100));
    distance += size;
    direction = Math.sign(delta);
    lastTime = time;
    lastSeen = Math.max(time, now);

    // 到分类后把同一次滚动的余量用掉，避免计入下一次轻推。
    if (phase === 'moving' || (phase === 'arrived' ? isUsed : time - usedAt < 300)) {
      use(time);
      return false;
    }

    if (isUsed) {
      slowest = Math.min(slowest, speed);
      const isFastAgain = speed > 0.3 && speed > slowest * 3;
      const isTimeToCompare = time - compared.time >= HOLD && distance >= 100;
      const isStillPushing = isTimeToCompare && speed >= compared.speed * 0.6;
      if (isTimeToCompare) {
        compared = { time, speed };
        distance = 0;
      }
      if (!isFastAgain && !isStillPushing) return false;
    } else if (distance < PUSH) {
      return false;
    }

    use(time);
    usedAt = time;
    return true;
  };
}

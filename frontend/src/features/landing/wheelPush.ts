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

// 分类是开场滚动的终点。惯性可能晚于 scrollend 到达，只有明确翻页才能越过这里。
export function createAlbumBoundary(initial: number, limit: number) {
  let past = initial > limit + 1;
  let leaving = false;
  return {
    allowExit() { leaving = true; },
    cancelExit() { leaving = false; },
    isLocked() { return !past && !leaving; },
    constrain(position: number, edge: number) {
      if (position <= edge + 1) {
        past = false;
      } else {
        if (!past && !leaving) return edge;
        past = true;
        leaving = false;
      }
      return position;
    },
  };
}

/** 返回一个函数。每来一个滚轮事件就调用它，页面该走一节的时候，它返回 true */
export function createPushDetector() {
  let direction = 0; // 1 往下，-1 往上
  let lastTime = 0; // 上一个事件发生的时间
  let lastSeen = 0; // 收到上一个事件的时间
  let baseOffset = Infinity; // 兼容部分系统 event.timeStamp 与 performance.now() 存在固定时钟偏移
  let previousGap = 0;
  let previousSize = 0;
  let previousWasMoving = false;
  let previousWasFading = false;
  let speed = 0; // 最近 100 毫秒左右的平均速度，像素每毫秒
  let distance = 0; // 还没有用掉的距离
  let reverseDistance = 0; // 分类中尚未达到一次轻推的反向距离
  let isUsed = false; // 这一下已经走过一节了，或者是页面走着的时候推的
  let triggerSize = 0; // 上一次触发或落位时的单格距离
  let usedAt = -Infinity; // 上一次让页面走的时间
  let slowest = 0; // 这一下用掉以后，最慢的速度
  let peakSpeed = 0;
  let peakSize = 0;
  let lowestSize = 0;
  let rising = 0;
  let surgeDistance = 0;
  let dipped = false;
  let compared = { time: 0, speed: 0 }; // 上一次比较速度的时候

  function use(time: number, size: number) {
    isUsed = true;
    triggerSize = size;
    distance = 0;
    slowest = speed;
    peakSpeed = speed;
    peakSize = size;
    lowestSize = size;
    rising = 0;
    surgeDistance = 0;
    dipped = false;
    compared = { time, speed };
  }

  return (delta: number, time: number, phase: 'moving' | 'folding' | 'arrived' | 'ready', now = performance.now()): boolean => {
    const inAlbums = phase === 'arrived' || phase === 'folding';
    const size = Math.abs(delta);
    const isTurned = Math.sign(delta) !== direction;
    // 从收到上一个事件的时候算起。页面卡住时，事件会晚到，那不是手停了
    const pause = time - lastSeen;
    const gap = Math.max(1, time - lastTime);
    // 快滚后短暂停手就能再推。慢滚要明显打破上一格的节奏，衰减中的惯性多等一会儿。
    // 快滚到边界的一大步可能有上千像素，停手后的正常一格也会比它小很多。
    const afterOvershoot = phase === 'folding' && previousWasMoving && size >= 80;
    const rawOffset = now - time;
    if (rawOffset < baseOffset) baseOffset = rawOffset;
    const delay = rawOffset - baseOffset;
    const late = delay > 100;
    const burstGap = inAlbums && !late && previousGap > 0 && previousGap <= 50 && pause >= 180
      && (phase === 'arrived' || !previousWasFading || size >= previousSize * .7);
    const fading = !afterOvershoot && !burstGap && size < previousSize * .7;
    const albumPause = fading ? MAX_ALBUM_PAUSE : Math.min(MAX_ALBUM_PAUSE, Math.max(PAUSE, previousGap * 1.5));
    const stopped = burstGap || (inAlbums && previousGap > 0 ? pause >= albumPause : pause >= PAUSE);
    // 触控板末尾可能轻微回弹。反向累计够一格就立即换组，否则原方向的惯性仍属于上一次滚动。
    const reversing = inAlbums && isUsed && isTurned && !stopped;
    reverseDistance = reversing ? reverseDistance + size : 0;
    if (reversing && reverseDistance < PUSH) {
      lastTime = time;
      lastSeen = time + Math.max(0, delay);
      return false;
    }
    if (isTurned || (stopped && (!inAlbums || time - usedAt >= 220))) isUsed = false;
    if (isTurned || pause > 1000) distance = 0; // 滚得很慢时，中间会停一停，距离接着加

    const wasMoving = previousWasMoving;
    const prevSize = previousSize;
    previousGap = isTurned || pause >= MAX_ALBUM_PAUSE ? 0 : Math.max(1, pause);
    previousSize = size;
    previousWasMoving = phase === 'moving';
    previousWasFading = !isTurned && !stopped && fading;
    speed += (size / gap - speed) * (1 - Math.exp(-gap / 100));
    distance += reversing ? reverseDistance : size;
    reverseDistance = 0;
    direction = Math.sign(delta);
    lastTime = time;
    lastSeen = time + Math.max(0, delay);

    // 到分类后把同一次滚动的余量用掉，但持续等幅推动满 HOLD 后允许继续逐项前进。
    if (phase === 'moving') {
      use(time, size);
      return false;
    }

    if (inAlbums) {
      if (isUsed) {
        // 刚从开场落位到分类时，重置计时以完整吸收到达惯性，不跳过第一项。
        if (wasMoving) {
          use(time, size);
          triggerSize = 0;
          peakSize = 0;
          return false;
        }
        const instantSpeed = size / gap;
        slowest = Math.min(slowest, speed);
        if (speed < peakSpeed * 0.85 || size < prevSize) dipped = true;
        if (dipped) lowestSize = lowestSize > 0 ? Math.min(lowestSize, size) : size;
        peakSpeed = Math.max(peakSpeed, speed);
        peakSize = Math.max(peakSize, size);
        // 衰减中的惯性尾段或卡顿后迟到的输入不能累计成新的一次推动。
        if (fading || late) {
          const baseSpeed = Math.min(speed, instantSpeed);
          compared = { time, speed: baseSpeed };
          peakSpeed = baseSpeed;
          peakSize = size;
          distance = 0;
          rising = 0;
          surgeDistance = 0;
          return false;
        }
        if (size > prevSize) {
          rising++;
          surgeDistance += size;
        } else {
          rising = 0;
          surgeDistance = 0;
        }
        if (time - usedAt < 300) return false;
        // 惯性未完全归零时再次滑触控板：需要连续加速帧才算新手势，避免单帧毛刺误触。
        const reaccelerated = speed > slowest * 1.5 || (lowestSize > 0 && size > lowestSize * 1.5);
        const isNewSwipe = dipped && rising >= 2 && surgeDistance >= PUSH && speed > 0.2 && reaccelerated;
        const isTimeToCompare = time - compared.time >= HOLD && distance >= 100;
        const discreteClick = size >= 80 && gap >= 80;
        const isDiscreteNext = !wasMoving && !fading && !late && usedAt > -Infinity && compared.time <= usedAt && size >= 80 && pause >= 180;
        const isStillPushing = isTimeToCompare
          && size >= Math.max(triggerSize * 0.6, peakSize * 0.7)
          && (discreteClick || speed >= compared.speed * 0.6);
        if (isTimeToCompare) {
          compared = { time, speed };
          peakSpeed = speed;
          peakSize = size;
          triggerSize = size;
          distance = 0;
        }
        if (!isNewSwipe && !isStillPushing && !isDiscreteNext) return false;
      } else if (distance < PUSH) {
        return false;
      }
    } else {
      if (!isTurned && time - usedAt < 300) {
        use(time, size);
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
    }

    use(time, size);
    // 两次换组之间的停顿不能当作下一次滚动的节奏。
    if (inAlbums) previousGap = 0;
    usedAt = time;
    return true;
  };
}

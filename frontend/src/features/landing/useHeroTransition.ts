import { useLayoutEffect, useRef } from 'react';
import { followAnchor, followPhotos, turnOffset, wheelInterval, WHEEL_PAUSE } from './heroFollow';
import { createHeroSettle, foldProgress, releaseOffset, rowMotion } from './heroSettle';
import { ease, shuffleDealDelay, shuffleFollowerPose, shuffleMainPose } from './heroShuffle.ts';
import { rotation } from './useRing';

const mix = (from: number, to: number, t: number) => from + (to - from) * t;
const clock = () => Number(document.timeline.currentTime ?? performance.now());

// 用飞行深度反查 flight 的 cubic-bezier(.2, .6, .6, 1)，只在接手时计算一次斜率。
function flightSpeed(depth: number, duration: number) {
  if (!duration) return 0;
  let low = 0;
  let high = 1;
  for (let i = 0; i < 12; i++) {
    const t = (low + high) / 2;
    if (t * (1.8 - .6 * t - .2 * t * t) < depth) low = t;
    else high = t;
  }
  const t = (low + high) / 2;
  return (3 - 2 * t - t * t) / (1 + 2 * t - t * t) / duration;
}

function gather(hero: HTMLElement, albums: HTMLElement) {
  const stage = hero.parentElement!;
  const box = hero.querySelector('.hero')!.getBoundingClientRect();
  const albumScene = albums.querySelector('.albums')!;
  const albumTop = albumScene.getBoundingClientRect().top;
  const flight = hero.querySelector<HTMLElement>('.flight')!;
  // 刷新后马上滚动时，外层的放大动画还在播放。只接手照片自身的位移和缩放。
  const burst = parseFloat(getComputedStyle(flight).scale) || 1;
  let flightScale = burst;
  // 与 CSS 动画共用帧时间，接手时测量布局的耗时不会变成额外位移。
  const started = clock();
  const coast = 200;
  let elapsed = 0;
  let peak = 0;
  const flyers = [...flight.querySelectorAll('img')].map((image) => {
    const rect = image.getBoundingClientRect();
    const style = getComputedStyle(image);
    const depth = parseFloat(style.translate.split(' ')[2]) || 0;
    const x = (rect.left + rect.width / 2 - box.left - box.width / 2) / burst;
    const y = (rect.top + rect.height / 2 - box.top - box.height / 2) / burst;
    const part = depth / 480;
    const speed = flightSpeed(part, parseFloat(style.animationDuration) * 1000);
    const radial = speed / Math.max(.01, part);
    return {
      image,
      x, y,
      vx: x * radial, vy: y * radial, growth: .7 * speed,
      width: parseFloat(style.width),
      scale: parseFloat(style.scale),
      tilt: parseFloat(style.rotate) || 0,
      depth,
      delay: .055 * (1 - part),
      alpha: Number(style.opacity),
      lastAlpha: 1,
    };
  });
  function setAlpha(item: typeof flyers[number], value: number) {
    const next = value >= .999 ? 1 : value;
    if (item.lastAlpha === next) return;
    item.lastAlpha = next;
    item.image.style.setProperty('--alpha', String(next));
  }

  const picker = albums.querySelector<HTMLElement>('.picker')!;
  const names = [...picker.querySelectorAll<HTMLElement>('.name')];
  const selected = names.find((name) => name.getAttribute('aria-pressed') === 'true')!;
  // 只更新需要淡入的控件，不让整个分类和所有照片逐帧继承透明度变量。
  const controls = [
    picker.querySelector<HTMLElement>('.picker-ticks')!,
    selected.querySelector<HTMLElement>('.arrow')!,
    ...albumScene.querySelectorAll<HTMLElement>('.in-front'),
  ];
  const label = selected.querySelector<HTMLElement>('span:last-child')!;
  const labelBox = label.getBoundingClientRect();
  const labelX = box.left + box.width / 2 - labelBox.left - labelBox.width / 2;
  const labelY = box.height / 2 - (labelBox.top - albumTop + labelBox.height / 2);
  const stacked = getComputedStyle(albumScene).flexDirection === 'column';
  const labelGap = Math.min(box.height * .26, box.width * .13 + 64) * (stacked ? 1 : -1);
  const labelScale = Math.min(box.width * .4, box.height * .35, 340) / labelBox.width;
  const heading = hero.querySelector('h1')!;
  const titleWidth = heading.getBoundingClientRect().width;
  const titleScale = Math.min(1, labelBox.width * labelScale * 1.25 / titleWidth);
  const ring = albums.querySelector<HTMLElement>('.ring')!;
  const blurred = ring.dataset.look === 'blurred';
  const rect = ring.getBoundingClientRect();
  const dx = box.left + box.width / 2 - rect.left - rect.width / 2;
  const dy = box.height / 2 - (rect.top - albumTop + rect.height / 2);
  const perspective = parseFloat(getComputedStyle(ring).perspective);
  // 只有平面变换时，局部透视会把弧线两端的图片压成细条。
  const hasDepth = window.matchMedia('(-webkit-transform-3d)').matches;
  const lens = (distance: number) => hasDepth ? `perspective(${distance}px)` : '';
  const tilt = ring.querySelector<HTMLElement>('.tilt')!;
  const radius = -new DOMMatrix(getComputedStyle(tilt).transform).m43;
  const cardWidth = parseFloat(getComputedStyle(ring.querySelector('img')!).width);
  const dial = ring.querySelector<HTMLElement>('.dial')!;
  const spin = ring.querySelector('.spin')!;
  const deal = ring.querySelector('.deal')!;
  const selection = deal.getAnimations()[0];
  const spinAngle = rotation(spin);
  const dealAngle = rotation(deal);
  const initial = rotation(dial) + spinAngle + dealAngle;
  const front = Math.round(-initial / 36);

  const cards = [...ring.querySelectorAll<HTMLElement>('.card')];
  const cardAt = (offset: number) => cards[((front + offset) % cards.length + cards.length) % cards.length];
  let previousFold = -1;
  let lastPerspective = 0;
  let lastRearFold = -1;
  let wasFlying: boolean | null = null;
  let headingHidden = false;
  let lastHeadingOpacity = '';
  let lastHeadingTransform = '';
  let lastControlOpacity = '';
  let lastLabelTransform = '';
  const lastNameReveal = names.map(() => -1);
  const photos = flyers.filter(({ image }) => image.classList.contains('flyer-card'));
  const row = Array.from({ length: 7 }, (_, i) => {
    const offset = i - 3;
    const r = offset / 3;
    const card = cardAt(offset);
    // 中间三张各带一张背面的照片，圆环转过以后也按当前朝向配对。
    const rear = Math.abs(offset) <= 1 ? cardAt(cards.length / 2 - offset) : null;
    const src = card.querySelector('img')!.src;
    const match = photos.find(({ image }) => image.src === src);
    const x = box.width * .423 * r * (.86 + .14 * r * r);
    const width = box.width * .108 * (1 + .68 * r * r);
    // 换过合集后，开场里没有的图片直接从屏幕外飞入。
    const origin = match ?? {
      x: x * 1.16, y: (offset % 2 ? 1 : -1) * (box.height / 2 + width),
      vx: 0, vy: 0, growth: 0,
      width, scale: .65, tilt: -4 * offset, delay: .015 * Math.abs(offset),
    };
    const followers: { item: typeof flyers[number]; slot: number; count: number }[] = [];
    return {
      card, rear, index: i, offset, x, width, yaw: -36 * r, match, origin,
      dealDelay: shuffleDealDelay(i, offset, origin.delay),
      followers,
    };
  });
  // 每张卡片的左右两片弯曲角度相同，逐帧只算两次，并拆分前排和隐藏后排切片减少无效写入。
  const rearCards = new Set(row.flatMap(({ rear }) => (rear ? [rear] : [])));
  const edges = [-1, 1].map((side) => {
    const selector = side < 0 ? '.slice:first-of-type' : '.slice:last-of-type';
    const frontSlices: HTMLElement[] = [];
    const rearSlices: HTMLElement[] = [];
    for (const card of cards) {
      const slice = card.querySelector<HTMLElement>(selector)!;
      if (rearCards.has(card)) rearSlices.push(slice);
      else frontSlices.push(slice);
    }
    return { width: side * cardWidth / 3, frontSlices, rearSlices };
  });
  // 把非主图归入最近的主图，按横向位置排序后作为扇形副叠依次收进。
  for (const item of flyers) {
    if (row.some(({ match }) => match === item)) continue;
    const distance = ({ origin, x }: typeof row[number]) =>
      Math.hypot(item.x - origin.x, item.y - origin.y) + Math.abs(item.x - x) * .5;
    const nearest = row.reduce((a, b) => distance(a) < distance(b) ? a : b);
    nearest.followers.push({ item, slot: 0, count: 0 });
  }
  for (const entry of row) {
    entry.followers.sort((a, b) => a.item.x - b.item.x);
    const count = entry.followers.length;
    entry.followers.forEach((follower, slot) => {
      follower.slot = slot;
      follower.count = count;
    });
  }
  stage.classList.add('gathering');
  for (const { image, depth } of flyers) image.style.zIndex = String(Math.round(depth));
  for (const { index, offset, match } of row) {
    if (match) match.image.style.zIndex = String(520 + (3 - Math.abs(offset)) * 12 + (index % 2 ? 5 : 0));
  }
  return {
    draw(distance: number, visual: number) {
      const fraction = visual / distance;
      const { rowAt, progress, drift: lift, spread } = rowMotion(visual, distance);
      // 快滚时弧线可能比开场放大更早到位。目标按屏幕尺寸计算，交给圆环时保持原位。
      const now = clock();
      if (flightScale < 1 && now > started) flightScale = parseFloat(getComputedStyle(flight).scale) || 1;
      // 先沿原方向减速，再由滚动距离延续出发时的切线。折返时逐渐消去余量，回顶不跳。
      // 滚动事件和首个动画帧的时间戳可能倒序。
      if (elapsed < coast) elapsed = Math.max(elapsed, Math.min(coast, now - started));
      peak = Math.max(peak, Math.min(24, visual));
      const carry = elapsed * (1 - elapsed / (2 * coast)) * Math.min(1, visual / Math.max(1, peak));
      const launch = ease(progress, 0, .18);
      // 750 毫秒只用来计算路径的切线长度，实际进度始终跟随滚动。
      const flightTime = mix(carry, 750, launch);
      const fold = foldProgress((fraction - rowAt) / (1 - rowAt));
      const flat = 1 - fold;
      // 换组中途往回滚时，让剩下的转动自然结束。圆环展开时逐渐抵消这部分角度。
      const changing = selection?.playState === 'running';
      const turn = (dial.style.transform ? rotation(dial) : 0) + spinAngle + (selection ? rotation(deal) : dealAngle);
      const angle = turn - 360 * Math.round((turn - initial) / 360);
      const grow = mix(fold, fold * fold, .5 * ease(cardWidth / row[3].width, 1, 2));
      // 左侧照片经过标题下方时给它留出间距。竖排布局的标题在下方。
      const drift = box.height * lift * flat * (stacked ? 1 : 1 - .68 * ease(progress, .5, .8));
      // 馆名沿着照片让出的空间缩到分类名的位置，手机上的分类名在弧线下方。
      const shrink = ease(progress, 0, .29);
      const titleY = labelGap + drift * (stacked ? 1 : .36);
      const headingY = titleY * shrink;
      const headingAlpha = 1 - ease(progress, .21, .305);
      // 完全淡出后隐藏标题，避免 mix-blend-mode: difference 在其余 70% 行程里持续混合。
      if (headingAlpha <= 0) {
        if (!headingHidden) {
          heading.style.opacity = '0';
          heading.style.visibility = 'hidden';
          headingHidden = true;
          lastHeadingOpacity = '0';
        }
      } else {
        if (headingHidden) {
          heading.style.visibility = '';
          headingHidden = false;
        }
        const nextOpacity = String(headingAlpha);
        if (nextOpacity !== lastHeadingOpacity) {
          lastHeadingOpacity = nextOpacity;
          heading.style.opacity = nextOpacity;
        }
        const nextTransform = `translateY(${headingY}px) scale(${mix(1, titleScale, shrink)})`;
        if (nextTransform !== lastHeadingTransform) {
          lastHeadingTransform = nextTransform;
          heading.style.transform = nextTransform;
        }
      }
      // 标题先让出圆环的空间，最后与照片一起落位。箭头和刻度随同一次收拢显现。
      const opacity = String(ease(progress, .76, 1));
      if (opacity !== lastControlOpacity) {
        lastControlOpacity = opacity;
        for (const control of controls) control.style.opacity = opacity;
        if (blurred) ring.style.setProperty('--controls', opacity);
      }
      const travel = flat * (1 - .6 * fold);
      // 先对齐行高，避免手机上正在显现的第二行挤到标题。
      const vertical = stacked ? travel * (1 - ease(progress, .62, .86)) : 1 - ease(progress, .65, .9);
      const appear = ease(progress, .288, .39);
      const captionY = labelY + titleY + (1 - appear) * (stacked ? 16 : -16);
      const nextLabelTransform = `translate(${labelX * travel}px, ${captionY * vertical}px)
        scale(${mix(1, labelScale, travel)})`;
      if (nextLabelTransform !== lastLabelTransform) {
        lastLabelTransform = nextLabelTransform;
        label.style.transform = nextLabelTransform;
      }
      names.forEach((name, i) => {
        const reveal = name === selected ? appear : ease(progress, .73 + i * .016, .96 + i * .008);
        if (reveal === lastNameReveal[i]) return;
        lastNameReveal[i] = reveal;
        name.style.opacity = String(reveal);
        name.style.transform = `translateY(${(1 - reveal) * .3}em)`;
      });

      const rearOpacity = ease(fold, .01, .22);
      const foldChanged = fold !== previousFold;
      const syncRear = rearOpacity > 0 && lastRearFold !== fold;
      if (foldChanged || syncRear) {
        if (foldChanged) {
          previousFold = fold;
          // 直接更新 .tilt 的 transform，避免在 .ring 上逐帧修改继承变量 --fold 触发大量重算。
          tilt.style.transform = `translateZ(${-radius * fold}px) rotateX(${-11 * fold}deg) rotateZ(${-7 * fold}deg)`;
          const nextPerspective = Math.round(perspective / Math.max(.001, fold));
          if (nextPerspective !== lastPerspective) {
            lastPerspective = nextPerspective;
            ring.style.perspective = `${nextPerspective}px`;
          }
        }
        if (syncRear) lastRearFold = fold;
        for (const { width, frontSlices, rearSlices } of edges) {
          // 围绕中片的接缝转动，避免侧面在折叠中途露出白线。
          const transform = `translateX(${width / 2}px) rotateY(${width * fold / radius}rad) translateX(${width / 2}px)`;
          if (foldChanged) {
            for (const slice of frontSlices) slice.style.transform = transform;
          }
          if (syncRear) {
            for (const slice of rearSlices) slice.style.transform = transform;
          }
        }
      }
      // 竖排时整个圆环也要向上移动，错开它和弧线上移的速度峰值。
      const slideY = stacked ? 1 - ease(progress, .5, 1) : flat;
      ring.style.translate = `${dx * flat}px ${dy * slideY + drift}px`;
      const solid = ease(progress, 0, .05);
      const rotationY = `rotateY(${front * 36 * fold - angle * flat}deg)`;
      const depth = ease(fold, 0, 1);
      // 超过 0.43 后飞图全部收起，整组隐藏 .flight 并跳过 33 张随行图循环。
      const flying = progress < .43;
      const handoffChanged = wasFlying !== flying;
      if (handoffChanged) {
        wasFlying = flying;
        flight.style.visibility = flying ? '' : 'hidden';
      }
      // 部分浏览器会把三维图层压平，在前图遮挡期间完成淡入。
      for (const { card, rear, index, offset, x, width, yaw, origin, match, dealDelay, followers } of row) {
        if (rear) {
          rear.style.visibility = rearOpacity ? '' : 'hidden';
          rear.style.opacity = rearOpacity < 1 ? String(rearOpacity) : '';
        }
        if (handoffChanged) {
          if (match) match.image.style.visibility = flying ? '' : 'hidden';
          card.style.visibility = match && flying ? 'hidden' : '';
        }
        const facing = yaw * flat;
        const rowX = x * spread;
        const focalLength = width * 2.45;
        if (flying) {
          const parentScale = match ? flightScale : 1;
          const pose = shuffleMainPose({
            progress,
            dealDelay,
            index,
            offset,
            startX: origin.x + origin.vx * flightTime,
            startY: origin.y + origin.vy * flightTime,
            startSize: origin.width * (origin.scale + origin.growth * flightTime),
            startTilt: origin.tilt,
            endX: rowX / parentScale,
            endY: drift / parentScale,
            endSize: width / parentScale,
            facing,
            boxWidth: box.width,
            boxHeight: box.height,
            stacked,
            parentScale,
          });
          for (const { item, slot, count } of followers) {
            const fp = shuffleFollowerPose({
              progress,
              offset,
              slot,
              count,
              itemDelay: item.delay,
              startX: item.x + item.vx * flightTime,
              startY: item.y + item.vy * flightTime,
              startScale: item.scale + item.growth * flightTime,
              startTilt: item.tilt,
              itemWidth: item.width,
              parentX: pose.x,
              parentY: pose.y,
              parentSize: pose.size,
              baseAlpha: item.alpha,
              solid,
            });
            item.image.style.visibility = fp.hidden ? 'hidden' : '';
            if (fp.hidden) continue;
            setAlpha(item, fp.alpha);
            item.image.style.transform = `translate(${fp.x}px, ${fp.y}px) rotate(${fp.roll}deg) scale(${fp.scale})`;
          }
          const transform = `translate(${pose.x}px, ${match ? pose.y : pose.y - drift}px)
            ${lens(focalLength / parentScale)} rotateY(${pose.yaw}deg)
            rotate(${pose.roll}deg) scale(${pose.size / (match ? match.width : cardWidth)})`;
          if (match) {
            setAlpha(match, mix(match.alpha, 1, solid));
            match.image.style.transform = transform;
          } else {
            card.style.transform = `rotateY(${-angle}deg) ${transform}`;
          }
          continue;
        }

        const targetAngle = offset * Math.PI / 5;
        const theta = targetAngle * fold;
        const arc = mix(rowX, radius * targetAngle, grow);
        const px = theta ? arc * Math.sin(theta) / theta : rowX;
        const pz = theta ? arc * (Math.cos(theta) - 1) / theta : 0;
        // 弧线两端的大图先收窄，转向侧面时不挡住相邻的照片。
        const resize = width > cardWidth ? grow + Math.abs(offset) / 3 * grow * (1 - grow) : grow;
        const scale = mix(width / cardWidth, 1, resize);
        const z = radius * fold + pz;
        card.style.transform = `${rotationY}
          translate3d(${px}px, 0, ${z}px) rotateY(${theta}rad)
          ${lens(focalLength / Math.max(.001, flat))} rotateY(${facing}deg)
          scale(${scale})`;

        // 从前图遮住的位置退到圆环后沿，靠前后景的视差逐渐露出上边缘。
        if (rear && rearOpacity) {
          const backX = mix(px, radius * Math.sin(targetAngle), depth);
          const backZ = mix(z - radius * .2, -radius * Math.cos(targetAngle), depth);
          rear.style.transform = `${rotationY}
            translate3d(${backX}px, 0, ${backZ}px) rotateY(${Math.PI - theta}rad)
            scale(${mix(scale * .78, 1, depth)})`;
        }
      }
      return changing || (elapsed < coast && launch < 1) || (flightScale < 1 && progress < .43);
    },
    clear() {
      stage.classList.remove('gathering');
      flight.style.visibility = '';
      heading.style.opacity = heading.style.transform = heading.style.visibility = '';
      label.style.transform = '';
      for (const control of controls) control.style.opacity = '';
      if (blurred) ring.style.removeProperty('--controls');
      for (const name of names) name.style.opacity = name.style.transform = '';
      ring.style.translate = ring.style.perspective = '';
      tilt.style.transform = '';
      for (const { frontSlices, rearSlices } of edges) {
        for (const slice of frontSlices) slice.style.transform = '';
        for (const slice of rearSlices) slice.style.transform = '';
      }
      for (const item of flyers) {
        item.image.style.transform = item.image.style.zIndex = item.image.style.visibility = '';
        if (item.lastAlpha !== 1) item.image.style.removeProperty('--alpha');
      }
      for (const card of cards) {
        card.style.transform = card.style.visibility = card.style.opacity = '';
      }
    },
  };
}

export function useHeroTransition(isPhone: boolean, isZoomed: boolean, atAlbumEdge: (top: number) => boolean) {
  const navigate = useRef<((id: 'hero' | 'albums') => void) | null>(null);
  const finishFold = useRef<((step: () => void, force?: boolean) => void) | null>(null);
  useLayoutEffect(() => {
    if (isZoomed) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const hero = document.getElementById('hero')!;
    const albums = document.getElementById('albums')!;
    let animation: ReturnType<typeof gather> | undefined;
    const measureDistance = () => albums.getBoundingClientRect().top - hero.getBoundingClientRect().top;
    let distance = measureDistance();
    let atAlbums = false;
    let width = hero.offsetWidth;
    let timer = 0;
    let frame = 0;
    let touching = false;
    let position = window.scrollY;
    let offset = 0;
    let visual = position;
    let lastWheel = -Infinity;
    let lastStep = -Infinity;
    let lastDelta = 0;
    let cadence = Infinity;
    let follow: ReturnType<typeof followPhotos> | undefined;
    let followStarted = 0;
    let finishTimer = 0;
    let pendingStep: (() => void) | undefined;
    let anchor: { from: number; to: number; started: number; sample: ReturnType<typeof followAnchor> } | undefined;
    let photoFrame = 0;
    const settle = createHeroSettle(position);

    function scheduleFinish(ms: number) {
      window.clearTimeout(finishTimer);
      finishTimer = window.setTimeout(() => {
        finishTimer = 0;
        if (!animation && !anchor && !follow) return;
        const arrived = anchor ? (anchor.to === 0 ? position <= 1 : atAlbums) : position <= 1 || atAlbums;
        if (!arrived) return;
        const step = pendingStep;
        reset();
        step?.();
      }, ms);
    }

    function cancelSettle() {
      window.clearTimeout(timer);
      cancelAnimationFrame(frame);
      frame = 0;
    }

    // 只改变照片的进度，页面位置始终由浏览器控制。
    function scheduleSettle() {
      cancelSettle();
      if (touching || motion.matches || !animation || anchor) return;
      const { offset: to, delay, duration } = settle.plan(distance);
      timer = window.setTimeout(() => {
        settle.reset(position);
        const from = offset;
        if (follow || !to || (to - from) * Math.sign(to) <= 1) return;
        const start = clock();
        function step(now: number) {
          if (window.scrollY !== position) return;
          const t = ease(now - start, 0, duration);
          offset = mix(from, to, t);
          visual = position + offset;
          animation?.draw(distance, visual);
          frame = t === 1 ? 0 : requestAnimationFrame(step);
        }
        frame = requestAnimationFrame(step);
      }, delay);
    }

    function onTouch(event: TouchEvent) {
      lastWheel = -Infinity;
      touching = event.touches.length > 0;
      scheduleSettle();
    }

    function reset() {
      cancelSettle();
      window.clearTimeout(finishTimer);
      finishTimer = 0;
      finishFold.current = null;
      pendingStep = undefined;
      cancelAnimationFrame(photoFrame);
      photoFrame = 0;
      follow = undefined;
      followStarted = 0;
      anchor = undefined;
      lastWheel = -Infinity;
      lastStep = -Infinity;
      lastDelta = 0;
      cadence = Infinity;
      visual = position = window.scrollY;
      offset = 0;
      settle.reset(position);
      animation?.clear();
      animation = undefined;
    }

    function onWheel(event: WheelEvent) {
      if (event.ctrlKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return;
      if (event.deltaY < 0) pendingStep = undefined;
      lastWheel = clock();
      if (anchor) lastStep = lastWheel;
      cancelSettle();
      // 反向时让原生 scroll 立即接手。高刷屏上可能隔好几帧才收到事件，
      // 只有不足一像素等没有产生滚动的输入，才需要超时后继续原来的移动。
      if (follow && event.deltaY * lastDelta < 0) {
        cancelAnimationFrame(photoFrame);
        const deadline = lastWheel + 48;
        function resume(now: number) {
          if (now < deadline) photoFrame = requestAnimationFrame(resume);
          else draw(now);
        }
        photoFrame = requestAnimationFrame(resume);
      }
    }

    // 页面已停在分类。只接住一次新手势，沿原曲线加速收拢后再交给圆环。
    function armFoldFinish(accelerate: () => void) {
      finishFold.current = (step, force = false) => {
        // 新标签页首帧可能比滚轮停顿还长。照片还在开场的前一成时，迟到的惯性不能排队换组。
        if (pendingStep || (!force && !atAlbums && visual < distance * .1)) return;
        if (atAlbums && visual >= distance * .78) {
          reset();
          step();
          return;
        }
        pendingStep = step;
        accelerate();
        if (anchor) anchor.started = Math.min(anchor.started, clock() - 1220);
        if (follow) followStarted = Math.min(followStarted, clock() - 1120);
        scheduleFinish(150);
        if (!photoFrame) photoFrame = requestAnimationFrame(draw);
      };
    }

    // 浏览器负责吸顶，只对照片的排列进度做插值。
    function draw(now: number) {
      // 原生平滑滚动的第一帧可能只走了一个像素，只在目标端交回动画。
      const arrived = anchor ? (anchor.to === 0 ? position <= 1 : atAlbums) : position <= 1 || atAlbums;
      const target = anchor && arrived ? anchor.to : position + offset;
      const anchorExpired = Boolean(anchor && arrived && now - anchor.started >= 1350);
      const followExpired = Boolean(follow && arrived && now - followStarted >= 1250);
      visual = (anchorExpired || followExpired)
        ? target
        : anchor
          ? anchor.sample(now, target)
          : follow
            ? follow(now).value
            : target;
      if (anchor && anchor.to > 0 && atAlbums && !finishFold.current && visual !== target) {
        const currentAnchor = anchor;
        const start = clock();
        const prev = currentAnchor.sample;
        armFoldFinish(() => {
          currentAnchor.sample = (time, scroll) => {
            const t = Math.max(0, time - start);
            return prev(time + t * t / (t + 48), scroll);
          };
        });
      }
      if (atAlbums && animation && !finishFold.current && (!anchor || anchor.to > 0) && visual !== target) {
        armFoldFinish(() => {
          follow = undefined;
          anchor = undefined;
          visual = target;
        });
      }
      if (arrived && Math.abs(visual - target) <= 0.75) visual = target;
      if (visual === target) {
        follow = undefined;
        if (arrived) {
          const step = pendingStep;
          reset();
          step?.();
          return;
        }
      }
      animation ??= gather(hero, albums);
      const coasting = animation.draw(distance, visual);
      const catchingUp = Boolean(anchor && visual !== target);
      photoFrame = follow || coasting || catchingUp ? requestAnimationFrame(draw) : 0;
    }

    function onScroll() {
      const scroll = window.scrollY;
      const wasAtAlbums = atAlbums;
      atAlbums = atAlbumEdge(albums.getBoundingClientRect().top);
      if (motion.matches || scroll < 0 || scroll > distance + 1) return reset();
      // 在边界内回摆时保留正在收拢的动画或已经交回的圆环。
      if (wasAtAlbums && atAlbums && !anchor) {
        if (animation && !follow && !photoFrame) return reset();
        if (animation && !finishTimer) scheduleFinish(follow ? 1300 : 400);
        if (!animation && !follow) position = visual = scroll;
        return;
      }
      // 与后续动画帧共用时钟，首帧测量布局的耗时不应让照片突然向前跳。
      const now = clock();
      const delta = scroll - position;
      // 快滚越界后浏览器还会通知一次相同的位置，不要重启尚未播完的折叠。
      if (!delta && animation) return;
      finishFold.current = null;
      pendingStep = undefined;
      // 分类拦下的滚轮惯性不会改变页面位置，不能因此打断收拢。
      if (anchor && (touching || lastWheel !== -Infinity)) anchor = undefined;
      // 点击折返时，浏览器可能再派发一次旧方向的 scroll。等页面开始折返再接手。
      if (anchor && (scroll - anchor.from) * (anchor.to - anchor.from) < 0) return;
      if (anchor) {
        lastDelta = delta;
        position = scroll;
        if (anchor.to > 0 && atAlbums) {
          if (!finishTimer) scheduleFinish(1100);
          if (!finishFold.current) {
            const currentAnchor = anchor;
            const start = clock();
            const prev = currentAnchor.sample;
            armFoldFinish(() => {
              currentAnchor.sample = (time, target) => {
                const t = Math.max(0, time - start);
                return prev(time + t * t / (t + 48), target);
              };
            });
          }
        }
        // 同一帧可能同时收到滚动事件和补帧回调，只绘制一次。
        if (!photoFrame) photoFrame = requestAnimationFrame(draw);
        return;
      }
      const interval = lastWheel - lastStep;
      // 首次绘制耗时长时，滚轮对应的 scroll 可能晚到。第一帧仍从当前画面开始。
      const wheel = !touching && now - lastWheel < (interval > 0 || follow ? WHEEL_PAUSE : 100);
      const atBoundary = scroll <= 1 || atAlbums;
      // 停稳后换方向也算第一格。中断快滚后若折回边界，要立即消掉画面和滚动条的余差。
      const reversed = lastDelta * delta < 0
        && (interval < WHEEL_PAUSE || follow !== undefined || (atBoundary && offset !== 0));
      cadence = wheel ? wheelInterval(cadence, interval, lastDelta, delta) : Infinity;
      lastDelta = delta;
      lastStep = wheel ? lastWheel : -Infinity;
      // 触控板连续发来的细小位移直接显示，稀疏的小步滚动也要补帧。
      // 大步还没走完时，小步也要接着当前画面走，不能直接跳到滚动条的位置。
      const gapVisual = Math.abs(visual - position);
      const canDirect = follow ? gapVisual <= 6 : gapVisual <= 36;
      const direct = canDirect && ((interval > 0 && interval <= 34 && Math.abs(delta) <= 36)
        || (interval === 0 && !follow && Math.abs(delta) <= 36)
        || (Math.abs(delta) <= 4 && (interval < 80 || interval >= WHEEL_PAUSE)));
      const smooth = wheel && position >= 0 && position <= distance + 1 && !direct;
      if (!animation && !smooth && atBoundary) return reset();
      cancelAnimationFrame(photoFrame);
      cancelSettle();
      offset = releaseOffset(offset, delta, delta < 0 ? position : distance - position);
      if (reversed) offset = turnOffset(visual, scroll, offset, delta, distance);
      if (reversed || (wheel && interval >= 400)) settle.reset(position);
      position = scroll;
      settle.record(scroll, now);
      // 滚轮停靠并入同一段运动，停稳后不再启动第二段动画。
      if (smooth && !reversed) {
        const target = settle.plan(distance).offset;
        if ((target - offset) * delta > 0 && target * delta > 0) offset = target;
      }
      // 掉头时不能再采样原方向的下一帧。
      const current = reversed ? undefined : follow?.(now);
      const start = current ? now : Math.min(now, Math.max(now - 12, lastWheel));
      follow = smooth
        ? followPhotos(current?.value ?? visual, scroll + offset, current?.velocity ?? 0, delta, start, cadence, reversed, atBoundary, distance)
        : undefined;
      followStarted = follow ? now : 0;
      if (follow && atBoundary) scheduleFinish(1300);
      else if (animation && atBoundary && !finishTimer) scheduleFinish(400);
      // 页面已停在分类。只接住一次新手势，沿原曲线加速收拢后再交给圆环。
      if (follow && atAlbums && delta > 0) {
        const fold = follow;
        armFoldFinish(() => {
          const start = clock();
          follow = (time) => {
            const t = Math.max(0, time - start);
            return fold(time + t * t / (t + 64));
          };
        });
      } else if (atAlbums && animation && !follow && !anchor && !finishFold.current) {
        armFoldFinish(() => {
          visual = position + offset;
        });
      }
      // 部分浏览器在 scroll 事件中读到的还是上一帧的 CSS 飞行位置。
      // 滚轮输入和飞行动画在同一帧交接，连续输入也只画一次。
      if (wheel && (follow || !atBoundary)) photoFrame = requestAnimationFrame(draw);
      else draw(now);
      if (!wheel) scheduleSettle();
    }

    navigate.current = (id) => {
      cancelSettle();
      pendingStep = undefined;
      const to = id === 'hero' ? 0 : distance;
      if (motion.matches || position > distance + 1 || to === position || to === visual || to === anchor?.to) return;
      cancelAnimationFrame(photoFrame);
      photoFrame = 0;
      lastWheel = -Infinity;
      follow = undefined;
      offset = 0;
      const started = clock();
      anchor = { from: position, to, started, sample: followAnchor(visual, to, started, position) };
      scheduleFinish(1400);
    };

    function onClick(event: MouseEvent) {
      cancelSettle();
      if (event.defaultPrevented || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
      if (!(event.target instanceof Element)) return;
      const href = event.target.closest('a')?.getAttribute('href');
      if (href === '#albums') navigate.current?.('albums');
      if (href === '#hero') navigate.current?.('hero');
    }

    function resize() {
      const nextDistance = measureDistance();
      if (distance === nextDistance && width === hero.offsetWidth) return;
      distance = nextDistance;
      width = hero.offsetWidth;
      reset();
      onScroll();
    }

    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('wheel', onWheel, { passive: true });
    window.addEventListener('pointerdown', cancelSettle);
    window.addEventListener('pointerup', scheduleSettle);
    window.addEventListener('click', onClick);
    window.addEventListener('keydown', cancelSettle);
    window.addEventListener('touchstart', onTouch, { passive: true });
    window.addEventListener('touchend', onTouch);
    window.addEventListener('touchcancel', onTouch);
    window.addEventListener('resize', resize);
    motion.addEventListener('change', resize);
    onScroll();
    return () => {
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('wheel', onWheel);
      window.removeEventListener('pointerdown', cancelSettle);
      window.removeEventListener('pointerup', scheduleSettle);
      navigate.current = null;
      window.removeEventListener('click', onClick);
      window.removeEventListener('keydown', cancelSettle);
      window.removeEventListener('touchstart', onTouch);
      window.removeEventListener('touchend', onTouch);
      window.removeEventListener('touchcancel', onTouch);
      window.removeEventListener('resize', resize);
      motion.removeEventListener('change', resize);
      reset();
    };
  }, [isPhone, isZoomed, atAlbumEdge]);
  return { navigate, finishFold };
}

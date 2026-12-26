import { useEffect } from 'react';
import { followPhotos, turnOffset, wheelInterval, WHEEL_PAUSE } from './heroFollow';
import { createHeroSettle, releaseOffset, ROW_END, ROW_REST, ROW_START } from './heroSettle';

const mix = (from: number, to: number, t: number) => from + (to - from) * t;

function ease(progress: number, start: number, end: number) {
  const t = Math.max(0, Math.min(1, (progress - start) / (end - start)));
  return t * t * (3 - 2 * t);
}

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
  const burst = parseFloat(getComputedStyle(flight).scale) || 1;
  // 与 CSS 动画共用帧时间，接手时测量布局的耗时不会变成额外位移。
  const flightClock = () => Number(document.timeline.currentTime ?? performance.now());
  const started = flightClock();
  const coast = 200;
  let elapsed = 0;
  let peak = 0;
  const flyers = [...flight.querySelectorAll('img')].map((image) => {
    const rect = image.getBoundingClientRect();
    const style = getComputedStyle(image);
    const depth = parseFloat(style.translate.split(' ')[2]) || 0;
    const x = rect.left + rect.width / 2 - box.left - box.width / 2;
    const y = rect.top + rect.height / 2 - box.top - box.height / 2;
    const part = depth / 480;
    const speed = flightSpeed(part, parseFloat(style.animationDuration) * 1000);
    const radial = speed / Math.max(.01, part);
    return {
      image,
      x, y,
      vx: x * radial, vy: y * radial, growth: .7 * burst * speed,
      width: parseFloat(style.width),
      scale: parseFloat(style.scale) * burst,
      tilt: parseFloat(style.rotate) || 0,
      depth,
      delay: .055 * (1 - part),
      alpha: Number(style.opacity),
    };
  });

  const picker = albums.querySelector<HTMLElement>('.picker')!;
  const names = [...picker.querySelectorAll<HTMLElement>('.name')];
  const selected = names.find((name) => name.getAttribute('aria-pressed') === 'true')!;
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
  const rect = ring.getBoundingClientRect();
  const dx = box.left + box.width / 2 - rect.left - rect.width / 2;
  const dy = box.height / 2 - (rect.top - albumTop + rect.height / 2);
  const perspective = parseFloat(getComputedStyle(ring).perspective);
  // 只有平面变换时，局部透视会把弧线两端的图片压成细条。
  const hasDepth = window.matchMedia('(-webkit-transform-3d)').matches;
  const lens = (distance: number) => hasDepth ? `perspective(${distance}px)` : '';
  const radius = -new DOMMatrix(getComputedStyle(ring.querySelector('.tilt')!).transform).m43;
  const cardWidth = parseFloat(getComputedStyle(ring.querySelector('img')!).width);
  function rotation(layer: Element) {
    const { m31, m33 } = new DOMMatrix(getComputedStyle(layer).transform);
    return Math.atan2(m31, m33) * 180 / Math.PI;
  }
  const dial = ring.querySelector<HTMLElement>('.dial')!;
  const spin = ring.querySelector('.spin')!;
  const deal = ring.querySelector('.deal')!;
  const selection = deal.getAnimations()[0];
  const spinAngle = rotation(spin);
  const initial = rotation(dial) + spinAngle;
  const front = Math.round(-initial / 36);

  const cards = [...ring.querySelectorAll<HTMLElement>('.card')];
  // 每张卡片的左右两片弯曲角度相同，逐帧只算两次，避免每片重新解析一串 CSS 公式。
  const edges = [-1, 1].map((side) => ({
    width: side * cardWidth / 3,
    slices: cards.map((card) => card.querySelector<HTMLElement>(side < 0 ? '.slice:first-of-type' : '.slice:last-of-type')!),
  }));
  let previousFold = -1;
  const photos = flyers.filter(({ image }) => image.classList.contains('flyer-card'));
  const row = Array.from({ length: 7 }, (_, i) => {
    const offset = i - 3;
    const r = offset / 3;
    const card = cards[((front + offset) % cards.length + cards.length) % cards.length];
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
    const followers: { item: typeof flyers[number]; dx: number; dy: number }[] = [];
    return { card, offset, x, width, yaw: -36 * r, match, origin, followers };
  });
  // 记住每张图从哪一侧靠近主图，叠放时仍从这一侧露出边缘。
  for (const item of flyers) {
    if (row.some(({ match }) => match === item)) continue;
    const distance = ({ origin, x }: typeof row[number]) =>
      Math.hypot(item.x - origin.x, item.y - origin.y) + Math.abs(item.x - x) * .5;
    const nearest = row.reduce((a, b) => distance(a) < distance(b) ? a : b);
    const dx = item.x - nearest.origin.x;
    const dy = item.y - nearest.origin.y;
    const length = Math.max(Math.hypot(dx, dy), nearest.width * .5);
    nearest.followers.push({ item, dx: dx / length, dy: dy / length });
  }
  const rear = cards.filter((card) => !row.some((slot) => slot.card === card));

  stage.classList.add('gathering');
  for (const { image, depth } of flyers) image.style.zIndex = String(Math.round(depth));
  for (const { match } of row) {
    if (match) match.image.style.zIndex = String(500 + Math.round(match.depth));
  }
  return {
    draw(distance: number, visual: number) {
      // 收拢和卷起各占动画进度的一半。中间保持弧形，整排照片仍跟着滚动缓慢靠拢。
      const fraction = visual / distance;
      const gatherPart = Math.min(1, fraction / ROW_START);
      const foldPart = Math.max(0, (fraction - ROW_END) / (1 - ROW_END));
      const progress = (gatherPart + foldPart) / 2;
      // 先沿原方向减速，再由滚动距离延续出发时的切线。折返时逐渐消去余量，回顶不跳。
      // 滚动事件和首个动画帧的时间戳可能倒序。
      if (elapsed < coast) elapsed = Math.max(elapsed, Math.min(coast, flightClock() - started));
      peak = Math.max(peak, Math.min(24, visual));
      const carry = elapsed * (1 - elapsed / (2 * coast)) * Math.min(1, visual / Math.max(1, peak));
      const launch = ease(progress, 0, .18);
      // 750 毫秒只用来计算路径的切线长度，实际进度始终跟随滚动。
      const flightTime = mix(carry, 750, launch);
      const fold = ease(progress, .5, 1);
      const flat = 1 - fold;
      // 换组中途往回滚时，让剩下的转动自然结束。圆环展开时逐渐抵消这部分角度。
      const changing = selection?.playState === 'running';
      const turn = dial.style.transform ? rotation(dial) + spinAngle : initial;
      const angle = turn - 360 * Math.round((turn - initial) / 360) + (changing ? rotation(deal) : 0);
      const grow = mix(fold, fold * fold, .5 * ease(cardWidth / row[3].width, 1, 2));
      const drift = box.height * (ROW_REST - fraction) * .14 * flat;
      const spread = 1 + (ROW_REST - fraction) * .2;
      // 馆名沿着照片让出的空间缩到分类名的位置，手机上的分类名在弧线下方。
      const shrink = ease(progress, 0, .225);
      const headingY = (labelGap + drift) * shrink;
      heading.style.opacity = String(1 - ease(progress, .205, .267));
      heading.style.transform = `translateY(${headingY}px) scale(${mix(1, titleScale, shrink)})`;
      albums.style.setProperty('--controls', String(ease(progress, .83, .95)));
      const travel = 1 - ease(progress, .5, .89);
      const vertical = stacked ? travel : 1 - ease(progress, .65, .9);
      const appear = ease(progress, .265, .33);
      const captionY = labelY + labelGap + drift + (1 - appear) * (stacked ? 16 : -16);
      label.style.transform = `translate(${labelX * travel}px, ${captionY * vertical}px)
        scale(${mix(1, labelScale, travel)})`;
      names.forEach((name, i) => {
        const reveal = name === selected ? appear : ease(progress, .81 + i * .012, .93 + i * .012);
        name.style.setProperty('--reveal', String(reveal));
      });

      if (fold !== previousFold) {
        previousFold = fold;
        ring.style.setProperty('--fold', String(fold));
        for (const { width, slices } of edges) {
          // 围绕中片的接缝转动，避免侧面在折叠中途露出白线。
          const transform = `translateX(${width / 2}px) rotateY(${width * fold / radius}rad) translateX(${width / 2}px)`;
          for (const slice of slices) slice.style.transform = transform;
        }
        ring.style.perspective = `${perspective / Math.max(.001, fold)}px`;
      }
      ring.style.translate = `${dx * flat}px ${dy * flat + drift}px`;
      const solid = ease(progress, 0, .05);
      for (const { card, offset, x, width, yaw, origin, match, followers } of row) {
        const t = progress - origin.delay;
        const align = ease(t, 0, .36);
        const facing = yaw * (1 - ease(progress, .5 + (3 - Math.abs(offset)) * .018, .85));
        const rowX = x * spread;
        const focalLength = width * 2.45;
        // 等周围图片都收进背后，七张主图一起交给圆环。
        const flying = progress < .43;
        if (match) match.image.style.visibility = flying ? '' : 'hidden';
        card.style.visibility = match && flying ? 'hidden' : '';
        // 先排好左右顺序，再逐渐收拢上下间距。外侧稍晚落位，提前勾出弧线。
        const line = ease(t, 0, .25 + .018 * Math.abs(offset));
        const bend = 4 * align * (1 - align);
        const cx = mix(origin.x + origin.vx * flightTime, rowX, line);
        const cy = mix(origin.y + origin.vy * flightTime, drift, line)
          + (stacked ? -1 : 1) * box.height * (.065 + .006 * offset * offset) * bend;
        const size = mix(origin.width * (origin.scale + origin.growth * flightTime), width, align);
        for (const { item, dx, dy } of followers) {
          // 先靠到主图周围，跟随主图排成弧线，再从中间向两侧依次收进背后。
          const approach = ease(progress - item.delay, 0, .26);
          const end = .38 + .01 * Math.abs(offset) + item.delay * .3;
          const tuck = ease(progress, end - .17, end);
          item.image.style.visibility = tuck === 1 ? 'hidden' : '';
          if (tuck === 1) continue;
          const reach = size * (1 - tuck);
          const scale = mix(item.scale + item.growth * flightTime, mix(.72, .38, tuck) * size / item.width, approach);
          item.image.style.setProperty('--alpha', String(mix(item.alpha, 1, solid)));
          item.image.style.transform = `translate(${mix(item.x + item.vx * flightTime, cx + dx * reach * .48, approach)}px,
            ${mix(item.y + item.vy * flightTime, cy + dy * reach * .66, approach)}px)
            rotate(${item.tilt * (1 - tuck)}deg) scale(${scale})`;
        }
        if (flying) {
          const pose = `translate(${cx}px, ${match ? cy : cy - drift}px)
            ${lens(focalLength)} rotateY(${facing * align}deg)
            rotate(${origin.tilt * (1 - align)}deg) scale(${size / (match ? match.width : cardWidth)})`;
          if (match) {
            match.image.style.setProperty('--alpha', String(mix(match.alpha, 1, solid)));
            match.image.style.transform = pose;
          } else {
            card.style.transform = `rotateY(${-angle}deg) ${pose}`;
          }
          continue;
        }

        const targetAngle = offset * Math.PI / 5;
        const theta = targetAngle * fold;
        const arc = mix(rowX, radius * targetAngle, grow);
        const px = theta ? arc * Math.sin(theta) / theta : rowX;
        const pz = theta ? arc * (Math.cos(theta) - 1) / theta : 0;
        card.style.transform = `rotateY(${front * 36 * fold - angle * flat}deg)
          translate3d(${px}px, 0, ${radius * fold + pz}px) rotateY(${theta}rad)
          ${lens(focalLength / Math.max(.001, flat))} rotateY(${facing}deg)
          scale(${mix(width / cardWidth, 1, grow)})`;
      }
      rear.forEach((card, i) => {
        const size = ease(progress - i * .018, .64, .9);
        card.style.visibility = size ? '' : 'hidden';
        if (size) card.style.transform = `rotateY(calc(var(--index) * 36deg)) translateZ(${radius}px)
          scale(${size})`;
      });
      return changing || (elapsed < coast && launch < 1);
    },
    clear() {
      stage.classList.remove('gathering');
      heading.style.opacity = heading.style.transform = '';
      label.style.transform = '';
      albums.style.removeProperty('--controls');
      for (const name of names) name.style.removeProperty('--reveal');
      ring.style.translate = ring.style.perspective = '';
      ring.style.removeProperty('--fold');
      for (const { slices } of edges) {
        for (const slice of slices) slice.style.transform = '';
      }
      for (const { image } of flyers) {
        image.style.transform = image.style.zIndex = image.style.visibility = '';
        image.style.removeProperty('--alpha');
      }
      for (const card of cards) {
        card.style.transform = card.style.visibility = '';
      }
    },
  };
}

export function useHeroTransition(isPhone: boolean, isZoomed: boolean) {
  useEffect(() => {
    if (isZoomed) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const hero = document.getElementById('hero')!;
    const albums = document.getElementById('albums')!;
    let animation: ReturnType<typeof gather> | undefined;
    let distance = albums.offsetTop - hero.offsetTop;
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
    let photoFrame = 0;
    const settle = createHeroSettle(position);

    function cancelSettle() {
      window.clearTimeout(timer);
      cancelAnimationFrame(frame);
      frame = 0;
    }

    // 只改变照片的进度，页面位置始终由浏览器控制。
    function scheduleSettle() {
      cancelSettle();
      if (touching || motion.matches || !animation) return;
      const { offset: to, delay, duration } = settle.plan(distance);
      timer = window.setTimeout(() => {
        settle.reset(position);
        const from = offset;
        if (follow || !to || (to - from) * Math.sign(to) <= 1) return;
        const start = performance.now();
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
      cancelAnimationFrame(photoFrame);
      photoFrame = 0;
      follow = undefined;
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
      lastWheel = performance.now();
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

    // 浏览器负责吸顶，只对照片的排列进度做插值。
    function draw(now: number) {
      const target = position + offset;
      visual = follow ? follow(now).value : target;
      if (visual === target) {
        follow = undefined;
        if (position <= 1 || position >= distance - 1) return reset();
      }
      animation ??= gather(hero, albums);
      const coasting = animation.draw(distance, visual);
      photoFrame = follow || coasting ? requestAnimationFrame(draw) : 0;
    }

    function onScroll() {
      const scroll = window.scrollY;
      if (motion.matches || scroll < 0 || scroll > distance) return reset();
      // 与后续动画帧共用时钟，首帧测量布局的耗时不应让照片突然向前跳。
      const now = Number(document.timeline.currentTime ?? performance.now());
      const delta = scroll - position;
      const interval = lastWheel - lastStep;
      // 首次绘制耗时长时，滚轮对应的 scroll 可能晚到。第一帧仍从当前画面开始。
      const wheel = !touching && now - lastWheel < (interval > 0 ? WHEEL_PAUSE : 100);
      const atBoundary = scroll <= 1 || scroll >= distance - 1;
      // 停稳后换方向也算第一格。中断快滚后若折回边界，要立即消掉画面和滚动条的余差。
      const reversed = lastDelta * delta < 0
        && (interval < WHEEL_PAUSE || follow !== undefined || (atBoundary && offset !== 0));
      cadence = wheel ? wheelInterval(cadence, interval, lastDelta, delta) : Infinity;
      lastDelta = delta;
      lastStep = wheel ? lastWheel : -Infinity;
      // 触控板连续发来的细小位移直接显示，稀疏的小步滚动也要补帧。
      // 大步还没走完时，小步也要接着当前画面走，不能直接跳到滚动条的位置。
      const direct = Math.abs(visual - position) <= 36 && ((interval <= 34 && Math.abs(delta) <= 36)
        || (Math.abs(delta) <= 4 && (interval < 80 || interval >= WHEEL_PAUSE)));
      const smooth = wheel && position >= 0 && position <= distance && !direct;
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
        ? followPhotos(current?.value ?? visual, scroll + offset, current?.velocity ?? 0, delta, start, cadence, reversed, atBoundary)
        : undefined;
      // 部分浏览器在 scroll 事件中读到的还是上一帧的 CSS 飞行位置。
      // 滚轮输入和飞行动画在同一帧交接，连续输入也只画一次。
      if (wheel) photoFrame = requestAnimationFrame(draw);
      else draw(now);
      if (!wheel) scheduleSettle();
    }

    function resize() {
      const nextDistance = albums.offsetTop - hero.offsetTop;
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
      window.removeEventListener('keydown', cancelSettle);
      window.removeEventListener('touchstart', onTouch);
      window.removeEventListener('touchend', onTouch);
      window.removeEventListener('touchcancel', onTouch);
      window.removeEventListener('resize', resize);
      motion.removeEventListener('change', resize);
      reset();
    };
  }, [isPhone, isZoomed]);
}

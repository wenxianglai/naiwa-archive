import { drawFilmFrame, fade, travel } from './tourTransition.ts';

type FrogEntry = {
  node: HTMLElement;
  dist: number;
  side: number;
};

// 导览和合影之间保留各自的锚点。导览向上退场，合影标题逐行落位，奶蛙从中间向两侧依次升起。
export function createLineupTransition(
  tour: HTMLElement,
  lineup: HTMLElement,
  enter: HTMLElement,
  gallery: HTMLElement,
  footer: HTMLElement | null = null,
) {
  const tourHeading = tour.querySelector<HTMLElement>('.big')!;
  const tourRow = tour.querySelector<HTMLElement>('.tour-row')!;
  const tourNext = tour.querySelector<HTMLElement>('.next')!;
  const endHeading = lineup.querySelector<HTMLElement>('.big')!;
  const endLines = [...endHeading.querySelectorAll<HTMLElement>('span')];
  const allFrogs = [...gallery.querySelectorAll<HTMLElement>('.lineup-row > div')];

  let span = 0;
  let target = 0;
  let lastEndpoint: number | undefined;
  let progress = 0;
  let last = 0;
  let interval = 16;
  let frame = 0;
  let enterIsSticky = false;
  let still: HTMLCanvasElement | undefined;
  let frogs: FrogEntry[] = [];

  function measureFrogs() {
    const canStyle = typeof getComputedStyle === 'function';
    const visible = canStyle
      ? allFrogs.filter((node) => getComputedStyle(node).display !== 'none')
      : allFrogs;
    // 手机布局会用 CSS order 重排合影顺序，按横向实际位置排序才能保证波浪从视觉中心向两侧展开。
    const ordered = visible
      .map((node, index) => ({
        node,
        x: typeof node.getBoundingClientRect === 'function'
          ? node.getBoundingClientRect().left
          : (node.offsetLeft ?? index),
      }))
      .sort((a, b) => a.x - b.x);
    const center = (ordered.length - 1) / 2;
    frogs = ordered.map(({ node }, i) => ({
      node,
      dist: center > 0 ? Math.abs(i - center) / center : 0,
      side: center > 0 ? (i - center) / center : 0,
    }));
    enterIsSticky = canStyle && getComputedStyle(enter).position === 'sticky';
  }

  function clear() {
    if (frame) cancelAnimationFrame(frame);
    frame = last = 0;
    interval = 16;
    if (!span) return;
    span = 0;
    // 无条件清理 .enter 的行内样式，避免从桌面端缩到手机端后覆盖 sticky 隐藏位移。
    for (const element of [tourHeading, tourRow, tourNext, ...endLines, enter, ...allFrogs, ...(footer ? [footer] : [])]) {
      element.style.transform = element.style.opacity = '';
    }
    tour.classList.remove('paging');
    lineup.classList.remove('paging');
    gallery.classList.remove('paging');
    if (still) {
      still.hidden = true;
      still.width = still.height = 0;
      still = undefined;
    }
    frogs = [];
  }

  function draw(now: number) {
    frame = 0;
    // 与导览翻页一致：限制偶发掉帧时的单帧位移，连续低帧率时放宽到约 30 帧每秒。
    const elapsed = last ? Math.max(0, now - last) : 16;
    const step = Math.min(elapsed, Math.max(16, interval * 1.25), 32) / 600;
    if (elapsed > 0) interval = elapsed;
    last = now;
    progress += Math.max(-step, Math.min(step, target - progress));
    if (progress === target && (progress === 0 || progress === 1)) {
      const returnedToTour = progress === 0;
      clear();
      if (returnedToTour) tour.dispatchEvent(new Event('tourready'));
      return;
    }
    const p = travel(progress);
    const offset = (target - p) * span;

    // 导览整体随滚动向上退场并轻缩，底部箭头最先淡出。
    tourHeading.style.transform = `translateY(${offset + .12 * p * span}px) scale(${1 - .14 * p})`;
    tourHeading.style.opacity = String(1 - fade(p, .06, .58));
    tourRow.style.transform = `translateY(${offset + .16 * p * span}px) scale(${1 - .20 * p})`;
    tourRow.style.opacity = String(1 - fade(p, .08, .62));
    tourNext.style.transform = `translateY(${offset}px)`;
    tourNext.style.opacity = String(1 - fade(p, 0, .18));

    // 合影保持在导览下方依次入场，错峰上浮但不会提前压到导览上。
    endLines.forEach((line, i) => {
      const delay = i * .06;
      const lineP = fade(p, .12 + delay, .88 + delay * .6);
      const lineLeft = 1 - lineP;
      const y = offset + (.08 + i * .04) * span * lineLeft;
      line.style.transform = `translateY(${y}px) scale(${1 - .10 * lineLeft})`;
      line.style.opacity = String(fade(p, .12 + delay, .68 + delay));
    });

    // 手机端的按钮是 sticky，交给 CSS 控制位置，避免与脚本位移冲突。
    if (!enterIsSticky) {
      const btnP = fade(p, .20, .92);
      const btnLeft = 1 - btnP;
      const y = offset + .12 * span * btnLeft;
      enter.style.transform = `translateY(${y}px) scale(${1 - .10 * btnLeft})`;
      enter.style.opacity = String(fade(p, .20, .78));
    }

    // 合影奶蛙从中间向两侧依次升起，落地时由微倾转正。
    for (const { node, dist, side } of frogs) {
      const start = .16 + .14 * dist;
      const end = .86 + .14 * dist;
      const u = Math.max(0, Math.min(1, (p - start) / (end - start)));
      const eased = 1 - (1 - u) ** 2.4;
      const rem = 1 - eased;
      const rise = (.10 + .08 * dist) * span;
      const y = offset + rise * rem;
      const tilt = side * 3.5 * rem;
      node.style.transform = `translateY(${y}px) scale(${1 - .12 * rem}) rotate(${tilt.toFixed(2)}deg)`;
      node.style.opacity = String(fade(u, 0, .55));
    }

    if (footer) {
      const footerP = fade(p, .24, .96);
      const footerLeft = 1 - footerP;
      footer.style.transform = `translateY(${offset + .12 * span * footerLeft}px)`;
      footer.style.opacity = String(fade(p, .30, .94));
    }

    if (progress !== target) frame = requestAnimationFrame(draw);
  }

  function update(
    tourTop: number,
    lineupTop: number,
    tailBottom: number,
    viewportHeight: number,
    direct: boolean,
  ) {
    const tailHeight = tailBottom - lineupTop;
    const distance = Math.min(viewportHeight, tailHeight);
    if (distance <= 0 || tourTop > 1 || lineupTop > viewportHeight + 1) {
      lastEndpoint = undefined;
      return clear();
    }
    const endTop = viewportHeight - distance;
    const rawTarget = lineupTop >= viewportHeight - 1
      ? 0
      : lineupTop <= endTop + 1
        ? 1
        : (viewportHeight - lineupTop) / distance;
    // 拖动滚动条停在极近端点时直接吸附，避免残余 .paging 类和行内样式。
    target = rawTarget <= .005 ? 0 : rawTarget >= .995 ? 1 : rawTarget;
    if (target === 0 || target === 1) lastEndpoint = target;
    if (!span) {
      if (target === 0 || target === 1) return;
      progress = lastEndpoint ?? (target < .5 ? 0 : 1);
      measureFrogs();
      tour.classList.add('paging');
      lineup.classList.add('paging');
      gallery.classList.add('paging');
      // 离开导览前往合影时同样用静态帧缩放淡出，避免途中切换视频图层合成。
      if (progress === 0) {
        const film = drawFilmFrame(tour);
        if (film) {
          film.video.pause();
          still = film.still;
          still.hidden = false;
        }
      }
    }
    span = distance;
    if (direct) progress = target;
    if (frame) cancelAnimationFrame(frame);
    draw(Number(document.timeline.currentTime ?? performance.now()));
  }

  return { update, clear, isActive: () => span > 0 };
}

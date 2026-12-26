// 分类和导览保留各自的锚点。只移动内容，浏览器仍负责滚动、停靠和链接定位。
export function createTourTransition(albums: HTMLElement, tour: HTMLElement) {
  const picker = albums.querySelector<HTMLElement>('.picker')!;
  const ring = albums.querySelector<HTMLElement>('.ring-box')!;
  const heading = tour.querySelector<HTMLElement>('.big')!;
  const row = tour.querySelector<HTMLElement>('.tour-row')!;
  const down = albums.querySelector<HTMLElement>('.next')!;
  const next = tour.querySelector<HTMLElement>('.next')!;
  let height = 0;
  let target = 0;
  let lastEndpoint: number | undefined;
  let progress = 0;
  let last = 0;
  let frame = 0;

  function clear() {
    if (frame) cancelAnimationFrame(frame);
    frame = last = 0;
    if (!height) return;
    height = 0;
    for (const element of [picker, ring, heading, row, down, next]) {
      element.style.transform = element.style.opacity = '';
    }
  }

  function draw(now: number) {
    frame = 0;
    // 一次翻页的原生滚动在部分浏览器中会突然跨过两三百像素。
    // 限制画面每帧走过的距离，慢滚时直接跟随，停稳后撤掉所有变换。
    const step = Math.min(40, last ? Math.max(0, now - last) : 16) / 540;
    last = now;
    progress += Math.max(-step, Math.min(step, target - progress));
    if (progress === 0 || progress === 1) return clear();
    const p = progress * progress * (3 - 2 * progress);
    const left = 1 - p;
    const offset = (target - p) * height;
    // 圆环稍晚于分类名退场，视频沿同一个方向从下方展开。
    function place(node: HTMLElement, dy: number, scale: number, opacity: number) {
      node.style.transform = `translateY(${offset + dy * height}px) scale(${scale})`;
      node.style.opacity = String(Math.max(0, Math.min(1, opacity)));
    }
    place(picker, .19 * p, 1 - .32 * p, 1.4 - p * 1.6);
    place(ring, .32 * p, 1 - .46 * p, 1.72 - p * 1.8);
    place(heading, -.24 * left, 1 - .22 * left, p * 1.85 - .08);
    place(row, -.36 * left, 1 - .34 * left, p * 1.92 - .18);
    place(down, 0, 1, 1 - 5 * p);
    place(next, 0, 1, 1 - 5 * left);
    if (progress !== target) frame = requestAnimationFrame(draw);
  }

  function update(albumTop: number, tourTop: number, direct: boolean) {
    const distance = tourTop - albumTop;
    if (distance <= 0 || albumTop > 1 || tourTop < -1) {
      lastEndpoint = undefined;
      return clear();
    }
    // 手机地址栏和开场留白会产生亚像素，和页面导航使用相同的到站容差。
    target = albumTop >= -1 ? 0 : tourTop <= 1 ? 1 : -albumTop / distance;
    if (target === 0 || target === 1) lastEndpoint = target;
    if (!height) {
      if (target === 0 || target === 1) return;
      // 首帧可能已经滚过中点，从上次停靠的一端起步。
      progress = lastEndpoint ?? (target < .5 ? 0 : 1);
    }
    height = distance;
    if (direct) progress = target;
    // 原生滚动和内容的位移要在同一帧抵消，不能等下一次绘制再修正。
    if (frame) cancelAnimationFrame(frame);
    draw(Number(document.timeline.currentTime ?? performance.now()));
  }

  return { update, clear };
}

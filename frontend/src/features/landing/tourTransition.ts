// 中间一半匀速移动，首尾各用四分之一的时间加速、减速。
export function travel(t: number) {
  if (t < .25) return 8 * t * t / 3;
  if (t > .75) return 1 - 8 * (1 - t) ** 2 / 3;
  return (t - .125) * 4 / 3;
}

export function fade(p: number, start: number, end: number) {
  const t = Math.max(0, Math.min(1, (p - start) / (end - start)));
  return t * t * (3 - 2 * t);
}

// 暂停的视频仍使用视频图层。用当前帧做缩放和淡出，避免途中切换视频合成方式。
export function drawFilmFrame(tour: Element) {
  const video = tour.querySelector<HTMLVideoElement>('video');
  if (!video?.videoWidth || video.readyState < 2 || video.seeking) return;
  const still = tour.querySelector<HTMLCanvasElement>('.film-still');
  if (!still) return;
  const context = still.getContext('2d', { alpha: false });
  if (!context) return;
  if (still.width !== video.videoWidth) still.width = video.videoWidth;
  if (still.height !== video.videoHeight) still.height = video.videoHeight;
  context.drawImage(video, 0, 0);
  return { video, still };
}

// 分类和导览保留各自的锚点。只移动内容，浏览器仍负责滚动、停靠和链接定位。
export function createTourTransition(albums: HTMLElement, tour: HTMLElement) {
  const picker = albums.querySelector<HTMLElement>('.picker')!;
  const ring = albums.querySelector<HTMLElement>('.ring-box')!;
  const tilt = albums.querySelector<HTMLElement>('.tilt')!;
  let overlay: HTMLElement | null = null;
  let still: HTMLCanvasElement | undefined;
  const heading = tour.querySelector<HTMLElement>('.big')!;
  const row = tour.querySelector<HTMLElement>('.tour-row')!;
  let down: HTMLElement;
  const next = tour.querySelector<HTMLElement>('.next')!;
  let height = 0;
  let target = 0;
  let lastEndpoint: number | undefined;
  let progress = 0;
  let last = 0;
  let interval = 16;
  let frame = 0;

  function clear() {
    if (frame) cancelAnimationFrame(frame);
    frame = last = 0;
    interval = 16;
    if (!height) return;
    height = 0;
    for (const element of [picker, ring, heading, row, down, next]) {
      element.style.transform = element.style.opacity = '';
    }
    tilt.style.scale = '';
    if (overlay) overlay.style.scale = '';
    overlay = null;
    tour.classList.remove('paging');
    if (still) {
      still.hidden = true;
      still.width = still.height = 0;
      still = undefined;
    }
  }

  function draw(now: number) {
    frame = 0;
    // 一次翻页的原生滚动在部分浏览器中会突然跨过两三百像素。
    // 限制画面每帧走过的距离，慢滚时直接跟随，停稳后撤掉所有变换。
    // 偶尔丢帧时沿用上一帧的节奏。连续低帧率则放宽到约 30 帧每秒。
    const elapsed = last ? Math.max(0, now - last) : 16;
    const step = Math.min(elapsed, Math.max(16, interval * 1.25), 32) / 600;
    if (elapsed > 0) interval = elapsed;
    last = now;
    progress += Math.max(-step, Math.min(step, target - progress));
    if (progress === target && (progress === 0 || progress === 1)) {
      clear();
      if (progress === 1) tour.dispatchEvent(new Event('tourready'));
      return;
    }
    const p = travel(progress);
    const left = 1 - p;
    const offset = (target - p) * height;
    // 圆环稍晚于分类名退场，视频沿同一个方向从下方展开。
    function place(node: HTMLElement, dy: number, scale: number, opacity: number) {
      node.style.transform = `translateY(${offset + dy * height}px) scale(${scale})`;
      node.style.opacity = String(opacity);
    }
    place(picker, .19 * p, 1 - .32 * p, 1 - fade(p, .12, .86));
    // 只缩放模糊层里的照片和前面的登录卡片。缩放模糊层本身会让 GPU 在半途切换模糊半径。
    place(ring, .32 * p, 1, 1 - fade(p, .2, .9));
    const scale = String(1 - .46 * p);
    tilt.style.scale = scale;
    if (overlay) overlay.style.scale = scale;
    place(heading, -.24 * left, 1 - .22 * left, fade(p, .08, .7));
    place(row, -.36 * left, 1 - .34 * left, fade(p, .12, .78));
    place(down, 0, 1, 1 - fade(p, 0, .18));
    place(next, 0, 1, 1 - fade(left, 0, .18));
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
      // 选到最后一项时，分类的下一项按钮会换成导览链接。
      down = albums.querySelector<HTMLElement>('.next')!;
      overlay = albums.querySelector<HTMLElement>('.in-front');
      tour.classList.add('paging');
      if (progress === 1) {
        const film = drawFilmFrame(tour);
        if (film) {
          film.video.pause();
          still = film.still;
          still.hidden = false;
        }
      }
    }
    height = distance;
    if (direct) progress = target;
    // 原生滚动和内容的位移要在同一帧抵消，不能等下一次绘制再修正。
    if (frame) cancelAnimationFrame(frame);
    draw(Number(document.timeline.currentTime ?? performance.now()));
  }

  return { update, clear, isActive: () => height > 0 };
}

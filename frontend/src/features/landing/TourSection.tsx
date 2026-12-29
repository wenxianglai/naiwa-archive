import type { CSSProperties } from 'react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createWaveState, stepWave, tickWaveWeight, type WaveState } from './albumWave';
import { NextArrow } from './NextArrow';
import { drawFilmFrame } from './tourTransition';
import { useArrowKeys } from './useArrowKeys';

// 导览：一段视频，旁边是各个步骤。点步骤，视频跳过去；视频放到哪里，步骤就跟到哪里。
// 加一步时，还要改下面两段视频的 starts、STEP_COLORS，以及 index.css 里 .progress 的高
const STEPS = [
  { name: '逛图片墙', text: '奶蛙都在「探索」这面墙上。' },
  { name: '给它点赞', text: '点一下图片，点赞就会出现。' },
  { name: '查看详情', text: '看看它的标签，还能保存原图。' },
  { name: '按分类找', text: '想要哪种表情，去合集里翻一翻。' },
  { name: '看排行榜', text: '看看大家最喜欢谁，也给它点个赞。' },
  { name: '回到主页', text: '点赞过的，都替你存好了。' },
  { name: '编辑资料', text: '改个昵称，档案馆就有你的名字了。' },
] as const;

// 宽屏和手机各有一段视频。starts 是上面每一步从第几秒开始
const FILMS = {
  wide: {
    src: '/video/visit-desktop.mp4',
    poster: '/images/poster-desktop.webp',
    label: '演示视频：从逛图片墙到编辑个人主页',
    starts: [0, 8.033, 12.033, 20.3, 28.567, 36.9, 44.5],
  },
  phone: {
    src: '/video/visit-phone.mp4',
    poster: '/images/poster-phone.webp',
    label: '演示视频：在手机上从逛图片墙到编辑个人主页',
    starts: [0, 5.533, 9.533, 16.5, 24.333, 31.7, 37.333],
  },
} as const;

// 名称的颜色。第一个是选中的，后面离它越远越浅。有几个名称，就要有几种颜色
const STEP_COLORS = ['#1D1D1F', '#737377', '#9A9A9F', '#B4B4B9', '#C4C4C9', '#CFCFD4', '#D8D8DC'];

const DESKTOP_TICKS = 41;
const PHONE_TICKS = 64;
const TOTAL_HEIGHT = (STEPS.length - 1) * 60 + 118; // 当前一步 118，其余各高 60（见 index.css）

// 映射到 0..STEPS.length 空间以复用 albumWave 的弹簧波峰、尾波与悬停涟漪。
function tourWaveTarget(step: number, part: number, isPhone: boolean): number {
  if (isPhone) return step + part;
  return ((step * 60 + 20 + part * (118 - 40)) / TOTAL_HEIGHT) * STEPS.length;
}

function tourHoverTarget(hoverStep: number | null, activeStep: number): number | null {
  if (hoverStep === null || hoverStep === activeStep) return null;
  const centerY = hoverStep < activeStep ? hoverStep * 60 + 30 : hoverStep * 60 + 88;
  return (centerY / TOTAL_HEIGHT) * STEPS.length;
}

// 短暂缓冲时不创建提示图层，避免与视频首帧争用 GPU。
function FilmWait() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setVisible(true), 200);
    return () => window.clearTimeout(timer);
  }, []);

  return visible && (
    <span className="film-wait loading-label" role="status">
      <span className="loading-mark" aria-hidden="true" />
      正在缓冲…
    </span>
  );
}

export function TourSection({ isPhone, isCurrent }: { isPhone: boolean; isCurrent: boolean }) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stepsRef = useRef<HTMLOListElement | null>(null);
  const progressRef = useRef<HTMLDivElement | null>(null);
  const waveRef = useRef<WaveState>(createWaveState(tourWaveTarget(0, 0, isPhone)));
  const hoverStepRef = useRef<number | null>(null);
  const waveRafRef = useRef(0);
  const waveLastTimeRef = useRef(0);

  const [step, setStep] = useState(0); // 视频放到第几步，从 0 数起
  const [part, setPart] = useState(0); // 这一步放了多少，从 0 到 1
  const [isWaiting, setIsWaiting] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [isPlaying, setIsPlaying] = useState(
    () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  );

  // 下面的两段代码只在页面打开时执行一次，用 ref 才读得到最新的值
  const film = isPhone ? FILMS.phone : FILMS.wide;
  const filmRef = useRef(film);
  filmRef.current = film;
  const downloadRef = useRef<AbortController | null>(null);

  const stepRef = useRef(step);
  stepRef.current = step;
  const partRef = useRef(part);
  partRef.current = part;
  const isPhoneRef = useRef(isPhone);
  isPhoneRef.current = isPhone;
  const isCurrentRef = useRef(isCurrent);
  isCurrentRef.current = isCurrent;
  const isPlayingRef = useRef(isPlaying);
  isPlayingRef.current = isPlaying;

  const stepNamesCtrlRef = useRef<{ show: (s: number, instant?: boolean) => void; follow: (s: number) => void } | null>(
    null,
  );
  const filmCtrlRef = useRef<{ visit: (s: number) => void; toggle: () => void } | null>(null);

  // 手机上的步骤名称排成一行，当前的一步靠在最左边。用手指或触控板滑动，停稳以后，换到最靠左的那一步。
  // 宽屏上名称竖着排，不能滑动，这里的代码不起作用
  useEffect(() => {
    const list = stepsRef.current;
    if (!isPhone || !list) return;

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let current = stepRef.current;
    let touch: { x: number; y: number; left: number } | null = null;
    let swipeStart: number | null = null;
    let stopTimer = 0;

    const offsets = () => {
      const items = [...list.children] as HTMLElement[];
      const firstLeft = items[0]?.offsetLeft ?? 0;
      return items.map((item) => item.offsetLeft - firstLeft);
    };

    // 把当前的一步移到最左边。用键盘选名称时，移的是选到的那个
    function align(isInstant?: boolean) {
      const focused = list!.querySelector(':focus-visible');
      const items = [...list!.children];
      const index = focused ? items.indexOf(focused.closest('li')!) : current;
      const target = offsets()[index];
      if (target !== undefined) {
        list!.scrollTo({ left: target, behavior: isInstant || motion.matches ? 'instant' : 'smooth' });
      }
    }

    function endSwipe() {
      window.clearTimeout(stopTimer);
      touch = null;
      swipeStart = null;
    }

    function settle() {
      if (touch || swipeStart === null) return;
      const left = list!.scrollLeft;
      const moved = Math.abs(left - swipeStart) > 1;
      endSwipe();
      if (!moved) return;
      const distances = offsets().map((offset) => Math.abs(offset - left));
      const nearest = distances.indexOf(Math.min(...distances));
      if (nearest !== current) {
        current = nearest;
        filmCtrlRef.current?.visit(nearest);
      }
    }

    // 浏览器完成惯性滚动和吸附后才换步骤。旧浏览器可能没有 scrollend。
    function waitForStop() {
      if (touch || swipeStart === null) return;
      window.clearTimeout(stopTimer);
      stopTimer = window.setTimeout(settle, 160);
    }

    function onTouch(event: TouchEvent) {
      if (event.type === 'touchcancel' || event.touches.length > 1) return endSwipe();
      if (event.type === 'touchend') {
        touch = null;
        return waitForStop();
      }
      const { clientX, clientY } = event.touches[0];
      if (event.type === 'touchstart') {
        window.clearTimeout(stopTimer);
        touch = { x: clientX, y: clientY, left: list!.scrollLeft };
      } else if (touch && swipeStart === null) {
        const dx = Math.abs(clientX - touch.x);
        const dy = Math.abs(clientY - touch.y);
        if (Math.max(dx, dy) <= 6) return;
        if (dx <= dy) return endSwipe();
        swipeStart = touch.left;
      }
    }

    function onWheel(event: WheelEvent) {
      if (event.ctrlKey || Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
      swipeStart ??= list!.scrollLeft;
      waitForStop();
    }

    function onFocus() {
      if (!touch && list!.querySelector(':focus-visible')) align();
    }

    function onMotionChange() {
      if (motion.matches && swipeStart === null) align(true);
    }

    const events = ['touchstart', 'touchmove', 'touchend', 'touchcancel'] as const;
    for (const type of events) list.addEventListener(type, onTouch, { passive: true });
    list.addEventListener('wheel', onWheel, { passive: true });
    list.addEventListener('scroll', waitForStop);
    list.addEventListener('scrollend', settle);
    list.addEventListener('focusin', onFocus);
    motion.addEventListener('change', onMotionChange);

    stepNamesCtrlRef.current = {
      // 选了一步，或者窗口大小变了
      show(nextStep, isInstant) {
        current = nextStep;
        endSwipe();
        align(isInstant);
      },
      // 视频放到了第几步。正在滑动时不动
      follow(nextStep) {
        if (nextStep === current) return;
        current = nextStep;
        if (swipeStart === null) align();
      },
    };

    return () => {
      window.clearTimeout(stopTimer);
      stepNamesCtrlRef.current = null;
      for (const type of events) list.removeEventListener(type, onTouch);
      list.removeEventListener('wheel', onWheel);
      list.removeEventListener('scroll', waitForStop);
      list.removeEventListener('scrollend', settle);
      list.removeEventListener('focusin', onFocus);
      motion.removeEventListener('change', onMotionChange);
    };
  }, [isPhone]);

  // 视频的播放和跳转
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    let isInView = false;
    let goal: number | null = null; // 正要跳去第几步。到达以前，步骤不跟着视频变
    let misses = 0; // 连着几次没跳到
    let downloadUrl = '';

    // WebKit 即使设置了 preload="none"，赋值 src 时也会初始化播放器。
    // 开场和分类只显示封面，直到需要播放或跳转才接入视频。
    function ensureSource() {
      if (!video!.hasAttribute('src')) video!.src = filmRef.current.src;
    }

    function play() {
      ensureSource();
      video!.play().catch((error: unknown) => {
        // 浏览器不让视频自己播放，例如 iPhone 的低电量模式。按钮变回“播放”，点一下就开始
        if (error instanceof Error && error.name === 'NotAllowedError') {
          isPlayingRef.current = false;
          setIsPlaying(false);
        }
      });
    }

    function aim() {
      if (goal !== null) video!.currentTime = filmRef.current.starts[goal] + 0.02;
    }

    function seek(next: number) {
      ensureSource();
      goal = next;
      misses = 0;
      aim();
    }

    // 换了视频文件以后，从当前这一步接着放
    function resume() {
      seek(goal ?? stepRef.current);
      if (isPlayingRef.current && isInView) play();
    }

    async function downloadFilm() {
      if (downloadRef.current) return;
      const download = new AbortController();
      downloadRef.current = download;
      const { signal } = download;
      setIsDownloading(true);
      try {
        const blob = await (await fetch(filmRef.current.src, { signal })).blob();
        if (signal.aborted) return;
        URL.revokeObjectURL(downloadUrl);
        downloadUrl = URL.createObjectURL(blob);
        video!.src = downloadUrl;
        resume();
      } catch {
        if (signal.aborted) return;
        downloadRef.current = null;
        goal = null;
        setIsWaiting(false);
      } finally {
        if (!signal.aborted) setIsDownloading(false);
      }
    }

    // 连着跳几次时，浏览器偶尔会停在前一次的位置，所以没跳到就再试一次。
    // 两次都没跳到，说明服务器不能从中间读文件，只能把整段视频先下载下来
    function checkArrival() {
      if (goal === null || video!.seeking) return;
      const hasArrived = Math.abs(video!.currentTime - filmRef.current.starts[goal]) < 1;
      if (hasArrived || (misses > 0 && video!.currentSrc.startsWith('blob:'))) {
        goal = null;
      } else if (misses === 0) {
        misses = 1;
        aim();
      } else {
        void downloadFilm();
      }
    }

    function onLoadedMetadata() {
      if (!video!.seeking) aim();
    }

    function onTimeUpdate() {
      if (goal !== null) return;
      const { starts } = filmRef.current;
      const time = video!.currentTime;
      const newStep = Math.max(0, starts.filter((start) => time >= start - 0.05).length - 1);
      const end = starts[newStep + 1] ?? video!.duration;
      const span = end - starts[newStep];
      const progress = span > 0 ? Math.max(0, Math.min(1, (time - starts[newStep]) / span)) : 0;

      if (newStep !== stepRef.current) {
        stepRef.current = newStep;
        setStep(newStep);
        stepNamesCtrlRef.current?.follow(newStep);
      }
      setPart(progress);
    }

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    function onMotionChange() {
      if (!motion.matches) return;
      isPlayingRef.current = false;
      setIsPlaying(false);
      video!.pause();
    }
    motion.addEventListener('change', onMotionChange);

    // 首帧解码后准备回滚用的画布。真正回滚时再取当前帧，播放期间不逐帧复制。
    const tour = video.closest('.tour')!;
    function prepareStill() {
      if (!motion.matches && !tour.classList.contains('paging')) drawFilmFrame(tour);
    }
    function autoplay() {
      if (isInView && isPlayingRef.current && !tour.classList.contains('paging')) play();
    }
    tour.addEventListener('tourready', autoplay);
    const observer = new IntersectionObserver(
      (entries) => {
        isInView = entries[entries.length - 1].intersectionRatio >= .25;
        if (!isPlayingRef.current) return;
        if (isInView) autoplay();
        else video.pause();
      },
      { threshold: 0.25 },
    );
    observer.observe(video);

    video.muted = true; // 有声音的视频，浏览器不让它自己播放
    video.addEventListener('loadeddata', prepareStill);
    video.addEventListener('loadedmetadata', onLoadedMetadata);
    video.addEventListener('seeked', checkArrival);
    video.addEventListener('error', downloadFilm);
    video.addEventListener('timeupdate', onTimeUpdate);

    filmCtrlRef.current = {
      // 跳到某一步，从头播放
      visit(next) {
        stepRef.current = next;
        isPlayingRef.current = true;
        setStep(next);
        setPart(0);
        setIsPlaying(true);
        seek(next);
        play();
      },
      toggle() {
        const nextPlaying = !isPlayingRef.current;
        isPlayingRef.current = nextPlaying;
        setIsPlaying(nextPlaying);
        if (nextPlaying) play();
        else video.pause();
      },
    };

    return () => {
      observer.disconnect();
      tour.removeEventListener('tourready', autoplay);
      motion.removeEventListener('change', onMotionChange);
      video.removeEventListener('loadeddata', prepareStill);
      video.removeEventListener('loadedmetadata', onLoadedMetadata);
      video.removeEventListener('seeked', checkArrival);
      video.removeEventListener('error', downloadFilm);
      video.removeEventListener('timeupdate', onTimeUpdate);
      URL.revokeObjectURL(downloadUrl);
    };
  }, []);

  // 窗口变宽或变窄以后，例如转动手机，换成另一段视频
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (video.hasAttribute('src') && video.getAttribute('src') !== film.src) {
      setIsWaiting(false);
      setIsDownloading(false);
      video.src = film.src;
      video.currentTime = film.starts[stepRef.current] + 0.02;
      if (isPlayingRef.current) void video.play().catch(() => {});
    }
    stepNamesCtrlRef.current?.show(stepRef.current, true);
    return () => {
      downloadRef.current?.abort();
      downloadRef.current = null;
    };
  }, [film.src, film.starts]);

  // 去某一步，视频从这一步的开头放起
  const prefersReducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function paintProgress() {
    const container = progressRef.current;
    if (!container) return;
    const nodes = container.children;
    const count = nodes.length;
    if (!count) return;
    const state = waveRef.current;
    const crestPlace = state.pos / STEPS.length;
    const phone = isPhoneRef.current;
    for (let i = 0; i < count; i++) {
      const node = nodes[i] as HTMLElement;
      const place = (i + 0.5) / count;
      const weight = tickWaveWeight(place * STEPS.length, state);
      const palest = place < crestPlace ? 0.36 : 0.17;
      const opacity = palest + (1 - palest) * weight;
      const scaleX = phone ? 1 + 1.2 * weight : 0.38 + 0.62 * weight;
      const scaleY = phone ? (7 + 11 * weight) / 18 : 1 + 1.6 * weight;
      node.style.transform = `scale(${scaleX.toFixed(4)}, ${scaleY.toFixed(4)})`;
      node.style.opacity = opacity.toFixed(4);
    }
  }

  function kickWave() {
    const target = tourWaveTarget(stepRef.current, partRef.current, isPhoneRef.current);
    if (prefersReducedMotion() || !isCurrentRef.current) {
      cancelAnimationFrame(waveRafRef.current);
      waveRafRef.current = 0;
      waveRef.current = createWaveState(target);
      paintProgress();
      return;
    }
    if (waveRafRef.current) return;
    waveLastTimeRef.current = 0;
    const tick = (now: number) => {
      const dt = waveLastTimeRef.current ? (now - waveLastTimeRef.current) / 1000 : 1 / 60;
      waveLastTimeRef.current = now;
      const nextTarget = tourWaveTarget(stepRef.current, partRef.current, isPhoneRef.current);
      const hover = isPhoneRef.current ? null : tourHoverTarget(hoverStepRef.current, stepRef.current);
      const moving = stepWave(waveRef.current, nextTarget, hover, dt);
      paintProgress();
      if (moving) waveRafRef.current = requestAnimationFrame(tick);
      else waveRafRef.current = 0;
    };
    waveRafRef.current = requestAnimationFrame(tick);
  }

  useLayoutEffect(() => {
    if (!isCurrent || prefersReducedMotion()) {
      hoverStepRef.current = null;
      cancelAnimationFrame(waveRafRef.current);
      waveRafRef.current = 0;
      waveRef.current = createWaveState(tourWaveTarget(step, part, isPhone));
      paintProgress();
      return;
    }
    kickWave();
  }, [step, part, isPhone, isCurrent]);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onMotionChange = () => {
      if (motion.matches) {
        hoverStepRef.current = null;
        cancelAnimationFrame(waveRafRef.current);
        waveRafRef.current = 0;
        waveRef.current = createWaveState(tourWaveTarget(stepRef.current, partRef.current, isPhoneRef.current));
        paintProgress();
      }
    };
    motion.addEventListener('change', onMotionChange);
    return () => {
      motion.removeEventListener('change', onMotionChange);
      cancelAnimationFrame(waveRafRef.current);
      waveRafRef.current = 0;
    };
  }, []);

  function visitStep(next: number) {
    hoverStepRef.current = null;
    stepNamesCtrlRef.current?.show(next);
    filmCtrlRef.current?.visit(next);
  }

  // 去上一步（-1）或下一步（1），到头了就绕回来。焦点在步骤的名称上时，跟着换
  function moveStep(way: number) {
    const next = (step + way + STEPS.length) % STEPS.length;
    const steps = stepsRef.current;
    if (steps?.contains(document.activeElement)) steps.querySelectorAll('button')[next].focus();
    visitStep(next);
  }

  useArrowKeys(isCurrent, moveStep);

  const tickCount = isPhone ? PHONE_TICKS : DESKTOP_TICKS;

  return (
    <section id="tour" className="tour" aria-label="使用导览">
      <h2 className="big">跟着我逛一圈</h2>
      <div className="tour-row">
        <div className="film">
          <div className="film-box">
            <canvas className="film-still" hidden aria-hidden="true" />
            {/* 视频有 3 到 4 MB，比整页的图片还大，所以滚到这里、开始播放时才下载。在那以前显示封面 */}
            <video
              ref={videoRef}
              loop
              muted
              playsInline
              preload="none"
              poster={film.poster}
              aria-label={film.label}
              onWaiting={() => setIsWaiting(true)}
              onPlaying={() => setIsWaiting(false)}
              onPause={() => setIsWaiting(false)}
              onError={() => setIsWaiting(false)}
              onEmptied={() => setIsWaiting(false)}
            />
            {isPlaying && isCurrent && (isWaiting || isDownloading) && <FilmWait />}
            <button
              type="button"
              className="skip skip-back"
              aria-label="上一步"
              onClick={() => moveStep(-1)}
            />
            <button
              type="button"
              className="skip skip-next"
              aria-label="下一步"
              onClick={() => moveStep(1)}
            />
          </div>
          <button
            type="button"
            className="play"
            aria-label={isPlaying ? '暂停演示' : '播放演示'}
            onClick={() => filmCtrlRef.current?.toggle()}
          >
            <span>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path opacity={isPlaying ? 1 : 0} d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" />
                <path opacity={isPlaying ? 0 : 1} d="M8 5l11 7-11 7z" />
              </svg>
            </span>
          </button>
        </div>

        <div className="guide">
          <div ref={progressRef} className="progress" aria-hidden="true">
            {Array.from({ length: tickCount }, (_, i) => (
              <span key={i} className="tick" />
            ))}
          </div>
          <ol
            ref={stepsRef}
            className="steps"
            onMouseLeave={() => {
              hoverStepRef.current = null;
              kickWave();
            }}
          >
            {STEPS.map((item, i) => (
              <li key={item.name} className="step" data-current={i === step}>
                <button
                  type="button"
                  aria-current={i === step ? 'step' : undefined}
                  style={{ '--color': STEP_COLORS[Math.abs(i - step)] } as CSSProperties}
                  onMouseEnter={() => {
                    if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;
                    hoverStepRef.current = i;
                    kickWave();
                  }}
                  onClick={() => visitStep(i)}
                >
                  <span className="arrow">
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M2 12h18M12.5 4l8 8-8 8" />
                    </svg>
                  </span>
                  <span className="name">{item.name}</span>
                </button>
                <p className="step-text">{item.text}</p>
              </li>
            ))}
          </ol>
          <p key={step} className="step-text">{STEPS[step].text}</p>
        </div>
      </div>
      <NextArrow to="lineup" />
    </section>
  );
}

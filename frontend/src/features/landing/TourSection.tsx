import type { CSSProperties, RefObject } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useArrowKeys } from './useArrowKeys';

// 导览：一段视频，旁边是各个步骤。点步骤，视频跳过去；视频放到哪里，步骤就跟到哪里。
// 加一步时，还要改下面两段视频的 starts、STEP_COLORS，以及 index.css 里 .progress 的高
const STEPS = [
  { name: '逛图片墙', text: '奶蛙都在「探索」这面墙上。' },
  { name: '给它点赞', text: '点一下图片，点赞就会出现。' },
  { name: '查看详情', text: '看它的来历和标签，还能保存原图。' },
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
    starts: [0, 8.033, 13.567, 22, 30.267, 38.6, 46.2],
  },
  phone: {
    src: '/video/visit-phone.mp4',
    poster: '/images/poster-phone.webp',
    label: '演示视频：在手机上从逛图片墙到编辑个人主页',
    starts: [0, 5.533, 9, 15.967, 23.8, 31.167, 36.8],
  },
} as const;

// 名称的颜色。第一个是选中的，后面离它越远越浅。有几个名称，就要有几种颜色
const STEP_COLORS = ['#1D1D1F', '#737377', '#9A9A9F', '#B4B4B9', '#C4C4C9', '#CFCFD4', '#D8D8DC'];

// 视频的进度，放过的部分颜色深，正放到的地方最长。part 是这一步放了多少，从 0 到 1
function progressTicks(step: number, part: number, isPhone: boolean) {
  const count = isPhone ? 64 : 41;
  // 宽屏上和右边的步骤对齐：当前的一步高 118，其他各高 60（见 index.css）。
  // 放一步的时候，从它的上边往下 20 的地方，走到离它的下边 20 的地方
  const total = (STEPS.length - 1) * 60 + 118;
  const here = isPhone ? (step + part) / STEPS.length : (step * 60 + 20 + part * (118 - 40)) / total;
  const reach = isPhone ? 0.09 : 66 / total;
  const [shortest, longest] = isPhone ? [7, 18] : [13, 27];

  return Array.from({ length: count }, (_, i) => {
    const place = (i + 0.5) / count;
    const near = Math.max(0, 1 - Math.abs(place - here) / reach);
    const weight = near * near * (3 - 2 * near); // 两头变化慢，中间变化快
    const palest = place < here ? 0.4 : 0.17;
    const alpha = palest + (0.72 - palest) * weight;
    return {
      length: (shortest + (longest - shortest) * weight).toFixed(1),
      color: `rgba(29, 29, 31, ${alpha.toFixed(2)})`,
    };
  });
}

export function TourSection({
  isPhone,
  sectionRef,
}: {
  isPhone: boolean;
  sectionRef: RefObject<HTMLElement | null>;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stepsRef = useRef<HTMLOListElement | null>(null);

  const [step, setStep] = useState(0); // 视频放到第几步，从 0 数起
  const [part, setPart] = useState(0); // 这一步放了多少，从 0 到 1
  const [isPlaying, setIsPlaying] = useState(
    () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  );

  // 下面的两段代码只在页面打开时执行一次，用 ref 才读得到最新的值
  const film = isPhone ? FILMS.phone : FILMS.wide;
  const filmRef = useRef(film);
  filmRef.current = film;

  const stepRef = useRef(step);
  stepRef.current = step;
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
    if (!list) return;

    let current = stepRef.current;
    let isTouching = false; // 手指还按着
    let isByHand = false; // 现在的滚动是用手滑的，不是下面的 align 滚的
    let hasSwiped = false;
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
      const lessMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
      const target = offsets()[index];
      if (target !== undefined) {
        list!.scrollTo({ left: target, behavior: isInstant || lessMotion.matches ? 'auto' : 'smooth' });
      }
    }

    function endSwipe() {
      window.clearTimeout(stopTimer);
      isByHand = false;
      hasSwiped = false;
    }

    function onMove(event: Event & { targetTouches?: TouchList }) {
      if (event.targetTouches) {
        isTouching = event.targetTouches.length > 0;
      }
      if (event.type === 'touchmove' || event.type === 'wheel') isByHand = true;
      if (event.type === 'scroll' && isByHand) hasSwiped = true;

      // 手指离开，并且停稳以后
      window.clearTimeout(stopTimer);
      if (isTouching) return;
      stopTimer = window.setTimeout(() => {
        const wasSwiped = hasSwiped;
        endSwipe();
        const listOffsets = offsets();
        const distances = listOffsets.map((offset) => Math.abs(offset - list!.scrollLeft));
        const nearest = distances.indexOf(Math.min(...distances));
        if (wasSwiped && nearest !== current) {
          stepNamesCtrlRef.current?.show(nearest);
          filmCtrlRef.current?.visit(nearest);
        } else {
          align();
        }
      }, 160);
    }

    const events = ['touchstart', 'touchmove', 'touchend', 'touchcancel', 'wheel', 'scroll', 'focusin'] as const;
    for (const type of events) list.addEventListener(type, onMove, { passive: true });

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
        if (!hasSwiped) align();
      },
    };

    return () => {
      window.clearTimeout(stopTimer);
      for (const type of events) list.removeEventListener(type, onMove);
    };
  }, []);

  // 视频的播放和跳转
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    let isInView = false;
    let goal: number | null = null; // 正要跳去第几步。到达以前，步骤不跟着视频变
    let misses = 0; // 连着几次没跳到
    let downloadToken: object | null = null; // 正在进行或已经完成的下载，见 downloadFilm
    let downloadUrl = '';

    function play() {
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
      if (downloadToken) return;
      const mine = {};
      downloadToken = mine;
      try {
        const blob = await (await fetch(filmRef.current.src)).blob();
        if (mine !== downloadToken) return;
        URL.revokeObjectURL(downloadUrl);
        downloadUrl = URL.createObjectURL(blob);
        video!.src = downloadUrl;
        resume();
      } catch {
        if (mine !== downloadToken) return;
        downloadToken = null;
        goal = null;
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
      const newPart = Math.round(progress * 8) / 8; // 每一步只分 8 格，不用每次都重画

      if (newStep !== stepRef.current) {
        stepRef.current = newStep;
        setStep(newStep);
        stepNamesCtrlRef.current?.follow(newStep);
      }
      setPart(newPart);
    }

    // 看得到四分之一以上才放
    const observer = new IntersectionObserver(
      (entries) => {
        isInView = entries[entries.length - 1]?.isIntersecting ?? false;
        if (!isPlayingRef.current) return;
        if (isInView) play();
        else video.pause();
      },
      { threshold: 0.25 },
    );
    observer.observe(video);

    video.muted = true; // 有声音的视频，浏览器不让它自己播放
    video.src = filmRef.current.src;
    video.poster = filmRef.current.poster;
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
    if (video.getAttribute('src') !== film.src) {
      video.src = film.src;
      video.poster = film.poster;
      video.currentTime = film.starts[stepRef.current] + 0.02;
      if (isPlayingRef.current) void video.play().catch(() => {});
    }
    stepNamesCtrlRef.current?.show(stepRef.current, true);
  }, [film.src, film.poster, film.starts]);

  const visitStep = useCallback((next: number) => {
    stepNamesCtrlRef.current?.show(next);
    filmCtrlRef.current?.visit(next);
  }, []);

  // 去上一步（-1）或下一步（1），到头了就绕回来。焦点在步骤的名称上时，跟着换
  function moveStep(way: number) {
    const next = (step + way + STEPS.length) % STEPS.length;
    const steps = stepsRef.current;
    if (steps?.contains(document.activeElement)) steps.querySelectorAll('button')[next].focus();
    visitStep(next);
  }

  useArrowKeys(sectionRef, moveStep);

  const ticks = progressTicks(step, part, isPhone);

  return (
    <section ref={sectionRef} id="tour" className="tour" aria-label="使用导览">
      <h2 className="big">跟着我逛一圈</h2>
      <div className="tour-row">
        <div className="film">
          <div className="film-box">
            {/* 视频有 3 到 4 MB，比整页的图片还大，所以滚到这里、开始播放时才下载。在那以前显示封面 */}
            <video ref={videoRef} loop muted playsInline preload="none" aria-label={film.label} />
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
              {isPlaying ? (
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" />
                </svg>
              ) : (
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M8 5l11 7-11 7z" />
                </svg>
              )}
            </span>
          </button>
        </div>

        <div className="guide">
          <div className="progress" aria-hidden="true">
            {ticks.map((t, i) => (
              <span
                key={i}
                className="tick"
                style={{ '--length': `${t.length}px`, '--color': t.color } as CSSProperties}
              />
            ))}
          </div>
          <ol ref={stepsRef} className="steps">
            {STEPS.map((item, i) => (
              <li key={item.name} className="step" data-current={i === step}>
                <button
                  type="button"
                  aria-current={i === step ? 'step' : undefined}
                  style={{ '--color': STEP_COLORS[Math.abs(i - step)] } as CSSProperties}
                  onClick={() => visitStep(i)}
                >
                  <span className="step-number">{i + 1}</span>
                  <span className="name">{item.name}</span>
                </button>
                <p className="step-text">{item.text}</p>
              </li>
            ))}
          </ol>
          <p className="step-text">{STEPS[step].text}</p>
        </div>
      </div>
    </section>
  );
}

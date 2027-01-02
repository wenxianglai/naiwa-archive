import type { CSSProperties, MouseEvent as ReactMouseEvent, Ref } from 'react';
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { createWaveState, stepWave, tickRowPos, tickVisual, tickWaveWeight, type WaveState } from './albumWave';
import { NextArrow } from './NextArrow';
import { useArrowKeys } from './useArrowKeys';
import { rotation, useRing } from './useRing';

const tenPictures = (kind: string) =>
  Array.from({ length: 10 }, (_, i) => `/images/ring-${kind}-${i + 1}.webp`);

// 可以选的合集，以及圆环上的十张图片
const ALBUMS = [
  { label: '经典原图', pictures: tenPictures('classic') },
  { label: '抽象梗图', pictures: tenPictures('meme') },
  { label: '二创艺术', pictures: tenPictures('fanart') },
  { label: '形态变体', pictures: tenPictures('variant') },
  { label: '场景艺术', pictures: tenPictures('scene') },
  // 最后一项是登录卡片，背后的圆环上，前五个合集各有两张
  {
    label: '查看分类',
    pictures: [
      '/images/ring-classic-2.webp',
      '/images/ring-meme-2.webp',
      '/images/ring-fanart-1.webp',
      '/images/ring-variant-2.webp',
      '/images/ring-scene-2.webp',
      '/images/ring-classic-5.webp',
      '/images/ring-meme-5.webp',
      '/images/ring-fanart-2.webp',
      '/images/ring-variant-5.webp',
      '/images/ring-scene-5.webp',
    ],
  },
] as const;

// 名称的颜色。第一个是选中的，后面离它越远越浅。有几个名称，就要有几种颜色
const ALBUM_COLORS = ['#1D1D1F', '#737377', '#9A9A9F', '#BCBCC1', '#CFCFD4', '#DEDEE2'];

const SLICES = [0, 1, 2];
const DESKTOP_TICK_COUNT = 9 * ALBUMS.length;
const PHONE_TICK_COUNT = 6 * ALBUMS.length;

export type AlbumControls = {
  canStep: (direction: number) => boolean;
  step: (direction: number) => void;
  reset: () => void;
};

export function AlbumsSection({ isPhone, isCurrent, ref }: {
  isPhone: boolean;
  isCurrent: boolean;
  ref: Ref<AlbumControls>;
}) {
  const ringRef = useRef<HTMLDivElement | null>(null);
  const pickedRef = useRef<HTMLButtonElement | null>(null);
  const ticksRef = useRef<HTMLDivElement | null>(null);
  const waveRef = useRef<WaveState>(createWaveState(0));
  const hoverRef = useRef<number | null>(null);
  const rafRef = useRef(0);
  const lastTimeRef = useRef(0);
  const albumRef = useRef(0);
  const isCurrentRef = useRef(isCurrent);
  const perRowRef = useRef(isPhone ? 6 : 9);
  const [{ album, turn }, setSelection] = useState({ album: 0, turn: 0 });
  albumRef.current = album;
  isCurrentRef.current = isCurrent;
  perRowRef.current = isPhone ? 6 : 9;
  const [shown, setShown] = useState<{ index: number; previous: number | null; origin: number | null; rewind: boolean }>({
    index: 0, previous: null, origin: null, rewind: false,
  });
  const [picked, setPicked] = useState<{ index: number; x: number; y: number } | null>(null);
  const [exitingLogin, setExitingLogin] = useState(false);
  const [closingPicked, setClosingPicked] = useState<{ src: string; x: number; y: number; key: number } | null>(null);
  const [outgoingPicked, setOutgoingPicked] = useState<{ src: string; x: number; key: number } | null>(null);
  const wasShowingLoginRef = useRef(false);
  const ghostKeyRef = useRef(0);
  const exitTimersRef = useRef<{ login?: number; close?: number; outgoing?: number }>({});

  const prefersReducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const visible = shown.rewind && shown.previous !== null ? shown.previous : shown.index;
  const { label, pictures } = ALBUMS[visible];
  const nameOf = (index: number) => `${label}，第 ${index + 1} 张`;
  const isLastAlbum = album === ALBUMS.length - 1;
  const spreading = visible !== album;
  const previous = shown.previous === null ? null : ALBUMS[shown.previous].pictures;
  const phase = spreading ? 'spread' : previous ? 'enter' : undefined;
  const direction = shown.previous !== null && shown.previous > shown.index ? -1 : 1;

  function revealDelay(index: number) {
    if (shown.origin === null) return '0ms';
    const x = Math.sin((index * 36 + shown.origin) * Math.PI / 180);
    return `${25 * (1 - direction * x)}ms`;
  }

  // 收拢和换图可以分别折返，等两者都到位才移除旧图。圆环自转不参与等待。
  useLayoutEffect(() => {
    if (!phase) return;
    const ring = ringRef.current!;
    const spin = ring.querySelector('.spin')!;
    const transitions = spin.getAnimations({ subtree: true })
      .filter(a => a instanceof CSSTransition && a.transitionProperty === 'transform');
    let cancelled = false;
    function finish() {
      if (cancelled) return;
      const previous = spreading && transitions.length && isCurrent ? visible : null;
      // 只在换入新组时按圆环朝向错开照片。连续折返不再等待。
      const origin = previous === null ? null : rotation(ring.querySelector('.dial')!)
        + rotation(ring.querySelector('.deal')!) + rotation(spin);
      setShown({ index: album, previous, origin, rewind: false });
    }
    if (!transitions.length || !isCurrent) finish();
    else Promise.allSettled(transitions.map(a => a.finished)).then(finish);
    return () => { cancelled = true; };
  }, [album, phase, visible, spreading, isCurrent]);

  // 点开一张图片。用键盘点开时，焦点从圆环移到点开的图片上，所以要用 flushSync 让它马上出现
  function pick(index: number, event: ReactMouseEvent) {
    if (spreading || isLastAlbum) return; // 登录卡片背后的图片点不开
    if (!isCurrent) return; // 用键盘滚到了别的一节，焦点还留在圆环上。这时按回车，不在看不见的地方点开图片
    window.clearTimeout(exitTimersRef.current.close);
    window.clearTimeout(exitTimersRef.current.outgoing);
    setClosingPicked(null);
    setOutgoingPicked(null);
    const byKeyboard = ringRef.current?.contains(document.activeElement);
    // 从触点朝圆环中心靠拢一小段。键盘选中的图片已经在正前方。
    const box = event.detail ? ringRef.current?.getBoundingClientRect() : null;
    const x = box ? (event.clientX - box.left - box.width / 2) * 0.16 : 0;
    const y = box ? (event.clientY - box.top - box.height / 2) * 0.16 : 0;
    flushSync(() => setPicked({ index, x, y }));
    if (byKeyboard) pickedRef.current?.focus({ preventScroll: true });
  }

  // 收起点开的图片。用键盘收起时，焦点回到圆环上的同一张
  function unpick(restoreFocus = pickedRef.current?.matches(':focus-visible')) {
    if (picked === null) return;
    window.clearTimeout(exitTimersRef.current.outgoing);
    setOutgoingPicked(null);
    if (isCurrent && !prefersReducedMotion()) {
      const key = ++ghostKeyRef.current;
      window.clearTimeout(exitTimersRef.current.close);
      setClosingPicked({ src: pictures[picked.index], x: picked.x, y: picked.y, key });
      exitTimersRef.current.close = window.setTimeout(() => {
        setClosingPicked((prev) => (prev?.key === key ? null : prev));
      }, 220);
    }
    flushSync(() => setPicked(null));
    if (restoreFocus) ringRef.current?.querySelectorAll('button')[picked.index].focus({ preventScroll: true });
  }

  // 手机上选中合集才加载。宽屏开始滚动后分批预取其余合集，末组只缺登录图。
  useEffect(() => {
    if (isPhone) return;
    let next = 1;
    let frame = 0;
    function preload() {
      const pictures = next === ALBUMS.length - 1 ? ['/images/signin-flag.webp'] : ALBUMS[next].pictures;
      for (const src of pictures) {
        const image = new Image();
        image.fetchPriority = 'low';
        image.src = src;
      }
      if (++next < ALBUMS.length) frame = requestAnimationFrame(preload);
    }
    function start() {
      if (window.scrollY <= 0) return;
      window.removeEventListener('scroll', start);
      frame = requestAnimationFrame(preload);
    }
    window.addEventListener('scroll', start);
    start();
    return () => {
      window.removeEventListener('scroll', start);
      cancelAnimationFrame(frame);
    };
  }, [isPhone]);

  // 点开了一张图片时，按 Esc，或者点这一节以外的地方，也收起来
  useEffect(() => {
    if (picked === null) return;
    const handleOutsideClick = (event: MouseEvent) => {
      if (event.target instanceof Element && !event.target.closest('.albums')) unpick();
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // 刚从 #albums 进入时，浏览器可能把焦点退回页面。已经移到别的控件时则留在那里。
      unpick(document.activeElement === document.body || document.activeElement === pickedRef.current);
    };
    window.addEventListener('click', handleOutsideClick);
    window.addEventListener('keydown', handleEscape);
    return () => {
      window.removeEventListener('click', handleOutsideClick);
      window.removeEventListener('keydown', handleEscape);
    };
  }, [picked]);

  // 换到第几个合集，从 0 数起
  function showAlbum(next: number) {
    unpick();
    hoverRef.current = null;
    if (next === album) return;
    // 手机没有预取其它合集。用旧照片收拢的时间开始加载选中的一组。
    if (isPhone && isCurrent && next !== shown.index && next !== shown.previous) {
      for (const src of ALBUMS[next].pictures) {
        const image = new Image();
        image.src = src;
      }
    }
    // 折返时保留同一对图片和层叠顺序，让浏览器从当前位移直接反向。
    if (next === shown.index || next === shown.previous) {
      setShown({ ...shown, previous: shown.previous ?? shown.index, origin: null, rewind: next !== shown.index });
    }
    // 直接点选也只转过一张。键盘选中照片时保留它在正前方的位置。
    const step = ringRef.current?.contains(document.activeElement) ? 0 : Math.sign(next - album);
    setSelection({ album: next, turn: isCurrent ? turn - step : 0 });
  }

  function paintTicks() {
    const container = ticksRef.current;
    if (!container) return;
    const nodes = container.children;
    const perRow = perRowRef.current;
    const state = waveRef.current;
    for (let i = 0; i < nodes.length; i++) {
      const node = nodes[i] as HTMLElement;
      const weight = tickWaveWeight(tickRowPos(i, perRow), state);
      const { scaleX, scaleY, opacity } = tickVisual(weight);
      node.style.transform = `scale(${scaleX.toFixed(4)}, ${scaleY.toFixed(4)})`;
      node.style.opacity = opacity.toFixed(4);
    }
  }

  function kickWave() {
    if (prefersReducedMotion() || !isCurrentRef.current) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
      waveRef.current = createWaveState(albumRef.current);
      paintTicks();
      return;
    }
    if (rafRef.current) return;
    lastTimeRef.current = 0;
    const tick = (now: number) => {
      const dt = lastTimeRef.current ? (now - lastTimeRef.current) / 1000 : 1 / 60;
      lastTimeRef.current = now;
      const moving = stepWave(waveRef.current, albumRef.current, hoverRef.current, dt);
      paintTicks();
      if (moving) rafRef.current = requestAnimationFrame(tick);
      else rafRef.current = 0;
    };
    rafRef.current = requestAnimationFrame(tick);
  }

  useLayoutEffect(() => {
    if (!isCurrent || prefersReducedMotion()) {
      hoverRef.current = null;
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
      waveRef.current = createWaveState(album);
      paintTicks();
      return;
    }
    kickWave();
  }, [album, isCurrent, isPhone]);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onMotionChange = () => {
      if (motion.matches) {
        hoverRef.current = null;
        cancelAnimationFrame(rafRef.current);
        rafRef.current = 0;
        waveRef.current = createWaveState(albumRef.current);
        paintTicks();
      }
    };
    motion.addEventListener('change', onMotionChange);
    return () => {
      motion.removeEventListener('change', onMotionChange);
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
    };
  }, []);

  // 离开这一节，点开的图片和退场残影都立即收起来
  useEffect(() => {
    if (isCurrent) return;
    window.clearTimeout(exitTimersRef.current.login);
    window.clearTimeout(exitTimersRef.current.close);
    window.clearTimeout(exitTimersRef.current.outgoing);
    setPicked(null);
    setExitingLogin(false);
    setClosingPicked(null);
    setOutgoingPicked(null);
  }, [isCurrent]);

  useEffect(() => () => {
    window.clearTimeout(exitTimersRef.current.login);
    window.clearTimeout(exitTimersRef.current.close);
    window.clearTimeout(exitTimersRef.current.outgoing);
  }, []);

  useImperativeHandle(ref, () => ({
    canStep: direction => picked !== null || (direction > 0 ? !isLastAlbum : album > 0),
    step(direction) {
      if (picked !== null) return unpick();
      const next = album + direction;
      if (ALBUMS[next]) showAlbum(next);
    },
    reset() {
      if (album !== 0) showAlbum(0);
    },
  }));

  function movePreview(way: number) {
    if (picked === null) return;
    const nextIndex = (picked.index + way + pictures.length) % pictures.length;
    if (!prefersReducedMotion()) {
      const key = ++ghostKeyRef.current;
      window.clearTimeout(exitTimersRef.current.outgoing);
      setOutgoingPicked({ src: pictures[picked.index], x: -way * 24, key });
      exitTimersRef.current.outgoing = window.setTimeout(() => {
        setOutgoingPicked((prev) => (prev?.key === key ? null : prev));
      }, 240);
      setPicked({ index: nextIndex, x: way * 24, y: 0 });
    } else {
      setOutgoingPicked(null);
      setPicked({ index: nextIndex, x: 0, y: 0 });
    }
  }

  const moveRing = useRing(ringRef, movePreview);

  useArrowKeys(isCurrent, (way) => {
    if (picked === null) moveRing(way);
    else movePreview(way);
  });

  const showLogin = isLastAlbum && !spreading;
  const ringLook = showLogin ? 'blurred' : picked !== null ? 'hidden' : undefined;
  const tickCount = isPhone ? PHONE_TICK_COUNT : DESKTOP_TICK_COUNT;

  useEffect(() => {
    const prev = wasShowingLoginRef.current;
    wasShowingLoginRef.current = showLogin;
    if (showLogin || !isCurrent) {
      window.clearTimeout(exitTimersRef.current.login);
      setExitingLogin(false);
      return;
    }
    if (prev && !showLogin && !prefersReducedMotion()) {
      window.clearTimeout(exitTimersRef.current.login);
      setExitingLogin(true);
      exitTimersRef.current.login = window.setTimeout(() => setExitingLogin(false), 260);
    }
  }, [showLogin, isCurrent]);

  return (
    <section className="albums" aria-label="分类合集">
      {picked !== null && <div className="backdrop" aria-hidden="true" onClick={() => unpick()} />}

      <div className="picker">
        <div ref={ticksRef} className="picker-ticks" aria-hidden="true">
          {Array.from({ length: tickCount }, (_, i) => (
            <span key={i} className="tick" />
          ))}
        </div>

        <div
          className="picker-names"
          role="group"
          aria-label="选择合集"
          onMouseLeave={() => {
            hoverRef.current = null;
            kickWave();
          }}
        >
          {ALBUMS.map((item, i) => (
            <button
              key={item.label}
              type="button"
              className="name"
              aria-pressed={i === album}
              style={{ '--color': ALBUM_COLORS[Math.abs(i - album)] } as CSSProperties}
              onMouseEnter={() => {
                if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return;
                hoverRef.current = i;
                kickWave();
              }}
              onClick={() => showAlbum(i)}
            >
              <span className="arrow">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M2 12h18M12.5 4l8 8-8 8" />
                </svg>
              </span>
              <span>{item.label}</span>
            </button>
          ))}
        </div>
      </div>

      <div
        className="ring-box"
        onKeyDown={(event) => {
          // 按住回车不放只算一次，不然图片会不停地点开又收起
          if (event.repeat && event.key === 'Enter') event.preventDefault();
        }}
      >
        <div
          ref={ringRef}
          className="ring"
          data-look={ringLook}
          inert={picked !== null} // 圆环还在淡出时，焦点也不能再回到上面
        >
          <div className="tilt">
            <div className="dial">
              <div
                className="deal"
                data-phase={phase}
                data-rewind={shown.rewind || undefined}
                style={{ '--deal-angle': `${turn * 36}deg`, '--direction': direction } as CSSProperties}
              >
                <div className="spin">
                  {ALBUMS[shown.index].pictures.map((src, index) => (
                    <div
                      key={index} // 换合集时只换图片，键盘选到的位置不变
                      className="card"
                      style={{
                        '--index': index,
                        '--lift': index % 2 ? -1 : 1,
                        '--delay': revealDelay(index),
                      } as CSSProperties}
                      onClick={(event) => pick(index, event)}
                    >
                      {SLICES.map((slice) => (
                        <span key={slice} className="slice" style={{ '--index': slice } as CSSProperties}>
                          <img key={src} src={src} alt="" />
                          {previous && previous[index] !== src && <img key={previous[index]} src={previous[index]} alt="" />}
                        </span>
                      ))}
                      {/* 给键盘和读屏软件用，看不见。鼠标和手指点的是图片，点不到它 */}
                      {!isLastAlbum && <button type="button" aria-label={nameOf(index)} />}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>

        {picked !== null && (
          <div className="in-front spotlight" onClick={() => unpick()}>
            {outgoingPicked && (
              <span
                key={outgoingPicked.key}
                className="picked-photo picked-outgoing"
                aria-hidden="true"
                style={{ '--offset': `${outgoingPicked.x}px 0px` } as CSSProperties}
                onAnimationEnd={() => setOutgoingPicked((prev) => (prev?.key === outgoingPicked.key ? null : prev))}
              >
                <img src={outgoingPicked.src} alt="" />
              </span>
            )}
            <button
              ref={pickedRef}
              type="button"
              className="picked-card"
              aria-label={`${nameOf(picked.index)}，返回合集`}
            >
              {/* 只替换画面，连续按方向键时焦点留在同一个按钮上。 */}
              <span
                key={picked.index}
                className="picked-photo"
                style={{ '--offset': `${picked.x}px ${picked.y}px` } as CSSProperties}
              >
                <img src={pictures[picked.index]} alt="" />
              </span>
            </button>
          </div>
        )}

        {closingPicked && picked === null && (
          <div className="in-front spotlight spotlight-exit" aria-hidden="true">
            <span
              key={closingPicked.key}
              className="picked-photo picked-exit"
              style={{ '--offset': `${closingPicked.x}px ${closingPicked.y}px` } as CSSProperties}
              onAnimationEnd={() => setClosingPicked((prev) => (prev?.key === closingPicked.key ? null : prev))}
            >
              <img src={closingPicked.src} alt="" />
            </span>
          </div>
        )}

        {showLogin && (
          <div className="in-front">
            <div className="signin" role="region" aria-label="登录">
              <img className="signin-frog" src="/images/signin-flag.webp" alt="" width={495} height={509} />
              <div className="signin-card">
                <h2>登录，查看更多表情包</h2>
                <Link className="pill" to="/login">
                  登录
                </Link>
              </div>
            </div>
          </div>
        )}

        {exitingLogin && !showLogin && (
          <div className="in-front in-front-exit" aria-hidden="true">
            <div
              className="signin-exit"
              onAnimationEnd={(event) => {
                if (event.target === event.currentTarget) setExitingLogin(false);
              }}
            >
              <img className="signin-frog" src="/images/signin-flag.webp" alt="" width={495} height={509} />
              <div className="signin-card">
                <h2>登录，查看更多表情包</h2>
                <span className="pill">登录</span>
              </div>
            </div>
          </div>
        )}
      </div>
      {isLastAlbum ? <NextArrow to="tour" /> : (
        <button type="button" className="next" aria-label={`往下看${ALBUMS[album + 1].label}`}
          onClick={() => showAlbum(album + 1)}>
          <Icon name="double-chevron-down" />
        </button>
      )}
    </section>
  );
}

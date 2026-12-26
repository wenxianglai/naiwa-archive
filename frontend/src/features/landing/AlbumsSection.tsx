import type { CSSProperties, MouseEvent as ReactMouseEvent } from 'react';
import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link } from 'react-router-dom';
import { NextArrow } from './NextArrow';
import { useArrowKeys } from './useArrowKeys';
import { useRing } from './useRing';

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

// 合集名称旁边的一排刻度，选中的名称旁边最长、最深
function albumTicks(album: number, isPhone: boolean) {
  const count = isPhone ? 35 : 51;
  const [shortest, longest] = isPhone ? [7, 15] : [13, 27];
  const [palest, darkest] = [0.17, 0.6];

  return Array.from({ length: count }, (_, i) => {
    const place = ((i + 0.5) / count) * ALBUMS.length; // 这一格在第几个名称旁边
    const distance = Math.abs(place - (album + 0.5)); // 离选中的名称有几个名称远
    const near = Math.max(0, Math.min(1, 1 - (distance - 0.36) / 0.46)); // 0.36 以内最长，0.82 以外最短
    const weight = near * near * (3 - 2 * near); // 两头变化慢，中间变化快
    const alpha = palest + (darkest - palest) * weight;
    return {
      length: (shortest + (longest - shortest) * weight).toFixed(1),
      color: `rgba(29, 29, 31, ${alpha.toFixed(2)})`,
    };
  });
}

export function AlbumsSection({ isPhone, isCurrent, pauseUntil }: {
  isPhone: boolean;
  isCurrent: boolean;
  pauseUntil: number;
}) {
  const sectionRef = useRef<HTMLElement | null>(null);
  const ringRef = useRef<HTMLDivElement | null>(null);
  const pickedRef = useRef<HTMLButtonElement | null>(null);
  const [{ album, turn, angle }, setSelection] = useState({ album: 0, turn: 'b', angle: '18deg' });
  const [picked, setPicked] = useState<{ index: number; x: number; y: number } | null>(null);

  const { label, pictures } = ALBUMS[album];
  const nameOf = (index: number) => `${label}，第 ${index + 1} 张`;
  const isLastAlbum = album === ALBUMS.length - 1;

  // 点开一张图片。用键盘点开时，焦点从圆环移到点开的图片上，所以要用 flushSync 让它马上出现
  function pick(index: number, event: ReactMouseEvent) {
    if (isLastAlbum) return; // 登录卡片背后的图片点不开
    if (!isCurrent) return; // 用键盘滚到了别的一节，焦点还留在圆环上。这时按回车，不在看不见的地方点开图片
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
    flushSync(() => setPicked(null));
    if (restoreFocus) ringRef.current?.querySelectorAll('button')[picked.index].focus({ preventScroll: true });
  }

  // 先把图片都加载好，换合集时马上能看到
  useEffect(() => {
    for (const { pictures } of ALBUMS) {
      for (const src of pictures) new Image().src = src;
    }
    new Image().src = '/images/signin-flag.webp';
  }, []);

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
  function showAlbum(next: number, forward = next > album) {
    unpick();
    if (next === album) return;
    setSelection({ album: next, turn: turn === 'a' ? 'b' : 'a', angle: forward ? '18deg' : '-18deg' });
  }

  // 离开这一节，点开的图片就收起来
  useEffect(() => {
    if (!isCurrent) setPicked(null);
  }, [isCurrent]);

  // 上一次有人动这一节的时间：点了、按了键、摸了，或者挪了鼠标。记在 ref 里，挪鼠标时就不用重新渲染
  const lastTouchRef = useRef(-Infinity);
  function noteTouch() {
    lastTouchRef.current = performance.now();
  }

  // 没有人动的时候，每 3 秒换到下一个合集，最后一个以后是第一个。
  // 有人动过，就等他停手 8 秒以后再换。点开了图片，或者系统设置了减少动态效果，就不换
  useEffect(() => {
    if (!isCurrent || picked !== null) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');

    let timer = 0;
    function changeAfter(wait: number) {
      timer = window.setTimeout(() => {
        // 键盘的焦点在这一节里，也算有人在动
        if (sectionRef.current!.querySelector(':focus-visible')) noteTouch();
        const rest = Math.max(pauseUntil, lastTouchRef.current + 8000) - performance.now();
        if (rest > 0) changeAfter(rest);
        else showAlbum((album + 1) % ALBUMS.length, true);
      }, wait);
    }
    function syncAutoplay() {
      window.clearTimeout(timer);
      if (!motion.matches) changeAfter(3000);
    }
    syncAutoplay();
    motion.addEventListener('change', syncAutoplay);
    return () => {
      motion.removeEventListener('change', syncAutoplay);
      window.clearTimeout(timer);
    };
  }, [isCurrent, picked, album, pauseUntil]);

  function movePreview(way: number) {
    if (picked === null) return;
    setPicked({ index: (picked.index + way + pictures.length) % pictures.length, x: way * 18, y: 0 });
  }

  const moveRing = useRing(ringRef, movePreview);

  useArrowKeys(isCurrent, (way) => {
    noteTouch();
    if (picked === null) moveRing(way);
    else movePreview(way);
  });

  const ringLook = isLastAlbum ? 'blurred' : picked !== null ? 'hidden' : undefined;
  const slices = Array.from({ length: isPhone ? 7 : 9 }, (_, i) => i); // 数量和 index.css 里的 --slices 一致
  const ticks = albumTicks(album, isPhone);

  return (
    <section
      ref={sectionRef}
      className="albums"
      aria-label="分类合集"
      onPointerDown={noteTouch}
      onKeyDown={noteTouch}
      onPointerMove={(event) => {
        // 页面滚动时，停着不动的鼠标也会收到这个事件，那不算
        if (event.movementX || event.movementY) noteTouch();
      }}
    >
      {picked !== null && <div className="backdrop" aria-hidden="true" onClick={() => unpick()} />}

      <div className="picker">
        <div className="picker-ticks" aria-hidden="true">
          {ticks.map((t, i) => (
            <span
              key={i}
              className="tick"
              style={{ '--length': `${t.length}px`, '--color': t.color } as CSSProperties}
            />
          ))}
        </div>

        <div className="picker-names" role="group" aria-label="选择合集">
          {ALBUMS.map((item, i) => (
            <button
              key={item.label}
              type="button"
              className="name"
              aria-pressed={i === album}
              style={{ '--color': ALBUM_COLORS[Math.abs(i - album)] } as CSSProperties}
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
              <div className="deal" data-turn={turn} style={{ '--deal-angle': angle } as CSSProperties}>
                <div className="spin">
                  {pictures.map((src, index) => (
                    <div
                      key={index} // 换合集时只换图片，键盘选到的位置不变
                      className="card"
                      style={{ '--index': index } as CSSProperties}
                      onClick={(event) => pick(index, event)}
                    >
                      {slices.map((slice) => (
                        <span key={slice} className="slice" style={{ '--index': slice } as CSSProperties}>
                          {/* 有了 key，换合集时就换成新的 img。不然新图片加载好以前，看到的还是上一个合集的 */}
                          <img key={src} src={src} alt="" />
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

        {isLastAlbum && (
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
      </div>
      <NextArrow to="tour" />
    </section>
  );
}

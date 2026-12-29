import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlbumsSection } from '../features/landing/AlbumsSection';
import glass from '../features/landing/glass.svg?inline';
import { HeroSection } from '../features/landing/HeroSection';
import { LineupSection } from '../features/landing/LineupSection';
import { SECTIONS, type SectionId } from '../features/landing/sections';
import { TourSection } from '../features/landing/TourSection';
import { useSectionScroll } from '../features/landing/useSectionScroll';

function NavHighlight({ active }: { active: SectionId }) {
  const ref = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const pill = ref.current!;
    const from = pill.getBoundingClientRect();
    // 在同一次绘制前取相隔 4 毫秒的两个位置，连续改选时也能接上两端的速度。
    const [running] = pill.getAnimations();
    const elapsed = Math.min(4, Number(running?.currentTime ?? 0));
    let previous = from;
    if (running && elapsed > 0) {
      running.currentTime = Number(running.currentTime) - elapsed;
      previous = pill.getBoundingClientRect();
    }
    running?.cancel();
    pill.style.setProperty('--active', String(SECTIONS.findIndex(({ id }) => id === active)));
    if (!from.width || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    const to = pill.getBoundingClientRect();
    const distance = to.left + to.width / 2 - (from.left + from.width / 2);
    if (!running && Math.abs(distance) < 1) return;

    // 相邻按钮用 420 毫秒，每多跨一格增加 60 毫秒。中途改选按剩余距离算。
    const step = to.width + parseFloat(getComputedStyle(pill.parentElement!).columnGap);
    const extraSteps = Math.abs(distance) / step - 1;
    const duration = 420 + 60 * extraSteps;

    // 起步时后沿不动，前沿先拉长。前沿到位后，后沿追上并轻轻回弹。
    const direction = Math.sign(distance);
    const stretch = direction * Math.min(Math.abs(distance) * .215, to.width * .75);
    const wide = 1 + Math.abs(stretch) / to.width;
    // 普通滑动时前沿停在边界，只有高速折返才稍微越过目标。
    let overshoot = 0;
    let bounceCount = 1;
    const bounce = .044 + .018 * extraSteps;
    const reboundHeight = 1.03 + .01 * extraSteps;
    const shape = (x: number, width: number, height: number) =>
      `translateX(${x}px) scale(${width}, ${height})`;
    const start: Keyframe[] = [];
    if (elapsed <= 0) {
      start.push(
        { transform: shape(-distance, from.width / to.width, from.height / to.height), offset: 0, easing: 'ease-in' },
        { transform: shape(-distance + stretch / 2, wide, .94), offset: .14, easing: 'cubic-bezier(.22, .65, .32, 1)' },
      );
    } else {
      // 改选时沿原方向滑行再转向。临近目标时惯性衰减为零，接回原来的回弹。
      const velocity = (from.left + from.right - previous.left - previous.right) / (2 * elapsed);
      const travel = duration * .64;
      const widthSpeed = (from.width - previous.width) / elapsed;
      const heightSpeed = (from.height - previous.height) / elapsed;
      const reversing = velocity * direction < -.03;
      const brake = 72;
      // 以 50 毫秒滑过一格为满速，限制连续快速折返时的变形幅度。
      const speed = Math.min(1, Math.abs(velocity) * 50 / step);
      const compression = .025 + .145 * speed;
      const turnWidth = 1 - compression;
      const turnHeight = 1 + compression * .7;
      const boost = Math.max(0, 2 * speed - 1);
      const stop = -distance + velocity * brake / 3;
      if (reversing) {
        // 满速折返一格越过 5px，每多一格增加 1.5px，最多 8px。
        const limit = Math.min(8, 5 + 1.5 * Math.max(0, extraSteps));
        overshoot = direction * limit * boost ** 2;
        if (boost > 0) bounceCount++;
        if (speed >= .7) bounceCount++;
        if (speed >= .9) bounceCount++;
        // 从惯性滑行的终点算起，折返约两格或更远时多弹一次。
        if (Math.round(Math.abs(stop) / step) >= 2) bounceCount++;
      }
      // 高速折返时前沿先弹出，额外伸展不超过到目标的剩余空间。
      const extraReach = boost * Math.min(to.width * .32, Math.abs(stop) - Math.abs(stretch));
      const frames = Math.ceil(travel / 4);
      for (let i = 0; i < frames; i++) {
        const t = i / frames;
        if (reversing) {
          // 折返时先沿原方向减速，停下的一刻最窄。随后新前沿先伸出，后沿再跟上。
          const time = t * travel;
          if (time < brake) {
            const u = time / brake;
            const squeeze = u * u * (3 - 2 * u);
            const drift = time * (1 - u) ** 2;
            const x = stop - velocity * brake / 3 * (1 - u) ** 3;
            const width = from.width + (to.width * turnWidth - from.width) * squeeze + widthSpeed * drift;
            const height = from.height + (to.height * turnHeight - from.height) * squeeze + heightSpeed * drift;
            start.push({ transform: shape(x, width / to.width, height / to.height), offset: time / duration });
            continue;
          }
          const u = (time - brake) / (travel - brake);
          const reach = 1 - (1 - u) ** (3 + 4 * boost);
          const follow = u * u * (3 - 2 * u);
          const lead = direction * to.width * (wide - turnWidth) / 2;
          const extra = extraReach * (reach - follow);
          const x = stop + lead * reach + (overshoot - stretch / 2 - stop - lead) * follow + direction * extra / 2;
          const width = turnWidth + (wide - turnWidth) * reach + extra / to.width;
          const height = turnHeight + (.94 - turnHeight) * reach;
          start.push({ transform: shape(x, width, height), offset: time / duration });
          continue;
        }
        const progress = t * t * (3 - 2 * t);
        const coast = travel * t * (1 - t) ** 4;
        const x = -distance + (distance - stretch / 2) * progress + velocity * coast;
        const width = from.width + (to.width * wide - from.width) * progress + widthSpeed * coast;
        const height = from.height + (to.height * .94 - from.height) * progress + heightSpeed * coast;
        start.push({ transform: shape(x, width / to.width, height / to.height), offset: t * .64 });
      }
    }
    // 每次落下时压扁，弹起时拉长。横向和纵向的形变逐次减弱。
    const spring = (offset: number, x: number, amplitude: number): Keyframe => ({
      transform: shape(x, 1 - bounce * amplitude, 1 + (reboundHeight - 1) * amplitude),
      offset,
      easing: 'ease-in-out',
    });
    const first = direction * to.width * bounce / 2;
    const second = overshoot ? -overshoot * .3 : -first * .35;
    const frames: Keyframe[] = [
      ...start,
      { transform: shape(overshoot - stretch / 2, wide, .94), offset: .64, easing: 'ease-out' },
      spring(overshoot ? .76 : .84, first, 1),
      spring(overshoot ? .82 : .92, overshoot ? (first + second) / 2 : -first * .6, -.6),
    ];
    // 保留第一次回弹的节奏，之后每次缩短 8%，让较小的回弹更快收尾。
    let length = overshoot ? .88 : 1;
    let interval = overshoot ? .12 : .16;
    for (let i = 0; i < bounceCount - 1; i++) {
      interval *= .92;
      const x = second * (-.6) ** i;
      const next = i === bounceCount - 2 ? 0 : x * -.6;
      const amplitude = .36 * .52 ** i;
      const offset = length;
      const half = interval / 2;
      length += interval;
      frames.push(
        spring(offset, x, amplitude),
        spring(offset + half, (x + next) / 2, -amplitude * .55),
      );
    }
    for (const frame of frames) frame.offset = Number(frame.offset) / length;
    frames.push({ transform: shape(0, 1, 1) });
    pill.animate(frames, { duration: duration * length });
  }, [active]);

  return <span ref={ref} className="nav-highlight" aria-hidden="true" />;
}

// 首页，从上到下是开场、分类、导览和合影，各是 features/landing/ 里的一个组件
export function LandingPage() {
  const [isPhone, setIsPhone] = useState(() => window.matchMedia('(max-width: 767px)').matches);
  const { current, isZoomed, albumRef } = useSectionScroll(isPhone);
  const [destination, setDestination] = useState<SectionId>();
  const active = destination ?? current;

  // 点击时直接滑向目标，跳过途经的栏目。滚动停止或被打断后跟随实际位置。
  useEffect(() => {
    if (!destination) return;
    let timer: number;
    function settle() {
      setDestination(undefined);
    }
    function onScroll() {
      window.clearTimeout(timer);
      timer = window.setTimeout(settle, 160);
    }
    onScroll();
    window.addEventListener('scroll', onScroll);
    window.addEventListener('scrollend', settle);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('scrollend', settle);
    };
  }, [destination]);

  useEffect(() => {
    document.title = '奶蛙档案馆';
    const media = window.matchMedia('(max-width: 767px)');
    const onChange = () => setIsPhone(media.matches);
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, []);

  return (
    // data-current 和 data-zoomed 给 index.css 用。onDragStart 不让图片和链接被鼠标拖走
    <main className="stage page-landing" data-current={current} data-zoomed={isZoomed} onDragStart={(event) => event.preventDefault()}>
      <header className="top">
        <svg width="0" height="0" aria-hidden="true">
          <filter id="landing-glass" x="0" y="0" width="100%" height="100%" colorInterpolationFilters="sRGB">
            <feImage href={glass} preserveAspectRatio="none" result="lens" />
            <feDisplacementMap in="SourceGraphic" in2="lens" scale="20" xChannelSelector="R" yChannelSelector="G" />
          </filter>
        </svg>
        <div className="top-bar label-lg">
          <a
            className="top-logo"
            href="#hero"
            aria-label="奶蛙档案馆，回到顶部"
            onClick={(event) => {
              if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) setDestination('hero');
            }}
          >
            <img src="/images/logo.svg" alt="" />
            奶蛙档案馆
          </a>
          <nav aria-label="页面导航">
            <NavHighlight active={active} />
            {SECTIONS.map(({ id, name }) => (
              <a
                key={id}
                className="pill"
                href={`#${id}`}
                aria-current={id === active ? 'location' : undefined}
                onClick={(event) => {
                  if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) setDestination(id);
                }}
              >
                {name}
              </a>
            ))}
          </nav>
          <Link className="pill solid" to="/login">
            进入档案馆
          </Link>
        </div>
      </header>

      <div id="hero" className="scene-anchor">
        <div className="scene-track">
          <HeroSection isPhone={isPhone} />
        </div>
      </div>
      <div id="albums" className="scene-anchor">
        <div className="scene-track">
          <AlbumsSection ref={albumRef} isPhone={isPhone} isCurrent={current === 'albums'} />
        </div>
      </div>
      <TourSection isPhone={isPhone} isCurrent={current === 'tour'} />
      <LineupSection />
    </main>
  );
}

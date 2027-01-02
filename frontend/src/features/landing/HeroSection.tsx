import { useEffect, useRef } from 'react';
import type { CSSProperties, MouseEvent } from 'react';
import { Link } from 'react-router-dom';
import { Artwork } from '../../components/Artwork';
import { NextArrow } from './NextArrow';

// 开场飞过的图：16 只奶蛙，和 24 张卡片。卡片和圆环里的是同一批图，都是 420 × 560
const FROGS = [
  { name: 'float-1', width: 440, height: 385 },
  { name: 'float-2', width: 420, height: 393 },
  { name: 'float-3', width: 345, height: 440 },
  { name: 'float-4', width: 440, height: 342 },
  { name: 'float-5', width: 440, height: 420 },
  { name: 'float-6', width: 420, height: 412 },
  { name: 'float-7', width: 345, height: 400 },
  { name: 'float-8', width: 351, height: 440 },
  { name: 'float-9', width: 344, height: 440 },
  { name: 'float-10', width: 416, height: 440 },
  { name: 'float-11', width: 440, height: 335 },
  { name: 'float-12', width: 440, height: 423 },
  { name: 'float-13', width: 399, height: 440 },
  { name: 'float-14', width: 440, height: 413 },
  { name: 'float-15', width: 359, height: 440 },
  { name: 'float-16', width: 399, height: 440 },
];
const CARDS = [
  'meme-1', 'fanart-1', 'variant-1', 'classic-1', 'classic-10', 'fanart-5', 'classic-3', 'classic-2',
  'meme-3', 'classic-9', 'classic-4', 'variant-4', 'classic-8', 'classic-6', 'meme-9', 'fanart-6',
  'scene-6', 'variant-6', 'fanart-7', 'scene-8', 'meme-10', 'variant-2', 'fanart-9', 'scene-5',
].map((name) => ({ name: `ring-${name}`, width: 420, height: 560 }));

// 一只奶蛙隔一张卡片，奶蛙用完以后都是卡片
const FLYERS = CARDS.flatMap((card, i) => (i < FROGS.length ? [FROGS[i], card] : [card]));

// 手机保留均匀错开的飞行轨迹，卡片复用首个合集，避免下载其他四组图。
const PHONE_FLYERS = FLYERS.filter((item, i) =>
  item.name.startsWith('ring-classic-') || (i % 6 === 0 && item.name.startsWith('float-')),
);

// 第 i 张图怎么飞，给 index.css 里的 .flyer 用。
// 每张比上一张多转 137.5 度（黄金角），相邻的几张就不会挤在一起
function flight(i: number, count: number): CSSProperties {
  const angle = i * 2.39996 + 0.5;
  // 除以较大的那个，--x 和 --y 里就总有一个是 1 或 -1：不管往哪边飞，都同时飞到开场的边上
  const longer = Math.max(Math.abs(Math.cos(angle)), Math.abs(Math.sin(angle)));
  return {
    '--x': (Math.cos(angle) / longer).toFixed(3),
    '--y': (Math.sin(angle) / longer).toFixed(3),
    '--part': (i / count).toFixed(4), // 打开页面时，已经飞了全程的几分之几
    '--tilt': `${((i * 47) % 30) - 15}deg`, // 卡片歪多少
  } as CSSProperties;
}

export function HeroSection({ isPhone }: { isPhone: boolean }) {
  const heroRef = useRef<HTMLElement>(null);

  function resetParallax() {
    if (isPhone || window.scrollY > 1) return;
    const hero = heroRef.current;
    if (!hero) return;
    hero.style.setProperty('--mouse-x', '0');
    hero.style.setProperty('--mouse-y', '0');
  }

  // 指针直接移出窗口边缘时，section 可能收不到 mouseleave。
  useEffect(() => {
    if (isPhone) return;
    const onBlur = () => resetParallax();
    document.documentElement.addEventListener('mouseleave', resetParallax);
    window.addEventListener('blur', onBlur);
    return () => {
      document.documentElement.removeEventListener('mouseleave', resetParallax);
      window.removeEventListener('blur', onBlur);
    };
  }, [isPhone]);

  // 开场照片轻轻跟随鼠标，开始滚动后交给转场控制。
  function handleMouseMove(event: MouseEvent<HTMLElement>) {
    if (isPhone || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const hero = event.currentTarget;
    if (window.scrollY > 1) return;
    const box = hero.getBoundingClientRect();
    hero.style.setProperty('--mouse-x', (((event.clientX - box.left) / box.width - 0.5) * 2).toFixed(3));
    hero.style.setProperty('--mouse-y', (((event.clientY - box.top) / box.height - 0.5) * 2).toFixed(3));
  }

  return (
    <section ref={heroRef} className="hero" aria-label="奶蛙档案馆" onMouseMove={handleMouseMove} onMouseLeave={resetParallax}>
      <div className="flight" aria-hidden="true">
        {(isPhone ? PHONE_FLYERS : FLYERS).map(({ name, width, height }, i, flyers) => (
          <Artwork
            key={name}
            className={name.startsWith('ring-') ? 'flyer flyer-card' : 'flyer'}
            src={`/images/${name}.webp`}
            decoding="async"
            alt=""
            width={width}
            height={height}
            style={flight(i, flyers.length)}
          />
        ))}
      </div>
      <div className="title">
        <h1>奶蛙档案馆</h1>
        <Link className="hero-login" to="/login">
          登录，查看全部奶蛙
        </Link>
      </div>
      <NextArrow to="albums" />
    </section>
  );
}

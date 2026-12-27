import type { MouseEvent } from 'react';
import { Link } from 'react-router-dom';

// 开场的奶蛙。每一只的位置在 index.css 里，类名是 .float-1 到 .float-16
const FLOATS = [
  { id: 1, width: 440, height: 385 },
  { id: 2, width: 420, height: 393 },
  { id: 3, width: 345, height: 440 },
  { id: 4, width: 440, height: 342 },
  { id: 5, width: 440, height: 420 },
  { id: 6, width: 420, height: 412 },
  { id: 7, width: 345, height: 400 },
  { id: 8, width: 351, height: 440 },
  { id: 9, width: 344, height: 440 },
  { id: 10, width: 416, height: 440 },
  { id: 11, width: 440, height: 335 },
  { id: 13, width: 399, height: 440 },
  { id: 15, width: 359, height: 440 },
  { id: 14, width: 440, height: 413 },
  { id: 12, width: 440, height: 423 },
  { id: 16, width: 399, height: 440 },
] as const;

export function HeroSection({ isPhone }: { isPhone: boolean }) {
  // 鼠标移动时，奶蛙往相反的方向挪，近的挪得多，远的挪得少，见 index.css 里的 .float
  function handleMouseMove(event: MouseEvent<HTMLElement>) {
    if (isPhone || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const hero = event.currentTarget;
    const box = hero.getBoundingClientRect();
    hero.style.setProperty('--mouse-x', (((event.clientX - box.left) / box.width - 0.5) * 2).toFixed(3));
    hero.style.setProperty('--mouse-y', (((event.clientY - box.top) / box.height - 0.5) * 2).toFixed(3));
  }

  return (
    <section id="hero" className="hero" aria-label="奶蛙档案馆" onMouseMove={handleMouseMove}>
      <div aria-hidden="true">
        {FLOATS.map(({ id, width, height }) => (
          <div key={id} className={`float float-${id}`}>
            <div className="burst">
              <img src={`/images/float-${id}.webp`} alt="" width={width} height={height} />
            </div>
          </div>
        ))}
      </div>
      <div className="title">
        <h1>奶蛙档案馆</h1>
        <Link className="hero-login" to="/login">
          登录，查看全部奶蛙
        </Link>
      </div>
    </section>
  );
}

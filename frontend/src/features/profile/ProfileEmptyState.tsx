import type { CSSProperties } from 'react';
import { Link } from 'react-router-dom';

// 轮流出现的图片，每个位置两张。delay 让各个位置错开。位置和大小在 profile.css 的 .spot 里
const SPOTS = [
  { first: '/images/naiwa-46.webp', second: '/images/naiwa-44.webp', delay: -3 },
  { first: '/images/naiwa-05.webp', second: '/images/naiwa-51.webp', delay: -6.5 },
  { first: '/images/naiwa-47.webp', second: '/images/naiwa-03.webp', delay: -1 },
  { first: '/images/naiwa-15.webp', second: '/images/naiwa-09.webp', delay: -5 },
  { first: '/images/naiwa-17.webp', second: '/images/naiwa-45.webp', delay: -4 },
  { first: '/images/naiwa-16.webp', second: '/images/naiwa-12.webp', delay: -7.5 },
  { first: '/images/naiwa-48.webp', second: '/images/naiwa-49.webp', delay: -2 },
  { first: '/images/naiwa-42.webp', second: '/images/naiwa-20.webp', delay: -5.5 },
] as const;

export function ProfileEmptyState() {
  return (
    <div className="empty">
      <div className="spots" aria-hidden="true">
        {SPOTS.map((spot, idx) => (
          <div key={idx} className="spot" style={{ '--delay': `${spot.delay}s` } as CSSProperties}>
            <img src={spot.first} alt="" />
            <img src={spot.second} alt="" />
          </div>
        ))}
      </div>
      <div className="empty-text">
        <h2>还没有点赞记录</h2>
        <p>给奶蛙点个赞，下次就能在这里找到它。</p>
        <Link className="button label-lg" to="/explore">
          去探索
        </Link>
      </div>
    </div>
  );
}

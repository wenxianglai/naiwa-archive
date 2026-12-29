import type { CSSProperties, ReactNode } from 'react';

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
  { first: '/images/naiwa-01.webp', second: '/images/naiwa-04.webp', delay: -0.5 },
  { first: '/images/naiwa-06.webp', second: '/images/naiwa-07.webp', delay: -4.5 },
  { first: '/images/naiwa-08.webp', second: '/images/naiwa-10.webp', delay: -8 },
  { first: '/images/naiwa-11.webp', second: '/images/naiwa-13.webp', delay: -2.5 },
  { first: '/images/naiwa-14.webp', second: '/images/naiwa-18.webp', delay: -6 },
  { first: '/images/naiwa-19.webp', second: '/images/naiwa-21.webp', delay: -3.5 },
] as const;

/** 个人主页还没有内容时：没有登录，或者还没有点过赞。文字和按钮由 children 决定 */
export function ProfileEmptyState({ children }: { readonly children: ReactNode }) {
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
      <div className="empty-text">{children}</div>
    </div>
  );
}

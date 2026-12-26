import { useState } from 'react';

/** 换图时用图片编号作 key。快到的图片直接显示，等到占位出现后才到的轻轻淡入。 */
export function Thumbnail({ src, alt, loading }: { src: string; alt: string; loading?: 'lazy' }) {
  const [state, setState] = useState<'waiting' | 'ready' | 'failed'>('waiting');
  const [started] = useState(() => performance.now());
  return (
    <>
      {state === 'waiting' && <span className="thumbnail-wait loading-shape" aria-hidden="true" />}
      {state === 'failed' && (
        <span className="thumbnail-failed">
          <span className="notice-text">图片未加载</span>
        </span>
      )}
      <img
        src={src}
        alt={alt}
        loading={loading}
        onLoad={({ currentTarget }) => {
          setState('ready');
          // 占位已经出现，慢图用淡入替换尚未结束的入场。屏外预取的图片直接就位。
          if (state !== 'waiting' || performance.now() - started <= 200) return;
          if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
          const { top, bottom, left, right } = currentTarget.getBoundingClientRect();
          if (top < window.innerHeight && bottom > 0 && left < window.innerWidth && right > 0) {
            currentTarget.dataset.reveal = 'late';
          }
        }}
        onAnimationEnd={({ currentTarget }) => {
          delete currentTarget.dataset.reveal;
          currentTarget.style.removeProperty('--entry-delay');
        }}
        onError={() => setState('failed')}
      />
    </>
  );
}

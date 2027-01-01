import { useLayoutEffect, useRef, useState } from 'react';

const MAX_RETRIES = 2;

function retryDelay(attempt: number): number {
  return attempt === 0 ? 350 + Math.random() * 250 : 1000 + Math.random() * 400;
}

function isVisible(image: HTMLImageElement) {
  const { top, bottom, left, right } = image.getBoundingClientRect();
  return top < window.innerHeight && bottom > 0 && left < window.innerWidth && right > 0;
}

// 浏览器的 lazy 可能提前下载好几屏。图墙和排行共用一个观察器，只预取附近的几行。
const pending = new WeakMap<Element, (time: number) => void>();
let observer: IntersectionObserver | undefined;

function observe(image: HTMLImageElement, start: (time: number) => void) {
  observer ??= new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) pending.get(entry.target)?.(performance.now());
    }
  }, { rootMargin: '320px 0px' });
  pending.set(image, start);
  observer.observe(image);
  return () => {
    observer?.unobserve(image);
    pending.delete(image);
  };
}

/** 换图时用图片编号作 key。快到的图片直接显示，等到占位出现后才到的轻轻淡入。 */
export function Thumbnail({ src, alt, loading }: { src: string; alt: string; loading?: 'lazy' }) {
  return <ThumbnailImage key={src} src={src} alt={alt} loading={loading} />;
}

function ThumbnailImage({ src, alt, loading }: { src: string; alt: string; loading?: 'lazy' }) {
  const [attempt, setAttempt] = useState(0);
  const timerRef = useRef<number | undefined>(undefined);
  useLayoutEffect(() => () => window.clearTimeout(timerRef.current), []);

  const [state, setState] = useState<'waiting' | 'ready' | 'failed'>('waiting');
  const imageRef = useRef<HTMLImageElement>(null);
  const deferred = loading === 'lazy' && typeof IntersectionObserver !== 'undefined';
  const [started, setStarted] = useState(() => deferred ? null : performance.now());

  useLayoutEffect(() => {
    if (started !== null) return;
    const image = imageRef.current!;
    if (isVisible(image)) setStarted(performance.now());
    else return observe(image, setStarted);
  }, [started]);
  return (
    <>
      {state === 'waiting' && <span className="thumbnail-wait loading-shape" aria-hidden="true" />}
      {state === 'failed' && (
        <span className="thumbnail-failed">
          <span className="notice-text">图片未加载</span>
        </span>
      )}
      <img
        key={attempt}
        decoding="async"
        ref={imageRef}
        src={started === null || state === 'failed' ? undefined : src}
        alt={alt}
        loading={deferred ? 'eager' : loading}
        onLoad={({ currentTarget }) => {
          setState('ready');
          // 占位已经出现，慢图用淡入替换尚未结束的入场。屏外预取的图片直接就位。
          if (state !== 'waiting' || started === null || performance.now() - started <= 200) return;
          if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
          if (isVisible(currentTarget)) currentTarget.dataset.reveal = 'late';
        }}
        onAnimationEnd={({ currentTarget }) => {
          delete currentTarget.dataset.reveal;
          currentTarget.style.removeProperty('--entry-delay');
        }}
        onError={() => {
          if (attempt >= MAX_RETRIES) {
            setState('failed');
            return;
          }
          timerRef.current = window.setTimeout(() => setAttempt(attempt + 1), retryDelay(attempt));
        }}
      />
    </>
  );
}

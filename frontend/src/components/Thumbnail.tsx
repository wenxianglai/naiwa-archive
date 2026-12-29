import { useEffect, useRef, useState } from 'react';

const MAX_RETRIES = 2;

function retryDelay(attempt: number): number {
  return attempt === 0 ? 350 + Math.random() * 250 : 1000 + Math.random() * 400;
}

/** 换图时用图片编号作 key。快到的图片直接显示，等到占位出现后才到的轻轻淡入。 */
export function Thumbnail({ src, alt, loading }: { src: string; alt: string; loading?: 'lazy' }) {
  const [state, setState] = useState<'waiting' | 'ready' | 'failed'>('waiting');
  const [attempt, setAttempt] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const startedRef = useRef(0);
  const timerRef = useRef<number | undefined>(undefined);

  if (startedRef.current === 0) startedRef.current = performance.now();

  useEffect(() => {
    window.clearTimeout(timerRef.current);
    timerRef.current = undefined;
    startedRef.current = performance.now();
    setState('waiting');
    setAttempt(0);
    setRetrying(false);
    return () => {
      window.clearTimeout(timerRef.current);
      timerRef.current = undefined;
    };
  }, [src]);

  return (
    <>
      {state === 'waiting' && <span className="thumbnail-wait loading-shape" aria-hidden="true" />}
      {state === 'failed' && (
        <span className="thumbnail-failed">
          <span className="notice-text">图片未加载</span>
        </span>
      )}
      {!retrying && (
        <img
          key={attempt}
          src={src}
          alt={alt}
          loading={loading}
          decoding="async"
          onLoad={({ currentTarget }) => {
            setState('ready');
            // 占位已经出现，慢图用淡入替换尚未结束的入场。屏外预取的图片直接就位。
            if (state !== 'waiting' || performance.now() - startedRef.current <= 200) return;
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
          onError={() => {
            if (attempt < MAX_RETRIES) {
              setRetrying(true);
              timerRef.current = window.setTimeout(() => {
                setAttempt((prev) => prev + 1);
                setRetrying(false);
              }, retryDelay(attempt));
            } else {
              setState('failed');
            }
          }}
        />
      )}
    </>
  );
}

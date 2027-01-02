import { useCallback, useEffect, useState, type ReactNode } from 'react';

interface GifPlayerProps {
  original: string;
  alt: string;
  animated?: boolean;
  /** 审核台也会自动打开下一张，等管理员主动播放。 */
  autoPlay?: boolean;
  recheckMedia?: (manual?: boolean) => void;
  children: (image: ReactNode, loaded: boolean) => ReactNode;
}

/** 使用原生 img 遵循 GIF 自己的帧延时和有限循环。换图时用原图地址作 key。 */
export function GifPlayer({ original, alt, animated = true, autoPlay = false, recheckMedia, children }: GifPlayerProps) {
  const [motion] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)'));
  const [state, setState] = useState<'cover' | 'loading' | 'ready' | 'failed'>(
    autoPlay && !motion.matches ? 'loading' : 'cover',
  );
  const playing = state === 'loading' || state === 'ready';
  useEffect(() => {
    const stop = () => { if (motion.matches) setState('cover'); };
    if (!motion.addEventListener) {
      motion.addListener(stop);
      return () => motion.removeListener(stop);
    }
    motion.addEventListener('change', stop);
    return () => motion.removeEventListener('change', stop);
  }, [motion]);

  // 停止、换图或离开时从 DOM 和下载队列中移除原件。再次播放时使用新的 img。
  const attach = useCallback((node: HTMLImageElement | null) => {
    if (!node) return;
    node.src = original;
    return () => node.removeAttribute('src');
  }, [original]);

  const start = animated ? '播放 GIF' : '查看 GIF 原图';
  const stop = animated ? '停止播放' : '查看封面';
  const image = playing && (
    <img
      ref={attach}
      alt={alt}
      hidden={state !== 'ready'}
      onLoad={() => setState('ready')}
      onError={() => {
        setState('failed');
        recheckMedia?.();
      }}
    />
  );
  return (
    <>
      {children(image, state === 'ready')}
      <button className="button gif-toggle label-lg" type="button"
        onClick={() => {
          if (state === 'failed') recheckMedia?.(true);
          setState(playing ? 'cover' : 'loading');
        }}>
        {state === 'failed' ? 'GIF 加载失败，重试' : playing ? stop : start}
      </button>
    </>
  );
}

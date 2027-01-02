import { useState, type ComponentProps } from 'react';

/** 装饰图保留原有尺寸和动画层级。加载失败时也撤掉占位。 */
export function Artwork(props: Omit<ComponentProps<'img'>, 'onLoad' | 'onError'>) {
  const [state, setState] = useState<'waiting' | 'ready' | 'failed'>('waiting');
  return (
    <img {...props} data-art={state}
      onLoad={() => setState('ready')} onError={() => setState('failed')} />
  );
}

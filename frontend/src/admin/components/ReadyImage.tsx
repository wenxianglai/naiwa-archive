import type { ComponentPropsWithoutRef } from 'react';
import { useLayoutEffect, useRef } from 'react';

interface ReadyImageProps extends Omit<ComponentPropsWithoutRef<'a'>, 'children'> {
  /** 已经读好的 <img> */
  readonly image: HTMLImageElement;
}

/**
 * 一张按下去就看原图的大图。写成 <img src> 的话，浏览器会重新读一遍，因为后台不让它留着图片。
 * 那时画面会闪一下，慢的时候还是上一张
 */
export function ReadyImage({ image, ...props }: ReadyImageProps) {
  const linkRef = useRef<HTMLAnchorElement>(null);

  useLayoutEffect(() => {
    linkRef.current?.replaceChildren(image);
  }, [image]);

  return <a target="_blank" title="看原图" aria-label="看原图" {...props} ref={linkRef} />;
}

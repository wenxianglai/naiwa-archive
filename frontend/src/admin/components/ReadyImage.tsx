import type { ComponentPropsWithoutRef } from 'react';
import { useLayoutEffect, useRef } from 'react';
import type { MediaInfo } from '../../../naiwa';
import { GifPlayer } from '../../components/GifPlayer';

interface ReadyImageProps extends Omit<ComponentPropsWithoutRef<'a'>, 'children'> {
  /** 已经读好的 <img> */
  readonly image: HTMLImageElement;
  readonly mediaInfo?: MediaInfo;
}

/**
 * 一张按下去就看原图的大图。写成 <img src> 的话，浏览器会重新读一遍，因为后台不让它留着图片。
 * 那时画面会闪一下，慢的时候还是上一张
 */
export function ReadyImage({ image, mediaInfo, ...props }: ReadyImageProps) {
  if (mediaInfo?.media_type === 'gif' && props.href) {
    return (
      <GifPlayer key={props.href} original={props.href} alt={image.alt} animated={mediaInfo.animated}>
        {(original, loaded) => (
          <>
            <Cover image={image} {...props} hidden={loaded} />
            {original && (
              <a target="_blank" title="看原图" aria-label="看原图" {...props} hidden={!loaded}>{original}</a>
            )}
          </>
        )}
      </GifPlayer>
    );
  }
  return <Cover image={image} {...props} />;
}

function Cover({ image, ...props }: ReadyImageProps) {
  const linkRef = useRef<HTMLAnchorElement>(null);

  useLayoutEffect(() => {
    linkRef.current?.replaceChildren(image);
  }, [image]);

  return <a target="_blank" title="看原图" aria-label="看原图" {...props} ref={linkRef} />;
}

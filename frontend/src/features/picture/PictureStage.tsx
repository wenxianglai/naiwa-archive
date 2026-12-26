// 图片详情里的图片本身。总是看得到整张，不裁切，样式在 styles/picture.css 里
import type { CSSProperties, RefObject } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { api } from '../../data/api';
import type { PictureItem } from '../../data/pictures';

const MOST_ENLARGED = 1.8; // 小图最多放大到这么多倍，再大就糊了

interface PictureStageProps {
  readonly id: number;
  /** 接口还没有回答以前是 undefined */
  readonly picture: PictureItem | undefined;
  /** 名字，或者编号 */
  readonly title: string;
  /** 原图 */
  readonly imageRef: RefObject<HTMLImageElement | null>;
}

export function PictureStage({ id, picture, title, imageRef }: PictureStageProps) {
  const [original, setOriginal] = useState<'waiting' | 'ready' | 'failed'>('waiting');
  const [preview, setPreview] = useState<'waiting' | 'ready' | 'failed' | 'removed'>('waiting');
  const hasLoaded = original === 'ready';
  const hasPreview = preview === 'ready';
  const failed = original === 'failed' && preview === 'failed';
  const previewRef = useRef<HTMLImageElement>(null);

  useLayoutEffect(() => {
    if (hasLoaded && hasPreview && !previewRef.current?.getAnimations().length) {
      setPreview('removed');
    }
  }, [hasLoaded, hasPreview]);

  return (
    <div
      className="picture-stage"
      aria-busy={original === 'waiting' || (!hasLoaded && preview === 'waiting')}
      style={
        {
          '--ratio': picture ? picture.width / picture.height : 1,
          '--largest': picture ? `${picture.width * MOST_ENLARGED}px` : '100%',
        } as CSSProperties
      }
    >
      {failed ? (
        <p className="picture-failed body-md" role="status">
          <span className="notice-text">图片没有加载出来</span>
        </p>
      ) : !hasLoaded && !hasPreview && (
        <span className="loading-shape" aria-hidden="true" />
      )}
      {(!hasLoaded || hasPreview) && preview !== 'failed' && (
        <img
          ref={previewRef}
          className="picture-preview"
          src={api.image(id, 640)}
          alt={title}
          aria-hidden={hasLoaded}
          hidden={!hasPreview}
          onLoad={() => setPreview('ready')}
          onError={() => setPreview('failed')}
          onTransitionEnd={() => setPreview('removed')}
          onTransitionCancel={() => setPreview('removed')}
        />
      )}
      <img
        ref={imageRef}
        src={api.image(id, 'original')}
        alt={title}
        hidden={!hasLoaded}
        decoding="sync" // 换上原图的时候不会闪一下
        onLoad={() => setOriginal('ready')}
        onError={() => setOriginal('failed')}
      />
    </div>
  );
}

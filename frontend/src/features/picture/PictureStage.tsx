// 图片详情里的图片本身。总是看得到整张，不裁切，样式在 styles/picture.css 里
import type { CSSProperties, RefObject } from 'react';
import { useState } from 'react';
import { GifPlayer } from '../../components/GifPlayer';
import { api } from '../../data/api';
import type { PictureItem } from '../../data/pictures';

const MOST_ENLARGED = 1.8; // 小图最多放大到这么多倍，再大就糊了

interface PictureStageProps {
  readonly id: number;
  /** 接口还没有回答以前是 undefined */
  readonly picture: PictureItem | undefined;
  readonly confirmed: boolean;
  readonly recheckMedia: (manual?: boolean) => void;
  /** 名字，或者编号 */
  readonly title: string;
  /** 复制或分享使用的静态图片 */
  readonly imageRef: RefObject<HTMLImageElement | null>;
}

export function PictureStage({ id, picture, title, imageRef, confirmed, recheckMedia }: PictureStageProps) {
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [coverFailed, setCoverFailed] = useState(false);
  const media = picture?.record ?? id;
  const cover = api.image(media, 640);
  const original = api.image(media);
  const gif = confirmed && picture?.record.media_type === 'gif';

  function preview(loaded: boolean) {
    if (!picture) return <span className="loading-shape" aria-hidden="true" />;
    if (coverFailed) return !loaded && (
      <button type="button" className="button label-lg" onClick={() => {
        recheckMedia(true);
        setCoverFailed(false);
      }}>封面加载失败，重试</button>
    );
    return (
      <img ref={gif ? imageRef : undefined} src={cover} alt={title} hidden={loaded}
        onError={() => {
          setCoverFailed(true);
          recheckMedia();
        }} />
    );
  }

  return (
    <div
      className="picture-stage"
      style={
        {
          '--ratio': picture ? picture.width / picture.height : 1,
          '--largest': picture ? `${picture.width * MOST_ENLARGED}px` : '100%',
        } as CSSProperties
      }
    >
      {/* 同一编号的格式可能已改变，等待详情确认时只读封面。 */}
      {gif ? (
        <GifPlayer key={original} original={original} alt={title} animated={picture.record.animated} autoPlay
          recheckMedia={recheckMedia}>
          {(image, loaded) => <>{preview(loaded)}{image}</>}
        </GifPlayer>
      ) : (
        <>
          {(!confirmed || state !== 'ready') && preview(false)}
          {picture && confirmed && (state === 'failed' ? (
            <button type="button" className="button label-lg" onClick={() => {
              recheckMedia(true);
              setState('loading');
            }}>原图加载失败，重试</button>
          ) : (
            <img
              ref={imageRef}
              src={original}
              alt={title}
              hidden={state !== 'ready'}
              decoding="sync"
              onLoad={() => setState('ready')}
              onError={() => {
                setState('failed');
                recheckMedia();
              }}
            />
          ))}
        </>
      )}
    </div>
  );
}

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
  /** 名字，或者编号 */
  readonly title: string;
  /** 复制或分享使用的静态图片 */
  readonly imageRef: RefObject<HTMLImageElement | null>;
}

export function PictureStage({ id, picture, title, imageRef, confirmed }: PictureStageProps) {
  const [hasLoaded, setHasLoaded] = useState(false);
  const [coverFailed, setCoverFailed] = useState(false);
  const cover = api.image(id, 640);
  const original = api.image(id, 'original');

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
      {confirmed && picture?.record.media_type === 'gif' ? (
        <GifPlayer key={original} original={original} alt={title} animated={picture.record.animated} autoPlay>
          {(image, loaded) => (
            <>
              <img ref={imageRef} src={cover} alt={title} hidden={loaded || coverFailed}
                onError={() => setCoverFailed(true)} onLoad={() => setCoverFailed(false)} />
              {coverFailed && !loaded && (
                <button type="button" className="button label-lg" onClick={() => {
                  if (imageRef.current) imageRef.current.src = cover;
                }}>封面加载失败，重试</button>
              )}
              {image}
            </>
          )}
        </GifPlayer>
      ) : (
        <>
          {(!confirmed || !hasLoaded) && <img src={cover} alt={title} />}
          {picture && confirmed && (
            <img
              ref={imageRef}
              src={original}
              alt={title}
              hidden={!hasLoaded}
              decoding="sync"
              onLoad={() => setHasLoaded(true)}
            />
          )}
        </>
      )}
    </div>
  );
}

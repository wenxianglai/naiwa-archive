// 图片详情里的图片本身。总是看得到整张，不裁切，样式在 styles/picture.css 里
import type { CSSProperties, RefObject } from 'react';
import { useState } from 'react';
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
  const [hasLoaded, setHasLoaded] = useState(false);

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
      {/* 原图来到以前先看预览图。原图没有载入的话，就一直看它 */}
      {!hasLoaded && <img src={api.image(id, 640)} alt={title} />}
      <img
        ref={imageRef}
        src={api.image(id, 'original')}
        alt={title}
        hidden={!hasLoaded}
        decoding="sync" // 换上原图的时候不会闪一下
        onLoad={() => setHasLoaded(true)}
      />
    </div>
  );
}

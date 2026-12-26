// 图片详情里的图片本身。总是看得到整张，不裁切，样式在 styles/picture.css 里
import type { CSSProperties, RefObject } from 'react';
import { api } from '../../data/api';
import { rememberSize, useSizes, type PictureSize } from '../../data/sizes';

const MOST_ENLARGED = 1.8; // 小图最多放大到这么多倍，再大就糊了

interface PictureStageProps {
  readonly id: number;
  /** 名字，或者编号 */
  readonly name: string;
  /** 原图 */
  readonly imageRef: RefObject<HTMLImageElement | null>;
  /** 原图的大小，载入以前是 null */
  readonly original: PictureSize | null;
  readonly onLoad: (original: PictureSize) => void;
}

export function PictureStage({ id, name, imageRef, original, onLoad }: PictureStageProps) {
  const known = useSizes().get(id);
  // 原图载入以前，按预览图的形状留好位置。连预览图也没有见过时，先留正方形
  const size = original ?? known;
  // 预览图最长的一边是 640，原图也许更大。所以那时还不知道最多可以放到多大
  const isPreview = !original && known && Math.max(known.width, known.height) === 640;

  return (
    <div
      className="picture-stage"
      style={
        {
          '--ratio': size ? size.width / size.height : 1,
          '--largest': size && !isPreview ? `${size.width * MOST_ENLARGED}px` : '100%',
        } as CSSProperties
      }
    >
      {/* 原图来到以前先看预览图。原图没有载入的话，就一直看它 */}
      {!original && (
        <img src={api.image(id, 640)} alt={name} onLoad={(event) => rememberSize(id, event.currentTarget)} />
      )}
      <img
        ref={imageRef}
        src={api.image(id, 'original')}
        alt={name}
        hidden={!original}
        decoding="sync" // 换上原图的时候不会闪一下
        onLoad={({ currentTarget: image }) => {
          rememberSize(id, image);
          onLoad({ width: image.naturalWidth, height: image.naturalHeight });
        }}
      />
    </div>
  );
}

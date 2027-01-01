import type { ComponentPropsWithoutRef } from 'react';
import type { MediaInfo } from '../../../naiwa';
import { imageOf } from '../data/api';
import { pictureWith } from '../data/library';

interface Props extends Omit<ComponentPropsWithoutRef<'img'>, 'src'> {
  picture: number | (MediaInfo & { id: number; digest?: string });
  size?: 320 | 640;
}

/** 后台有些图表只保留编号。复用已取到的图库信息，不按张请求详情。 */
export function LibraryCover({ picture, size = 320, ...props }: Props) {
  const record = typeof picture === 'number' ? pictureWith(picture) ?? { id: picture } : picture;
  const image = <img src={imageOf(record.id, size, record.digest)} {...props} />;
  if (record.media_type !== 'gif') return image;
  return (
    <span className="gif-cover">
      {image}
      <strong className="gif-badge">GIF</strong>
    </span>
  );
}

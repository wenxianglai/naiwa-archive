// 图片墙：探索、分类、图片详情和个人主页共用。下一张图片总是放进最短的那一列，所以越靠前的图片越在上面。
// 不用 CSS 的 columns，因为那样每次接着载入，前面的图片都会换到别的列
import type { ReactNode, RefObject } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { api } from '../data/api';
import type { PictureItem, ShownPictures } from '../data/pictures';
import { rememberSize, useSizes, type PictureSize } from '../data/sizes';
import { Icon } from './Icon';

interface Columns {
  readonly count: number;
  readonly width: number;
  readonly gap: number;
}

/** 分成几列、每列多宽，由 layout.css 里的 .gallery 决定。这里量出结果，画到屏幕上之前就量好 */
function useColumns(wallRef: RefObject<HTMLElement | null>): Columns | null {
  const [columns, setColumns] = useState<Columns | null>(null);

  useLayoutEffect(() => {
    const wall = wallRef.current;
    if (!wall) return;
    const measure = () => {
      const { gridTemplateColumns, columnGap } = getComputedStyle(wall);
      const widths = gridTemplateColumns.split(' ').map(parseFloat);
      const next = { count: widths.length, width: widths[0], gap: parseFloat(columnGap) };
      setColumns((now) => (now?.count === next.count && now.width === next.width ? now : next));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(wall);
    return () => observer.disconnect();
  }, []);

  return columns;
}

/** 上次每张图片放在第几列 */
interface Placed {
  readonly count: number;
  readonly ids: readonly number[];
  readonly columns: readonly number[];
}

/**
 * 算出每张图片放在哪里。和上次一样的开头留在原来的列，从第一张不一样的开始重新放。
 * 所以接着载入，或者刚知道一张图片有多高时，看着的图片不会跳到别的列
 */
function arrange(
  pictures: readonly PictureItem[],
  sizes: ReadonlyMap<number, PictureSize>,
  { count, width, gap }: Columns,
  last: Placed,
) {
  const bottoms: number[] = Array(count).fill(0);
  let isSame = last.count === count;
  const places = pictures.map(({ id }, index) => {
    isSame &&= last.ids[index] === id;
    const column = isSame ? last.columns[index] : bottoms.indexOf(Math.min(...bottoms));
    const size = sizes.get(id);
    const height = Math.round(size ? (width * size.height) / size.width : width); // 不知道多高时先留正方形
    const top = bottoms[column];
    bottoms[column] += height + gap;
    return { column, top, height };
  });
  return {
    places,
    height: Math.max(0, ...bottoms) - gap,
    placed: { count, ids: pictures.map(({ id }) => id), columns: places.map(({ column }) => column) },
  };
}

const PLACEHOLDERS = [1, 2, 3, 4, 5, 6, 7, 8];

interface PictureWallProps {
  readonly list: Pick<ShownPictures, 'pictures' | 'status'>;
  /** 读屏软件念的名字 */
  readonly label: string;
  /** 每张图片是一个链接或者按钮，由页面决定。image 是图片本身 */
  readonly children: (picture: PictureItem, image: ReactNode) => ReactNode;
}

export function PictureWall({ list: { pictures, status }, label, children }: PictureWallProps) {
  const wallRef = useRef<HTMLElement | null>(null);
  const columns = useColumns(wallRef);
  const sizes = useSizes();
  const placedRef = useRef<Placed>({ count: 0, ids: [], columns: [] });

  const wall = columns && arrange(pictures, sizes, columns, placedRef.current);
  if (wall) placedRef.current = wall.placed;
  const isEmpty = pictures.length === 0;

  return (
    <section
      ref={wallRef}
      className="gallery"
      aria-label={label}
      // 还没有量好时先占一大块高度，刷新以后浏览器才回得到原来滚动到的地方
      style={{ height: isEmpty ? undefined : (wall?.height ?? 99999) }}
    >
      {isEmpty && status === 'loading' && PLACEHOLDERS.map((number) => <span key={number} className="placeholder" />)}
      {wall?.places.map(({ column, top, height }, index) => {
        const picture = pictures[index];
        return (
          <article key={picture.id} style={{ gridColumn: `${column + 1} / ${column + 2}`, top, height }}>
            {children(
              picture,
              <img
                loading="lazy"
                src={api.image(picture.id, 640)}
                alt={picture.code}
                onLoad={(event) => rememberSize(picture.id, event.currentTarget)}
              />,
            )}
            {picture.liked && <Icon name="heart-filled" className="icon liked-mark" />}
          </article>
        );
      })}
    </section>
  );
}

// 图片墙：探索、分类、图片详情和个人主页共用。下一张图片总是放进最短的那一列，所以越靠前的图片越在上面。
// 不用 CSS 的 columns，因为那样每次接着载入，前面的图片都会换到别的列
import type { ReactNode, RefObject } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { api } from '../data/api';
import type { PictureItem, ShownPictures } from '../data/pictures';
import { Icon } from './Icon';
import { Thumbnail } from './Thumbnail';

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
 * 所以窗口宽了或者窄了一点，只要列数没变，看着的图片就不会跳到别的列
 */
function arrange(pictures: readonly PictureItem[], { count, width, gap }: Columns, last: Placed) {
  const bottoms: number[] = Array(count).fill(0);
  let isSame = last.count === count;
  const places = pictures.map((picture, index) => {
    isSame &&= last.ids[index] === picture.id;
    const column = isSame ? last.columns[index] : bottoms.indexOf(Math.min(...bottoms));
    const height = Math.round((width * picture.height) / picture.width);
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
  readonly list: Pick<ShownPictures, 'pictures' | 'status'> & { readonly source?: ShownPictures['source'] };
  /** 读屏软件念的名字 */
  readonly label: string;
  /** 每张图片是一个链接或者按钮，由页面决定。image 是图片本身 */
  readonly children: (picture: PictureItem, image: ReactNode) => ReactNode;
}

export function PictureWall({ list: { pictures, status, source }, label, children }: PictureWallProps) {
  const navigation = useNavigationType();
  const wallRef = useRef<HTMLElement | null>(null);
  const columns = useColumns(wallRef);
  const placedRef = useRef<Placed>({ count: 0, ids: [], columns: [] });

  const previousSource = useRef(source?.key);
  const wall = columns && arrange(pictures, columns, placedRef.current);
  const isEmpty = pictures.length === 0;

  useLayoutEffect(() => {
    const gallery = wallRef.current;
    if (!wall || !gallery) return;
    const previous = placedRef.current.ids;
    const sameList = source && source.key === previousSource.current;
    placedRef.current = wall.placed;
    previousSource.current = source?.key;

    // 首屏只随链接进入。追加时核对列表和原有顺序，搜索、筛选和重新排版不重播。
    if (pictures.length <= previous.length) return;
    if (previous.length === 0) {
      if (navigation !== 'PUSH' || !gallery.closest('[data-arriving="true"]')) return;
    } else if (!sameList || !previous.every((id, i) => id === pictures[i].id)) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

    // 新图总是排进最短的一列，量一次墙顶就知道哪些还在屏幕内。
    const offset = gallery.getBoundingClientRect().top;
    let visible = 0;
    for (let i = previous.length; i < wall.places.length; i++) {
      const { top, height } = wall.places[i];
      if (offset + top >= window.innerHeight) break;
      if (offset + top + height <= 0) continue;
      const image = gallery.children[i].querySelector('img');
      if (!image) continue;
      image.dataset.reveal = 'enter';
      image.style.setProperty('--entry-delay', Math.min(visible++, 3) * 18 + 'ms');
    }
  }, [wall, navigation, pictures, source]);

  return (
    <section
      ref={wallRef}
      className="gallery"
      aria-label={label}
      aria-busy={status === 'loading'}
      // 还没有量好时先占一大块高度，刷新以后浏览器才回得到原来滚动到的地方
      style={{ height: isEmpty ? undefined : (wall?.height ?? 99999) }}
    >
      {isEmpty && status === 'loading' && PLACEHOLDERS.map((number) => (
        <span key={number} className="placeholder loading-shape" aria-hidden="true" />
      ))}
      {wall?.places.map(({ column, top, height }, index) => {
        const picture = pictures[index];
        return (
          <article key={picture.id} style={{ gridColumn: `${column + 1} / ${column + 2}`, top, height }}>
            {children(
              picture,
              <Thumbnail loading="lazy" src={api.image(picture.id, 640)} alt={picture.title} />,
            )}
            {picture.liked && <Icon name="heart-filled" className="icon liked-mark" />}
          </article>
        );
      })}
    </section>
  );
}

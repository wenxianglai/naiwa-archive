// 图片墙：探索、分类、图片详情和个人主页共用。下一张图片总是放进最短的那一列，所以越靠前的图片越在上面。
// 不用 CSS 的 columns，因为那样每次接着载入，前面的图片都会换到别的列
import type { ReactNode, RefObject } from 'react';
import { memo, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { api } from '../data/api';
import type { Neighbors } from '../data/exploreNeighbors';
import type { PictureItem, ShownPictures } from '../data/pictures';
import { Icon } from './Icon';
import { PictureTile, usePictureOverlay, type PictureOverlay } from './PictureTile';
import { arrangeWall, type WallColumns, type WallPlace, type WallPlaced } from './pictureWallLayout.ts';
import { spaceWall } from './pictureWallSpacing.ts';
import { Thumbnail } from './Thumbnail';

/** 分成几列、每列多宽，由 layout.css 里的 .gallery 决定。这里量出结果，画到屏幕上之前就量好 */
function useColumns(wallRef: RefObject<HTMLElement | null>): WallColumns | null {
  const [columns, setColumns] = useState<WallColumns | null>(null);

  useLayoutEffect(() => {
    const wall = wallRef.current;
    if (!wall) return;
    const measure = () => {
      const { gridTemplateColumns, columnGap } = getComputedStyle(wall);
      const widths = gridTemplateColumns.split(' ').map(parseFloat);
      const next = { count: widths.length, width: widths[0], gap: parseFloat(columnGap) };
      setColumns((now) => (now?.count === next.count && now.width === next.width && now.gap === next.gap ? now : next));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(wall);
    return () => observer.disconnect();
  }, []);

  return columns;
}

// 列数、列宽和间距都沿用图片墙。接口返回后立即按每张图的真实尺寸排版。
const RATIOS = [1.1, .76, 1.32, .92, 1.04, .84, 1.18];

function WallColumnsWaiting({ count }: { count: number }) {
  return Array.from({ length: count }, (_, column) => (
    <div key={column} className="placeholder" aria-hidden="true">
      {RATIOS.map((_, row) => (
        <span key={row} style={{ aspectRatio: RATIOS[(column + row * 3) % RATIOS.length] }} />
      ))}
    </div>
  ));
}

export function WallSkeleton() {
  const ref = useRef<HTMLDivElement>(null);
  const columns = useColumns(ref);
  return (
    <div ref={ref} className="gallery skeleton" aria-hidden="true">
      <WallColumnsWaiting count={columns?.count ?? 1} />
    </div>
  );
}

interface PictureWallProps {
  readonly neighbors?: Neighbors | null;
  readonly list: Pick<ShownPictures, 'pictures' | 'status'> & {
    readonly source?: ShownPictures['source'];
    readonly hasMore?: boolean;
  };
  readonly resetKey?: string;
  /** 读屏软件念的名字 */
  readonly label: string;
  /** 每张图片是一个链接或者按钮，由页面决定。image 是图片本身 */
  readonly children?: (picture: PictureItem, image: ReactNode) => ReactNode;
}

// 每次打字都会更新网址。把路由订阅留在外层，图墙只接收排版和显示用到的值。
export function PictureWall({ list: { pictures, status, source, hasMore }, resetKey, ...props }: PictureWallProps) {
  const navigation = useNavigationType();
  const overlay = usePictureOverlay(resetKey ?? source?.key);
  return (
    <WallGrid {...props} overlay={overlay} pictures={pictures} status={status} hasMore={hasMore}
      sourceKey={source?.key} first={source?.first} navigation={navigation} />
  );
}

type WallGridProps = Omit<PictureWallProps, 'list' | 'resetKey'> & Omit<PictureWallProps['list'], 'source'> & {
  readonly overlay: PictureOverlay;
  readonly sourceKey?: string;
  readonly first?: number;
  readonly navigation: ReturnType<typeof useNavigationType>;
};

const WallGrid = memo(function WallGrid({
  pictures: input, status, sourceKey, first, hasMore, neighbors, label, children, navigation, overlay,
}: WallGridProps) {
  // 小屏两列图墙优先使用 320 缩略图。旋转屏幕时不重新请求整页图片。
  const [thumbnailSize] = useState<320 | 640>(() => window.innerWidth <= 480 && window.devicePixelRatio <= 2 ? 320 : 640);
  const wallRef = useRef<HTMLElement | null>(null);
  const columns = useColumns(wallRef);
  const { actionsRef, handleHoverEnter, handleHoverLeave, handlePick } = overlay;
  const closed = useMemo(() => ({
    picked: null, actionsRef, handleHoverEnter, handleHoverLeave, handlePick,
  }), [actionsRef, handleHoverEnter, handleHoverLeave, handlePick]);
  const placedRef = useRef<WallPlaced>({ count: 0, ids: [], columns: [] });
  const orderRef = useRef<ReturnType<typeof spaceWall> | undefined>(undefined);

  const previousSource = useRef(sourceKey);
  const order = columns && neighbors?.size && first !== undefined
    ? spaceWall(input, columns, neighbors, first, !hasMore, orderRef.current)
    : undefined;
  const pictures = order ? order.items.map(item => input[item.index]) : input;
  const last = order && order.columns !== orderRef.current?.columns
    ? { count: 0, ids: [], columns: [] } : placedRef.current;
  const wall = columns && neighbors !== null ? arrangeWall(pictures, columns, last, !hasMore) : null;
  const isEmpty = pictures.length === 0;
  const waiting = (isEmpty && status === 'loading') || neighbors === null;

  useLayoutEffect(() => {
    const gallery = wallRef.current;
    if (!wall || !gallery) return;
    const previous = placedRef.current.ids;
    const sameList = sourceKey !== undefined && sourceKey === previousSource.current;
    orderRef.current = order;
    placedRef.current = wall.placed;
    previousSource.current = sourceKey;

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
      if (offset + top >= window.innerHeight) continue;
      if (offset + top + height <= 0) continue;
      const image = gallery.children[i].querySelector('img');
      if (!image) continue;
      image.dataset.reveal = 'enter';
      image.style.setProperty('--entry-delay', Math.min(visible++, 3) * 18 + 'ms');
    }
  }, [wall, navigation, pictures, sourceKey, order]);

  return (
    <section
      ref={wallRef}
      className={waiting ? 'gallery skeleton' : 'gallery'}
      aria-label={label}
      aria-busy={status === 'loading' || neighbors === null}
      // 还没有量好时先占一大块高度，刷新以后浏览器才回得到原来滚动到的地方
      style={{ height: isEmpty ? undefined : (wall?.height ?? 99999) }}
    >
      {waiting && <WallColumnsWaiting count={columns?.count ?? 1} />}
      {wall?.places.map((place, index) => (
        <WallTile key={pictures[index].id} picture={pictures[index]} thumbnailSize={thumbnailSize} {...place}
          overlay={overlay.picked?.id === pictures[index].id ? overlay : closed}>
          {children}
        </WallTile>
      ))}
    </section>
  );
});

interface WallTileProps extends WallPlace {
  readonly thumbnailSize: 320 | 640;
  readonly picture: PictureItem;
  readonly overlay: PictureOverlay;
  readonly children: PictureWallProps['children'];
}

const WallTile = memo(function WallTile({ picture, thumbnailSize, column, top, height, children, overlay }: WallTileProps) {
  const image = <Thumbnail loading="lazy" src={api.image(picture.id, thumbnailSize)} alt={picture.title} />;
  return (
    <article style={{ gridColumn: `${column + 1} / ${column + 2}`, top, height }}>
      {children ? children(picture, image) : <PictureTile picture={picture} overlay={overlay}>{image}</PictureTile>}
      {picture.liked && <Icon name="thumb-up-filled" className="icon liked-mark" />}
    </article>
  );
});

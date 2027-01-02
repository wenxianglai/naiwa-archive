import type { MouseEvent } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { Icon } from '../../components/Icon';
import { api } from '../../data/api';
import type { Category } from '../../data/categories';

interface CollectionStripProps {
  readonly collections: readonly Category[];
  /** 选中的合集。空的表示没有选合集 */
  readonly chosen: string;
  readonly onChoose: (collection: string, event: MouseEvent) => void;
}

/** 分类合集：横着排成一条，宽屏两侧有箭头 */
export function CollectionStrip({ collections, chosen, onChoose }: CollectionStripProps) {
  const stripRef = useRef<HTMLDivElement | null>(null);

  // 全部放得下时，不用滑动，也就不要箭头和淡出
  const [isAllVisible, setIsAllVisible] = useState(false);
  useLayoutEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const measure = () => {
      const first = strip.firstElementChild?.getBoundingClientRect();
      const last = strip.lastElementChild?.getBoundingClientRect();
      if (first && last) setIsAllVisible(last.right - first.left <= strip.clientWidth - 8); // 两边各有 4px 的内边距
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(strip);
    return () => observer.disconnect();
  }, [collections.length]);

  // 每次停在一个合集的开头。连着按两次时，第一次还没滑到，第二次就从第一次要去的地方接着走。
  // 已经到头时回到另一头，所以两个箭头一直有用
  function move(direction: -1 | 1) {
    const strip = stripRef.current;
    if (!strip) return;
    const [first, second] = strip.querySelectorAll<HTMLElement>('.collection');
    const step = second.offsetLeft - first.offsetLeft;
    const passed = strip.scrollLeft / step;
    const goal = step * (direction === 1 ? Math.ceil(passed - 0.05) + 1 : Math.floor(passed + 0.05) - 1);

    const end = strip.scrollWidth - strip.clientWidth;
    const isAtStart = strip.scrollLeft < 1;
    const isAtEnd = strip.scrollLeft > end - 1;
    if (direction === 1 && isAtEnd) strip.scrollTo({ left: 0 });
    else if (direction === -1 && isAtStart) strip.scrollTo({ left: end });
    else strip.scrollTo({ left: end - goal < step / 4 ? end : goal });
  }

  return (
    <div className="collections" data-all-visible={isAllVisible}>
      <button className="arrow arrow-left" type="button" aria-label="向左滚动合集" onClick={() => move(-1)}>
        <Icon name="chevron-left" />
      </button>
      <div ref={stripRef} className="strip">
        {collections.map((collection) => (
          <button
            key={collection.name}
            className="collection"
            type="button"
            aria-pressed={collection.name === chosen}
            onClick={(event) => onChoose(collection.name, event)}
          >
            <span className="collection-pictures">
              {/* 不够三张，或者还没有取到时，留空的位置 */}
              {[0, 1, 2].map((index) => (
                <span key={index} className="collection-cover">
                  <img loading="lazy" src={api.cover(collection, index)} alt="" />
                  {collection.gif_ids?.includes(collection.covers[index]) && <span className="gif-badge">GIF</span>}
                </span>
              ))}
            </span>
            <span className="collection-text">
              <span className="collection-name">{collection.name}</span>
              <span className="collection-about label-md">
                @naiwa_archive
                <Icon name="verified" />
                <span>{collection.count} 项</span>
              </span>
            </span>
          </button>
        ))}
      </div>
      <button className="arrow arrow-right" type="button" aria-label="向右滚动合集" onClick={() => move(1)}>
        <Icon name="chevron-right" />
      </button>
    </div>
  );
}

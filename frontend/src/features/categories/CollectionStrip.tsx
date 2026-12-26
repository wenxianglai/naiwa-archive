import type { MouseEvent } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { Icon } from '../../components/Icon';
import { Thumbnail } from '../../components/Thumbnail';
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
  const destination = useRef<number | null>(null);

  function takeOver() {
    destination.current = null;
  }

  // 全部放得下时，不用滑动，也就不要箭头和淡出
  const [isAllVisible, setIsAllVisible] = useState(false);
  useLayoutEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const measure = () => {
      takeOver();
      const first = strip.firstElementChild?.getBoundingClientRect();
      const last = strip.lastElementChild?.getBoundingClientRect();
      if (first && last) setIsAllVisible(last.right - first.left <= strip.clientWidth - 8); // 两边各有 4px 的内边距
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(strip);
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const finish = () => {
      if (motion.matches && destination.current !== null) {
        strip.scrollTo({ left: destination.current, behavior: 'instant' });
        takeOver();
      }
    };
    motion.addEventListener('change', finish);
    return () => {
      observer.disconnect();
      motion.removeEventListener('change', finish);
    };
  }, [collections.length]);

  // 每次停在一个合集的开头。连着按两次时，第一次还没滑到，第二次就从第一次要去的地方接着走。
  // 已经到头时回到另一头，所以两个箭头一直有用
  function move(direction: -1 | 1) {
    const strip = stripRef.current;
    if (!strip) return;
    const [first, second] = strip.querySelectorAll<HTMLElement>('.collection');
    if (!second) return;
    const step = second.offsetLeft - first.offsetLeft;
    const end = strip.scrollWidth - strip.clientWidth;
    const from = destination.current ?? strip.scrollLeft;
    let goal: number;
    if (direction === 1) {
      goal = step * (Math.floor(from / step + .05) + 1);
      if (from >= end - 1) goal = 0;
      else if (end - goal < step / 4) goal = end;
    } else {
      goal = from <= 1 ? end : step * (Math.ceil(from / step - .05) - 1);
    }
    destination.current = goal;
    strip.scrollTo({ left: goal });
  }

  return (
    <div className="collections" data-all-visible={isAllVisible}>
      <button className="arrow arrow-left" type="button" aria-label="向左滚动合集" onClick={() => move(-1)}>
        <Icon name="chevron-left" />
      </button>
      <div
        ref={stripRef}
        className="strip"
        onWheel={takeOver}
        onPointerDown={takeOver}
        onFocus={takeOver}
        onScroll={(event) => {
          if (destination.current !== null && Math.abs(event.currentTarget.scrollLeft - destination.current) < 1) takeOver();
        }}
      >
        {collections.map(({ name, count, covers }) => (
          <button
            key={name}
            className="collection"
            type="button"
            aria-pressed={name === chosen}
            onClick={(event) => onChoose(name, event)}
          >
            <span className="collection-pictures" aria-hidden="true">
              {/* 不够三张，或者还没有取到时，留空的位置 */}
              {[0, 1, 2].map((index) => (
                <span key={index} className="collection-cover">
                  {covers[index] !== undefined && (
                    <Thumbnail key={covers[index]} loading="lazy" src={api.image(covers[index], 320)} alt="" />
                  )}
                </span>
              ))}
            </span>
            <span className="collection-text">
              <span className="collection-name">{name}</span>
              <span className="collection-about label-md">
                @naiwa_archive
                <Icon name="verified" />
                <span>{count} 项</span>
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

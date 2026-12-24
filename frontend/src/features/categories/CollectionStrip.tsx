import type { MouseEvent } from 'react';
import { useRef } from 'react';
import { Icon } from '../../components/Icon';
import { COLLECTIONS, findPicture, listPictures } from '../../data/pictures';

interface CollectionStripProps {
  /** 选中的合集。空的表示没有选合集 */
  readonly chosen: string;
  readonly onChoose: (collection: string, event: MouseEvent) => void;
}

/** 分类合集：横着排成一条，宽屏两侧有箭头 */
export function CollectionStrip({ chosen, onChoose }: CollectionStripProps) {
  const stripRef = useRef<HTMLDivElement | null>(null);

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
    <div className="collections">
      <button className="arrow arrow-left" type="button" aria-label="向左滚动合集" onClick={() => move(-1)}>
        <Icon name="chevron-left" />
      </button>
      <div ref={stripRef} className="strip">
        {COLLECTIONS.map(({ name, covers }) => (
          <button
            key={name}
            className="collection"
            type="button"
            aria-pressed={name === chosen}
            onClick={(event) => onChoose(name, event)}
          >
            <span className="collection-pictures">
              {covers.map((id) => (
                <img key={id} loading="lazy" src={findPicture(id)?.src} alt="" />
              ))}
            </span>
            <span className="collection-text">
              <span className="collection-name">{name}</span>
              <span className="collection-about label-md">
                @naiwa_archive
                <Icon name="verified" />
                <span>{listPictures({ series: name }).length} 项</span>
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

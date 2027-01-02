// 翻页：一页一页地看，每一页的最后告诉网站下一页从哪里开始。
import { LibraryCover } from '../../components/LibraryCover';
import { nameOf } from '../../format';
import type { ListPage } from './algorithms';

interface PagingListProps {
  readonly pages: readonly ListPage[];
}

export function PagingList({ pages }: PagingListProps) {
  return (
    <ol className="pages">
      {pages.map(({ pictures, cursor }, index) => (
        <li key={index}>
          <span>第 {index + 1} 页</span>
          <div>
            {pictures.map((picture) => (
              <LibraryCover key={picture.id} picture={picture.id} alt="" title={nameOf(picture)} />
            ))}
            {/* 每一页的前半段都一样，后半段才是从哪一张开始 */}
            <small>{cursor ? `→ ${cursor.slice(-10)}` : '到底了'}</small>
          </div>
        </li>
      ))}
    </ol>
  );
}

import { useEffect, useRef, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { ListEnd } from '../../components/ListEnd';
import { PictureWall } from '../../components/PictureWall';
import type { ShownPictures } from '../../data/pictures';

export type CategoryKind = 'series' | 'tag';
export type CategorySort = 'likes' | 'newest';

export interface ActiveCategory {
  readonly kind: CategoryKind;
  readonly name: string;
  readonly count: number;
  readonly covers: readonly number[];
}

interface CategorySubpageProps {
  readonly category: ActiveCategory;
  readonly sort: CategorySort;
  readonly query: string;
  readonly list: ShownPictures;
  readonly onSortChange: (sort: CategorySort) => void;
  readonly onClearSearch: () => void;
  readonly onRetry: () => void;
}

/** 选中的合集或标签子页：居中的标题、元信息、封面圆标、排序/分享操作和瀑布流图片墙 */
export function CategorySubpage({
  category,
  sort,
  query,
  list,
  onSortChange,
  onClearSearch,
  onRetry,
}: CategorySubpageProps) {
  const navigationType = useNavigationType();
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  const [shareState, setShareState] = useState<'idle' | 'copied' | 'failed'>('idle');

  const displayCount = list.total > 0 || list.status === 'ready' ? list.total : category.count;

  useEffect(() => {
    if (navigationType === 'PUSH') headingRef.current?.focus({ preventScroll: true });
  }, [category.kind, category.name, navigationType]);

  useEffect(() => () => window.clearTimeout(timerRef.current), []);

  async function handleShare() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setShareState('copied');
    } catch {
      setShareState('failed');
    }
    window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setShareState('idle'), 1600);
  }

  return (
    <section className="category-subpage" aria-label={category.name}>
      <header className="category-hero">
        <h1 ref={headingRef} tabIndex={-1}>{category.name}</h1>
        <p className="category-meta label-md">
          <span>@naiwa_archive</span>
          <Icon name="verified" />
          <span aria-hidden="true">·</span>
          <span className="number">
            {query ? `${category.count} 张` : `${displayCount} 张`}
          </span>
        </p>
        <span className="category-badge" aria-hidden="true">
          <img src="/images/logo.svg" alt="" decoding="async" />
        </span>
        <div className="category-actions">
          <div className="category-sort" data-sort={sort} role="group" aria-label="排序方式">
            <button
              type="button"
              aria-pressed={sort === 'likes'}
              onClick={() => onSortChange('likes')}
            >
              最受欢迎
            </button>
            <button
              type="button"
              aria-pressed={sort === 'newest'}
              onClick={() => onSortChange('newest')}
            >
              最新收录
            </button>
          </div>
          <button
            className="category-icon-btn"
            type="button"
            aria-label={shareState === 'copied' ? '已复制链接' : '复制分类链接'}
            title={shareState === 'copied' ? '已复制链接' : '复制链接'}
            onClick={handleShare}
          >
            <Icon name={shareState === 'copied' ? 'check' : 'share'} />
          </button>
        </div>
        <span className="category-live" aria-live="polite">
          {shareState === 'copied' ? '已复制分类链接' : shareState === 'failed' ? '复制失败' : ''}
        </span>
      </header>

      {query !== '' && (
        <div className="category-search-bar" role="status">
          {list.waitingForFirstPage ? (
            <p className="body-md">
              正在「{category.name}」里搜索“{query}”…
              <span className="loading-mark" aria-hidden="true" />
            </p>
          ) : list.pictures.length > 0 ? (
            <p className="body-md">
              在「{category.name}」里找到 <span className="number">{list.total}</span> 张“{query}”
            </p>
          ) : (
            <div className="category-empty">
              <p className="body-md">在「{category.name}」里没有找到“{query}”</p>
              <button className="button label-lg" type="button" onClick={onClearSearch}>
                查看全部 {category.name}
              </button>
            </div>
          )}
        </div>
      )}

      <PictureWall
        list={list}
        resetKey={`${category.kind}:${category.name}:${sort}:${query}`}
        label={category.name}
      />
      <ListEnd list={{ ...list, retry: onRetry }} waitingInHeading={query !== '' && list.waitingForFirstPage}>
        {query === '' && list.status === 'ready' && list.pictures.length === 0 && (
          <p className="list-end body-md notice-enter">这个分类里还没有图片</p>
        )}
      </ListEnd>
    </section>
  );
}

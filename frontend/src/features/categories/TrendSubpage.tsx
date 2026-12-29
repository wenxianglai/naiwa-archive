import { useEffect, useId, useRef, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { ListEnd } from '../../components/ListEnd';
import { PictureWall } from '../../components/PictureWall';
import { Bone } from '../../components/Skeleton';
import { Thumbnail } from '../../components/Thumbnail';
import { api } from '../../data/api';
import { useTagCollections, type Category } from '../../data/categories';
import type { ShownPictures } from '../../data/pictures';
import type { ActiveCategory } from './CategorySubpage';

export type TrendTab = 'pictures' | 'collections';
export type TrendSort = 'likes' | 'newest' | 'oldest';

const SORT_OPTIONS: readonly { readonly value: TrendSort; readonly label: string }[] = [
  { value: 'likes', label: '最受欢迎' },
  { value: 'newest', label: '最新收录' },
  { value: 'oldest', label: '最早收录' },
];

interface TrendSubpageProps {
  readonly topic: ActiveCategory;
  readonly collections: readonly Category[];
  readonly sort: TrendSort;
  readonly tab: TrendTab;
  readonly list: ShownPictures;
  readonly onTabChange: (tab: TrendTab) => void;
  readonly onSortChange: (sort: TrendSort) => void;
  readonly onOpenSeries: (name: string) => void;
  readonly onRetry: () => void;
}

/** 趋势（标签）子页：三栏工具栏（标题 / 图片与合集切换 / 排序与分享）和下方瀑布流或合集网格 */
export function TrendSubpage({
  topic,
  collections,
  sort,
  tab,
  list,
  onTabChange,
  onSortChange,
  onOpenSeries,
  onRetry,
}: TrendSubpageProps) {
  const navigationType = useNavigationType();
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const sortWrapRef = useRef<HTMLDivElement | null>(null);
  const sortBtnRef = useRef<HTMLButtonElement | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  const menuId = useId();
  const [sortOpen, setSortOpen] = useState(false);
  const [shareState, setShareState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [announcement, setAnnouncement] = useState('');

  const tagCollections = useTagCollections(topic.name, collections, tab === 'collections');
  const currentSortLabel = SORT_OPTIONS.find((item) => item.value === sort)?.label ?? '最受欢迎';

  useEffect(() => {
    if (navigationType === 'PUSH') headingRef.current?.focus({ preventScroll: true });
  }, [topic.name, navigationType]);

  useEffect(() => {
    if (tab === 'collections') setSortOpen(false);
  }, [tab]);

  useEffect(() => {
    if (!sortOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !sortWrapRef.current?.contains(event.target)) {
        setSortOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setSortOpen(false);
        sortBtnRef.current?.focus();
      }
    };
    window.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [sortOpen]);

  useEffect(() => () => window.clearTimeout(timerRef.current), []);

  function announce(message: string) {
    setAnnouncement(message);
    window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => {
      setShareState('idle');
      setAnnouncement('');
    }, 1600);
  }

  async function handleShare() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setShareState('copied');
      announce('已复制趋势链接');
    } catch {
      setShareState('failed');
      announce('复制失败');
    }
  }

  function handleSelectSort(nextSort: TrendSort, label: string) {
    setSortOpen(false);
    sortBtnRef.current?.focus();
    if (nextSort !== sort) {
      onSortChange(nextSort);
      announce(`已切换为${label}`);
    }
  }

  return (
    <section className="trend-subpage" aria-label={topic.name}>
      <header className="trend-toolbar">
        <div className="trend-heading">
          <h1 ref={headingRef} tabIndex={-1}>{topic.name}</h1>
        </div>

        <div className="trend-tabs" data-tab={tab} role="tablist" aria-label="浏览方式">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'pictures'}
            onClick={() => onTabChange('pictures')}
          >
            图片
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'collections'}
            onClick={() => onTabChange('collections')}
          >
            合集
          </button>
        </div>

        <div className="trend-tools">
          <div className="trend-sort-wrap" ref={sortWrapRef}>
            <button
              ref={sortBtnRef}
              className="category-icon-btn"
              type="button"
              data-open={sortOpen || undefined}
              aria-haspopup="menu"
              aria-expanded={sortOpen}
              aria-controls={menuId}
              disabled={tab === 'collections'}
              aria-label={`排序方式，当前${currentSortLabel}`}
              title={`排序：${currentSortLabel}`}
              onClick={() => setSortOpen((prev) => !prev)}
            >
              <Icon name="sort" />
            </button>
            {sortOpen && (
              <div className="trend-sort-menu" id={menuId} role="menu" aria-label="排序方式">
                {SORT_OPTIONS.map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    role="menuitemradio"
                    aria-checked={sort === option.value}
                    onClick={() => handleSelectSort(option.value, option.label)}
                  >
                    <span>{option.label}</span>
                    {sort === option.value && <Icon name="check" />}
                  </button>
                ))}
              </div>
            )}
          </div>
          <button
            className="category-icon-btn"
            type="button"
            aria-label={shareState === 'copied' ? '已复制链接' : '复制趋势链接'}
            title={shareState === 'copied' ? '已复制链接' : '复制链接'}
            onClick={handleShare}
          >
            <Icon name={shareState === 'copied' ? 'check' : 'share'} />
          </button>
        </div>

        <span className="category-live" aria-live="polite">{announcement}</span>
      </header>

      {tab === 'pictures' ? (
        <>
          <PictureWall
            list={list}
            resetKey={`tag:${topic.name}:${sort}`}
            label={topic.name}
          />
          <ListEnd list={{ ...list, retry: onRetry }}>
            {list.status === 'ready' && list.pictures.length === 0 && (
              <p className="list-end body-md notice-enter">这个话题里还没有图片</p>
            )}
          </ListEnd>
        </>
      ) : tagCollections.status === 'loading' ? (
        <div className="trend-collections-grid skeleton" aria-hidden="true">
          {[0, 1, 2, 3].map((i) => (
            <div className="collection" key={i}>
              <div className="collection-pictures">
                {[0, 1, 2].map((j) => <span className="collection-cover" key={j} />)}
              </div>
              <div className="collection-text">
                <Bone width={i % 2 ? 94 : 72} height={14} />
                <Bone width={120} height={10} />
              </div>
            </div>
          ))}
        </div>
      ) : tagCollections.status === 'failed' ? (
        <div className="category-empty" role="alert">
          <p className="body-md">合集没有加载出来</p>
          <button className="button label-lg" type="button" onClick={tagCollections.retry}>
            再试一次
          </button>
        </div>
      ) : tagCollections.items.length === 0 ? (
        <p className="list-end body-md notice-enter">没有包含「{topic.name}」的合集</p>
      ) : (
        <div className="trend-collections-grid">
          {tagCollections.items.map(({ name, count, covers }) => (
            <button
              key={name}
              className="collection"
              type="button"
              onClick={() => onOpenSeries(name)}
            >
              <span className="collection-pictures" aria-hidden="true">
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
      )}
    </section>
  );
}

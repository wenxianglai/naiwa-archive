import type { MouseEvent } from 'react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useNavigationType, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { ListEnd } from '../components/ListEnd';
import { PictureWall } from '../components/PictureWall';
import { Bone } from '../components/Skeleton';
import { api } from '../data/api';
import { useCategories } from '../data/categories';
import { allPictures, usePictures } from '../data/pictures';
import {
  CategorySubpage,
  type ActiveCategory,
  type CategoryKind,
  type CategorySort,
} from '../features/categories/CategorySubpage';
import { CollectionStrip } from '../features/categories/CollectionStrip';
import { TrendRows } from '../features/categories/TrendRows';
import { TrendSubpage, type TrendSort, type TrendTab } from '../features/categories/TrendSubpage';

/** 停下来四分之一秒以后的文字。不然每打一个字，就要问一次接口 */
function useSettled(text: string): string {
  const [settled, setSettled] = useState(text);
  useEffect(() => {
    if (!text) {
      setSettled('');
      return;
    }
    const timer = window.setTimeout(() => setSettled(text), 250);
    return () => window.clearTimeout(timer);
  }, [text]);
  return text === '' ? '' : settled;
}

/** 横着移动一排话题或合集，让选中的露出来，尽量排在最前面。不用 scrollIntoView，因为它会连页面一起移动 */
function moveToChosen(row: HTMLElement) {
  const start = row.getBoundingClientRect().left + parseFloat(getComputedStyle(row).scrollPaddingLeft);
  const goals = [...row.querySelectorAll<HTMLElement>('[aria-pressed="true"]')]
    .filter((button) => button.offsetWidth > 0)
    .map((button) => Math.round(row.scrollLeft + button.getBoundingClientRect().left - start));
  // 每个话题有几遍。太靠左的那一遍移不到最前面，就用下一遍
  if (goals.length) row.scrollTo({ left: goals.find((left) => left >= 0) ?? 0, behavior: 'instant' });
}

function TrendSkeleton() {
  return (
    <div className="trends skeleton" aria-hidden="true">
      {[0, 1].map((row) => (
        <div className="topic-placeholders" key={row}>
          {Array.from({ length: 12 }, (_, i) => (
            <span key={i} className="topic">
              <span className="sk" />
              <Bone width={[60, 96, 76, 86][(row + i) % 4]} />
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}

function CollectionSkeleton() {
  return (
    <div className="strip skeleton" aria-hidden="true">
      {[0, 1, 2, 3, 4].map((i) => (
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
  );
}

export function CategoriesPage() {
  const { topics, collections, status, retry, knownName } = useCategories();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigationType = useNavigationType();
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const lastPressRef = useRef({ name: '', time: 0 });

  // 选中的写在网址里，所以刷新、返回和分享以后还在。网址里的名字找不到图片时，显示全部
  const series = knownName('series', searchParams.get('series'));
  const tag = knownName('tags', searchParams.get('tag'));
  const active: ActiveCategory | null = series
    ? (() => {
        const found = collections.find((item) => item.name === series);
        return { kind: 'series', name: series, count: found?.count ?? 0, covers: found?.covers ?? [] };
      })()
    : tag
      ? (() => {
          const found = topics.find((item) => item.name === tag);
          return { kind: 'tag', name: tag, count: found?.count ?? 0, covers: found?.covers ?? [] };
        })()
      : null;

  const sortParam = searchParams.get('sort');
  const trendSort: TrendSort = sortParam === 'newest' || sortParam === 'oldest' ? sortParam : 'likes';
  const sort: CategorySort = sortParam === 'newest' ? 'newest' : 'likes';
  const trendTab: TrendTab = searchParams.get('tab') === 'collections' ? 'collections' : 'pictures';
  const isSeries = active?.kind === 'series';
  const isTag = active?.kind === 'tag';
  const rawQuery = isSeries ? (searchParams.get('q') ?? '') : '';
  const [submittedQuery, setSubmittedQuery] = useState<string | undefined>(rawQuery);
  const preview = useSettled(rawQuery.trim());
  const effectiveQuery = isSeries && (submittedQuery === rawQuery ? rawQuery.trim() : preview) || '';

  useEffect(() => {
    document.title = active ? `奶蛙档案馆 — ${active.name}` : '奶蛙档案馆 — 分类';
  }, [active?.name]);

  const list = usePictures(
    active
      ? allPictures({
          series: isSeries ? active.name : undefined,
          tag: isTag ? [active.name] : undefined,
          q: effectiveQuery || undefined,
          sort: isTag ? trendSort : sort,
        })
      : allPictures({}),
  );
  const shownKey = useRef(list.source.key);
  const hasPictures = list.pictures.length > 0;
  const waiting = status === 'loading' && !topics.length && !collections.length;
  const leadCoverId = isSeries ? (active.covers[0] ?? list.pictures[0]?.id) : undefined;

  useLayoutEffect(() => {
    if (active || navigationType === 'REPLACE') return;
    document.querySelectorAll<HTMLElement>('.trend-row, .strip').forEach(moveToChosen);
  }, [active?.kind, active?.name, topics.length, collections.length]);

  useLayoutEffect(() => {
    const changed = shownKey.current !== list.source.key;
    shownKey.current = list.source.key;
    if (active) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let fade: Animation | undefined;
    if (changed && navigationType === 'REPLACE' && hasPictures && !motion.matches) {
      const wall = document.querySelector('.page-categories .gallery');
      fade = wall?.animate([{ opacity: .45 }, { opacity: 1 }], {
        duration: 240,
        easing: 'cubic-bezier(.2, 0, 0, 1)',
      });
    }

    function syncMotion() {
      fade?.cancel();
      if (tag) document.querySelectorAll<HTMLElement>('.trend-row').forEach(moveToChosen);
    }
    motion.addEventListener('change', syncMotion);
    return () => {
      motion.removeEventListener('change', syncMotion);
      fade?.cancel();
    };
  }, [list.source.key, navigationType, hasPictures, active?.name, tag]);

  // 进入一个合集或标签子页。连点两下只算一下
  function openCategory(kind: CategoryKind, name: string, event: MouseEvent) {
    const last = lastPressRef.current;
    if (name === last.name && event.timeStamp - last.time < 500) return;
    lastPressRef.current = { name, time: event.timeStamp };
    setSubmittedQuery(undefined);
    setSearchParams({ [kind]: name });
  }

  function handleBack() {
    setSubmittedQuery(undefined);
    setSearchParams({});
  }

  function handleSortChange(nextSort: TrendSort) {
    const next = new URLSearchParams(searchParams);
    if (nextSort === 'likes') next.delete('sort');
    else next.set('sort', nextSort);
    setSearchParams(next, { replace: true });
  }

  function handleTabChange(nextTab: TrendTab) {
    const next = new URLSearchParams(searchParams);
    if (nextTab === 'collections') next.set('tab', 'collections');
    else next.delete('tab');
    setSearchParams(next, { replace: true });
  }

  function handleOpenSeries(name: string) {
    setSubmittedQuery(undefined);
    setSearchParams({ series: name });
  }

  function handleSubpageSearch(value: string, submit = false) {
    setSubmittedQuery(submit ? value : undefined);
    if (value === rawQuery) return;
    const next = new URLSearchParams(searchParams);
    if (value) next.set('q', value);
    else next.delete('q');
    setSearchParams(next, { replace: true });
  }

  // 话题和图片常常一起没有取到，所以“再试一次”两样都取
  function handleRetry() {
    list.retry();
    if (status === 'failed') retry();
  }

  return (
    <AppShell
      activeNav="categories"
      pageClassName={
        isSeries
          ? 'page-categories page-category-detail'
          : isTag
            ? 'page-categories page-trend-detail'
            : 'page-categories'
      }
      {...(isSeries && {
        searchScope: {
          label: active.name,
          coverSrc: leadCoverId !== undefined ? api.image(leadCoverId, 320) : undefined,
          onClear: handleBack,
        },
        searchPlaceholder: '搜索合集内奶蛙',
        searchAriaLabel: `在${active.name}里搜索奶蛙`,
        searchValue: rawQuery,
        onSearchChange: handleSubpageSearch,
        searchSuggests: false,
      })}
      {...(isTag && {
        searchValue: active.name,
        searchPlaceholder: '搜索奶蛙、标签或编号',
        searchAriaLabel: '搜索奶蛙',
        searchSuggests: true,
        onSearchClear: handleBack,
      })}
    >
      {isSeries ? (
        <CategorySubpage
          category={active}
          sort={sort}
          query={effectiveQuery}
          list={list}
          onSortChange={handleSortChange}
          onClearSearch={() => handleSubpageSearch('', true)}
          onRetry={handleRetry}
        />
      ) : isTag ? (
        <TrendSubpage
          topic={active}
          collections={collections}
          sort={trendSort}
          tab={trendTab}
          list={list}
          onTabChange={handleTabChange}
          onSortChange={handleSortChange}
          onOpenSeries={handleOpenSeries}
          onRetry={handleRetry}
        />
      ) : (
        <>
          <section className="part" aria-label="趋势">
            <h1>
              趋势
              {!waiting && status === 'loading' && <span className="loading-mark" aria-hidden="true" />}
            </h1>
            {waiting ? <TrendSkeleton /> : (
              <TrendRows
                topics={topics}
                chosen=""
                isStill={false}
                onChoose={(topic, event) => openCategory('tag', topic, event)}
                onShowAll={handleBack}
              />
            )}
          </section>

          {(waiting || collections.length > 0) && (
            <section className="part" aria-label="分类合集">
              <h2>分类合集</h2>
              {waiting ? <CollectionSkeleton /> : (
                <CollectionStrip
                  collections={collections}
                  chosen=""
                  onChoose={(collection, event) => openCategory('series', collection, event)}
                />
              )}
            </section>
          )}

          <section className="part" aria-label="图片">
            <div className="results">
              <h2 ref={headingRef} tabIndex={-1} aria-live="polite">
                全部图片{' '}
                {list.waitingForFirstPage ? (
                  <span className={hasPictures ? 'count loading-label' : 'sk-status'}>
                    正在加载…<span className="loading-mark" aria-hidden="true" />
                  </span>
                ) : list.total > 0 && <span className="count">{list.total} 张</span>}
              </h2>
            </div>
            <PictureWall list={list} label="全部图片" />
            <ListEnd list={{ ...list, retry: handleRetry }} waitingInHeading={list.waitingForFirstPage} />
          </section>
        </>
      )}
    </AppShell>
  );
}

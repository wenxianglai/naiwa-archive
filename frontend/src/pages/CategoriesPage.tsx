import type { MouseEvent } from 'react';
import { useEffect, useLayoutEffect, useRef } from 'react';
import { Link, useNavigationType, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { ListEnd } from '../components/ListEnd';
import { PictureWall } from '../components/PictureWall';
import { useCategories } from '../data/categories';
import { allPictures, usePictures } from '../data/pictures';
import { CollectionStrip } from '../features/categories/CollectionStrip';
import { TrendRows } from '../features/categories/TrendRows';

/** 横着移动一排话题或合集，让选中的露出来，尽量排在最前面。不用 scrollIntoView，因为它会连页面一起移动 */
function moveToChosen(row: HTMLElement) {
  const start = row.getBoundingClientRect().left + parseFloat(getComputedStyle(row).scrollPaddingLeft);
  const goals = [...row.querySelectorAll<HTMLElement>('[aria-pressed="true"]')]
    .filter((button) => button.offsetWidth > 0)
    .map((button) => Math.round(row.scrollLeft + button.getBoundingClientRect().left - start));
  // 每个话题有几遍。太靠左的那一遍移不到最前面，就用下一遍
  if (goals.length) row.scrollTo({ left: goals.find((left) => left >= 0) ?? 0, behavior: 'instant' });
}

export function CategoriesPage() {
  const { topics, collections, status, retry, knownName } = useCategories();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigationType = useNavigationType();
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const lastPressRef = useRef({ name: '', time: 0 });

  useEffect(() => {
    document.title = '奶蛙档案馆 — 分类';
  }, []);

  // 选中的写在网址里，所以刷新、返回和分享以后还在。网址里的名字找不到图片时，显示全部
  const series = knownName('series', searchParams.get('series'));
  const tag = knownName('tags', searchParams.get('tag'));
  const names = [series, tag].filter(Boolean);
  const list = usePictures(allPictures({ series: series || undefined, tag: tag ? [tag] : undefined }));
  const shownKey = useRef(list.source.key);
  const hasPictures = list.pictures.length > 0;

  // 从网址、链接或历史来到这里时，选中的可能在看不到的地方。
  // 在这一页点选用的是 REPLACE，那时它就在手指下面，不要动
  useLayoutEffect(() => {
    if (names.length === 0 || navigationType === 'REPLACE') return;
    document.querySelectorAll<HTMLElement>('.trend-row, .strip').forEach(moveToChosen);
  }, [series, tag, topics.length, collections.length]);

  useLayoutEffect(() => {
    const changed = shownKey.current !== list.source.key;
    shownKey.current = list.source.key;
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
  }, [list.source.key, navigationType, hasPictures, tag, series]);

  // 选了一个，就放下原来的。再点一次选中的，也放下。连点两下只算一下
  function toggle(kind: 'series' | 'tag', name: string, event: MouseEvent) {
    const last = lastPressRef.current;
    if (name === last.name && event.timeStamp - last.time < 500) return;
    lastPressRef.current = { name, time: event.timeStamp };
    setSearchParams(names.includes(name) ? {} : { [kind]: name }, { replace: true });
  }

  function showAll() {
    if (names.length > 0) setSearchParams({}, { replace: true });
  }

  // 话题和图片常常一起没有取到，所以“再试一次”两样都取
  function handleRetry() {
    list.retry();
    if (status === 'failed') retry();
  }

  function handleShowAll() {
    showAll();
    // 按钮点过就消失了，所以把焦点接到标题上，用键盘的人才能从这里接着看
    requestAnimationFrame(() => headingRef.current?.focus({ preventScroll: true }));
  }

  return (
    <AppShell activeNav="categories" pageClassName="page-categories">
      <section className="part" aria-label="趋势">
        <h1>
          趋势
          {status === 'loading' && <span className="loading-mark" aria-hidden="true" />}
        </h1>
        <TrendRows
          topics={topics}
          chosen={tag}
          isStill={names.length > 0}
          onChoose={(topic, event) => toggle('tag', topic, event)}
          onShowAll={showAll}
        />
      </section>

      {collections.length > 0 && (
        <section className="part" aria-label="分类合集">
          <h2>分类合集</h2>
          <CollectionStrip
            collections={collections}
            chosen={series}
            onChoose={(collection, event) => toggle('series', collection, event)}
          />
        </section>
      )}

      <section className="part" aria-label="图片">
        <div className="results">
          <h2 ref={headingRef} tabIndex={-1} aria-live="polite">
            {names.join(' · ') || '全部图片'}{' '}
            {list.waitingForFirstPage ? (
              <span className="count loading-label">
                正在加载…<span className="loading-mark" aria-hidden="true" />
              </span>
            ) : list.total > 0 && <span className="count">{list.total} 张</span>}
          </h2>
          {names.length > 0 && (
            <button className="button label-lg" type="button" onClick={handleShowAll}>
              看全部图片
            </button>
          )}
        </div>
        <PictureWall list={list} label={names.join(' · ') || '全部图片'}>
          {(picture, image) => (
            <Link className="card" to={picture.href} aria-label={picture.label}>
              {image}
            </Link>
          )}
        </PictureWall>
        <ListEnd list={{ ...list, retry: handleRetry }} waitingInHeading={list.waitingForFirstPage} />
      </section>
    </AppShell>
  );
}

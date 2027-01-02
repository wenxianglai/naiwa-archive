import { useEffect, useLayoutEffect, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { ListEnd } from '../components/ListEnd';
import { MediaFilter, mediaTypeOf } from '../components/MediaFilter';
import { Thumbnail } from '../components/Thumbnail';
import { api } from '../data/api';
import { allPictures, usePictures } from '../data/pictures';
import { type MedalRank, useRankingGlow } from '../features/ranking/useRankingGlow';

const STEPS = ['first', 'second', 'third'] as const;
const MEDAL_LABELS = ['冠军', '亚军', '季军'] as const;
const SHOWN_AT_FIRST = 23; // 按“查看剩下”之前，显示到第几名（第 4–23 名共 20 个）
const FIRST_EXTRA_ROW = SHOWN_AT_FIRST - STEPS.length;

export function RankingPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const glowRef = useRef<HTMLDivElement | null>(null);
  const { show: showGlow, hide: hideGlow } = useRankingGlow(glowRef);

  const showAll = searchParams.has('all');

  useEffect(() => {
    document.title = '奶蛙档案馆 — 排行';
  }, []);

  // 名次是接口排好的。访客点赞以后只变数字，图片不会在手指下面换位置，下次来再重新排
  const list = usePictures(allPictures(
    { sort: 'likes', media_type: mediaTypeOf(searchParams) }, showAll ? undefined : SHOWN_AT_FIRST,
  ));
  const rows = list.pictures.slice(STEPS.length, showAll ? undefined : SHOWN_AT_FIRST);
  const remaining = list.total - SHOWN_AT_FIRST;
  const hasMoreButton = !showAll && remaining > 0 && list.status !== 'failed';

  const rowsRef = useRef<HTMLDivElement | null>(null);
  const isShowingRestRef = useRef(false);
  useLayoutEffect(() => {
    if (!showAll || !isShowingRestRef.current || rows.length <= FIRST_EXTRA_ROW) return;
    isShowingRestRef.current = false;
    const items = rowsRef.current!.children;
    items[FIRST_EXTRA_ROW].querySelector<HTMLAnchorElement>('h3 a')?.focus({ preventScroll: true });

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (motion.matches) return;
    const animations: Animation[] = [];
    for (let i = FIRST_EXTRA_ROW; i < items.length; i++) {
      const rect = items[i].getBoundingClientRect();
      if (rect.top >= window.innerHeight) break;
      if (rect.bottom <= 0) continue;
      const delay = Math.min(animations.length, 3) * 18;
      animations.push(
        items[i].querySelector('.thumb')!.animate(
          [{ opacity: .45, translate: '0 6px', scale: .985 }, { opacity: 1, translate: '0 0', scale: 1 }],
          { duration: 260, delay, easing: 'cubic-bezier(.2, 0, 0, 1)', fill: 'backwards' },
        ),
      );
    }
    const last = animations[animations.length - 1];
    if (!last) return;
    const stop = () => {
      motion.removeEventListener('change', stop);
      animations.forEach((animation) => animation.cancel());
    };
    motion.addEventListener('change', stop);
    last.onfinish = () => motion.removeEventListener('change', stop);
    return stop;
  }, [showAll, rows.length]);

  function handleShowRest() {
    const next = new URLSearchParams(searchParams);
    next.set('all', '');
    setSearchParams(next, { replace: true });
    isShowingRestRef.current = true;
    list.loadMore();
  }

  return (
    <AppShell
      activeNav="ranking"
      pageClassName="page-ranking"
      backgroundSlot={<div ref={glowRef} className="glow" aria-hidden="true" />}
      hideBackToTop={hasMoreButton}
      onBackToTop={() => {
        hideGlow();
        headingRef.current?.focus({ preventScroll: true });
        if (showAll) {
          const next = new URLSearchParams(searchParams);
          next.delete('all');
          setSearchParams(next, { replace: true });
        }
      }}
    >
      <div className="ranking-shell">
        <header className="ranking-head">
          <h1 ref={headingRef} className="headline-lg" tabIndex={-1}>
            排行榜
          </h1>
          <MediaFilter />
        </header>

        <section className="podium" aria-label="前三名领奖台" aria-busy={list.waitingForFirstPage}>
          {STEPS.map((step, index) => {
            const picture = list.pictures[index];
            const medalRank = (index + 1) as MedalRank;
            if (!picture) {
              // 图片来到以前，先放空的领奖台卡片占位
              if (list.status !== 'loading') return null;
              return (
                <div key={step} className={`step ${step}`} aria-hidden="true">
                  <div className="block loading-card">
                    <div className="podium-frame">
                      <span className="podium-photo loading-shape" aria-hidden="true" />
                    </div>
                    <div className="block-info">
                      <span className="loading-badge loading-shape" />
                      <span className="loading-line loading-shape" />
                      <span className="loading-pill loading-shape" />
                    </div>
                  </div>
                </div>
              );
            }
            return (
              // 光要用 mouseenter 和 mouseleave。换成 pointerleave 的话，手指一抬起来光就熄灭了
              <div
                key={step}
                className={`step ${step}`}
                onMouseEnter={() => showGlow(medalRank)}
                onMouseLeave={hideGlow}
              >
                <article className="block">
                  <div className="podium-frame">
                    <Link
                      className="podium-photo"
                      to={picture.href}
                      tabIndex={-1}
                      aria-hidden="true"
                    >
                      <span className="podium-image">
                        <Thumbnail key={picture.id} src={api.image(picture.record, 640)} alt="" gif={picture.record.media_type === 'gif'} />
                      </span>
                    </Link>
                  </div>

                  <div className="block-info">
                    <span className="place" role="img" aria-label={`第 ${medalRank} 名，${MEDAL_LABELS[index]}`}>
                      {medalRank}
                    </span>
                    <div className="block-text">
                      <h2>
                        <Link to={picture.href} aria-label={picture.label}>{picture.title}</Link>
                      </h2>
                      {picture.tags.length > 0 && (
                        <span className="block-tag">
                          <Icon name="hash" />
                          {picture.tags[0]}
                        </span>
                      )}
                    </div>
                    <button
                      className="like-pill label-md number"
                      type="button"
                      aria-label={`点赞 ${picture.title}，${picture.likeNote ?? picture.likes}`}
                      aria-pressed={picture.liked}
                      onClick={picture.toggleLiked}
                    >
                      <Icon name={picture.heart} />
                      {picture.likeNote ? <span className="notice-text">{picture.likeNote}</span> : picture.likes}
                    </button>
                  </div>
                </article>
              </div>
            );
          })}
        </section>

        <section className="ranking-board" aria-label="完整榜单">
          {rows.length > 0 && (
            <div className="board-head">
              <h2 className="headline-md">完整榜单</h2>
              <span className="board-range label-md number">
                第 4 – {rows.length + STEPS.length} 名
              </span>
            </div>
          )}

          <div className="rows" ref={rowsRef}>
            {rows.map((picture, index) => (
              <article key={picture.id} className="row">
                <div className="thumb">
                  <Thumbnail loading="lazy" src={api.image(picture.record, 640)} alt="" gif={picture.record.media_type === 'gif'} />
                  <span className="rank number" role="img" aria-label={`第 ${index + 4} 名`}>
                    {index + 4}
                  </span>
                </div>
                <div className="row-body">
                  <h3>
                    <Link to={picture.href}>{picture.title}</Link>
                  </h3>
                  <div className="row-meta">
                    {picture.tags.length > 0 && (
                      <span className="row-tag">
                        <Icon name="hash" />
                        <span className="row-tag-name">{picture.tags[0]}</span>
                      </span>
                    )}
                    <button
                      className="like-pill label-md number"
                      type="button"
                      aria-label={`点赞 ${picture.title}，${picture.likeNote ?? picture.likes}`}
                      aria-pressed={picture.liked}
                      onClick={picture.toggleLiked}
                    >
                      <Icon name={picture.heart} />
                      <span className={picture.likeNote ? 'notice-text' : undefined}>
                        {picture.likeNote ?? picture.likes}
                      </span>
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>

          {hasMoreButton ? (
            <button className="more label-lg" type="button" onClick={handleShowRest}>
              查看剩下 {remaining} 名
              <Icon name="chevron-down" />
            </button>
          ) : (
            <ListEnd list={list}>
              {list.pictures.length === 0 && (
                <p className="list-end body-md notice-enter">还没有图片上榜</p>
              )}
            </ListEnd>
          )}
        </section>
      </div>
    </AppShell>
  );
}

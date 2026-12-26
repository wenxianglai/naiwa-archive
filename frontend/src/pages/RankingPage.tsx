import { useEffect, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { listPictures } from '../data/pictures';
import { useVisitor } from '../data/visitor';
import { type MedalRank, useRankingGlow } from '../features/ranking/useRankingGlow';

const STEPS = ['first', 'second', 'third'] as const;
const SHOWN_AT_FIRST = 21; // 按“查看剩下”之前，显示到第几名

export function RankingPage() {
  useVisitor();
  const [searchParams, setSearchParams] = useSearchParams();
  const glowRef = useRef<HTMLDivElement | null>(null);
  const { show: showGlow, hide: hideGlow } = useRankingGlow(glowRef);

  const showAll = searchParams.has('all');

  useEffect(() => {
    document.title = '奶蛙档案馆 — 排行';
  }, []);

  const ranked = listPictures({ sort: 'likes' }).map((picture, index) => ({
    ...picture,
    rank: index + 1,
    step: STEPS[index],
  }));

  const podium = ranked.slice(0, 3);
  const rows = ranked.slice(3, showAll ? ranked.length : SHOWN_AT_FIRST);
  const remaining = ranked.length - SHOWN_AT_FIRST;

  function handleShowRest() {
    const next = new URLSearchParams(searchParams);
    next.set('all', '');
    setSearchParams(next, { replace: true });
    // 按钮点过就消失了，所以把焦点接到新出现的第一行，用键盘的人才能接着往下看
    requestAnimationFrame(() => {
      const links = document.querySelectorAll<HTMLElement>('.podium h2 a, .row h3 a');
      links[SHOWN_AT_FIRST]?.focus({ preventScroll: true });
    });
  }

  return (
    <AppShell
      activeNav="ranking"
      pageClassName="page-ranking"
      backgroundSlot={<div ref={glowRef} className="glow" aria-hidden="true" />}
    >
      <h1 className="headline-md">
        排行榜 <span className="ranked-by">按总点赞数排名</span>
      </h1>

      <section className="podium" aria-label="前三名领奖台">
        {podium.map((picture, index) => {
          const medalRank = (index + 1) as MedalRank;
          return (
            // 光要用 mouseenter 和 mouseleave。换成 pointerleave 的话，手指一抬起来光就熄灭了。
            // 点开图片时也熄灭，因为图片会盖住光，不用在后面接着画
            <div key={picture.id} className={`step ${picture.step}`}>
              <a
                href={picture.href}
                tabIndex={-1}
                aria-hidden="true"
                onMouseEnter={() => showGlow(medalRank)}
                onMouseLeave={hideGlow}
                onClick={hideGlow}
              >
                <img src={picture.src} alt="" />
              </a>
              <div
                className="block"
                onMouseEnter={() => showGlow(medalRank)}
                onMouseLeave={hideGlow}
              >
                <h2>
                  <a href={picture.href} onClick={hideGlow}>
                    {picture.title}
                  </a>
                </h2>
                <span className="place" role="img" aria-label={`第 ${picture.rank} 名`}>
                  {picture.rank}
                </span>
                <button
                  className="label-lg"
                  type="button"
                  aria-label={`点赞 ${picture.title}，${picture.likes}`}
                  aria-pressed={picture.liked}
                  onClick={picture.toggleLiked}
                >
                  <Icon name={picture.heart} />
                  {picture.likes}
                </button>
              </div>
            </div>
          );
        })}
      </section>

      <section aria-label="完整榜单">
        <div className="rows">
          {rows.map((picture) => (
            <article key={picture.id} className="row">
              <div className="thumb">
                <img loading="lazy" src={picture.src} alt={picture.title} />
                <span className="rank" role="img" aria-label={`第 ${picture.rank} 名`}>
                  {picture.rank}
                </span>
              </div>
              <div className="row-text">
                <h3>
                  <a href={picture.href}>
                    {picture.title}
                  </a>
                </h3>
                <div className="row-meta">
                  <span className="row-tag">
                    <Icon name="hash" />
                    {picture.tag}
                  </span>
                  <button
                    type="button"
                    aria-label={`点赞 ${picture.title}，${picture.likes}`}
                    aria-pressed={picture.liked}
                    onClick={picture.toggleLiked}
                  >
                    <Icon name={picture.heart} />
                    <span>{picture.likes} 点赞</span>
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>

        {!showAll && (
          <button className="more label-lg" type="button" onClick={handleShowRest}>
            查看剩下 {remaining} 名
            <Icon name="chevron-down" />
          </button>
        )}
      </section>
    </AppShell>
  );
}

import { useEffect, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { ListEnd } from '../components/ListEnd';
import { api } from '../data/api';
import { allPictures, usePictures } from '../data/pictures';
import { type MedalRank, useRankingGlow } from '../features/ranking/useRankingGlow';

const STEPS = ['first', 'second', 'third'] as const;
const SHOWN_AT_FIRST = 21; // 按“查看剩下”之前，显示到第几名

export function RankingPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const glowRef = useRef<HTMLDivElement | null>(null);
  const { show: showGlow, hide: hideGlow } = useRankingGlow(glowRef);

  const showAll = searchParams.has('all');

  useEffect(() => {
    document.title = '奶蛙档案馆 — 排行';
  }, []);

  // 名次是接口排好的。访客点赞以后只变数字，图片不会在手指下面换位置，下次来再重新排
  const list = usePictures(allPictures({ sort: 'likes' }, SHOWN_AT_FIRST));
  const rows = list.pictures.slice(3, showAll ? undefined : SHOWN_AT_FIRST);
  const remaining = list.total - SHOWN_AT_FIRST;

  // “查看剩下”点过就消失了，所以等后面的来到以后，把焦点接到新出现的第一行，用键盘的人才能接着往下看
  const isShowingRestRef = useRef(false);
  useEffect(() => {
    if (!isShowingRestRef.current || rows.length <= SHOWN_AT_FIRST - 3) return;
    isShowingRestRef.current = false;
    const links = document.querySelectorAll<HTMLElement>('.row h3 a');
    links[SHOWN_AT_FIRST - 3]?.focus({ preventScroll: true });
  }, [rows.length]);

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
    >
      <h1 className="headline-md">
        排行榜 <span className="ranked-by">按总点赞数排名</span>
      </h1>

      <section className="podium" aria-label="前三名领奖台">
        {STEPS.map((step, index) => {
          const picture = list.pictures[index];
          const medalRank = (index + 1) as MedalRank;
          if (!picture) {
            // 图片来到以前，先放空的台阶
            if (list.status !== 'loading') return null;
            return (
              <div key={step} className={`step ${step}`}>
                <div className="block">
                  <span className="place">{medalRank}</span>
                </div>
              </div>
            );
          }
          return (
            // 光要用 mouseenter 和 mouseleave。换成 pointerleave 的话，手指一抬起来光就熄灭了。
            // 点开图片时也熄灭，因为图片会盖住光，不用在后面接着画
            <div key={step} className={`step ${step}`}>
              <a
                href={picture.href}
                tabIndex={-1}
                aria-hidden="true"
                onMouseEnter={() => showGlow(medalRank)}
                onMouseLeave={hideGlow}
                onClick={hideGlow}
              >
                <img src={api.image(picture.id, 640)} alt="" />
              </a>
              <div
                className="block"
                onMouseEnter={() => showGlow(medalRank)}
                onMouseLeave={hideGlow}
              >
                <h2>
                  <a href={picture.href} onClick={hideGlow}>
                    {picture.code}
                  </a>
                </h2>
                <span className="place" role="img" aria-label={`第 ${medalRank} 名`}>
                  {medalRank}
                </span>
                <button
                  className="label-lg"
                  type="button"
                  aria-label={`点赞 ${picture.code}，${picture.likeNote ?? picture.likes}`}
                  aria-pressed={picture.liked}
                  onClick={picture.toggleLiked}
                >
                  <Icon name={picture.heart} />
                  {picture.likeNote ?? picture.likes}
                </button>
              </div>
            </div>
          );
        })}
      </section>

      <section aria-label="完整榜单">
        <div className="rows">
          {rows.map((picture, index) => (
            <article key={picture.id} className="row">
              <div className="thumb">
                <img loading="lazy" src={api.image(picture.id, 320)} alt="" />
                <span className="rank" role="img" aria-label={`第 ${index + 4} 名`}>
                  {index + 4}
                </span>
              </div>
              <div className="row-text">
                <h3>
                  <a href={picture.href}>{picture.code}</a>
                </h3>
                <div className="row-meta">
                  {picture.tags.length > 0 && (
                    <span className="row-tag">
                      <Icon name="hash" />
                      {picture.tags[0]}
                    </span>
                  )}
                  <button
                    type="button"
                    aria-label={`点赞 ${picture.code}，${picture.likeNote ?? picture.likes}`}
                    aria-pressed={picture.liked}
                    onClick={picture.toggleLiked}
                  >
                    <Icon name={picture.heart} />
                    <span>{picture.likeNote ?? `${picture.likes} 点赞`}</span>
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>

        {!showAll && remaining > 0 && list.status !== 'failed' ? (
          <button className="more label-lg" type="button" onClick={handleShowRest}>
            查看剩下 {remaining} 名
            <Icon name="chevron-down" />
          </button>
        ) : (
          <ListEnd list={list}>
            {list.pictures.length === 0 && <p className="list-end body-md">还没有图片上榜</p>}
          </ListEnd>
        )}
      </section>
    </AppShell>
  );
}

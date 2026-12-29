import { useEffect, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { ListEnd } from '../components/ListEnd';
import { PictureTile, usePictureOverlay } from '../components/PictureTile';
import { Thumbnail } from '../components/Thumbnail';
import { api } from '../data/api';
import { allPictures, usePictures } from '../data/pictures';

const SKELETON_COUNT = 24;

type RankingSort = 'likes' | 'newest';

export function RankingPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const rowsRef = useRef<HTMLDivElement | null>(null);

  const sort: RankingSort = searchParams.get('sort') === 'newest' ? 'newest' : 'likes';
  const overlay = usePictureOverlay(sort);

  useEffect(() => {
    document.title = '奶蛙档案馆 — 排行';
  }, []);

  // 名次是接口排好的。访客点赞以后只变数字，图片不会在手指下面换位置，下次来再重新排
  const list = usePictures(allPictures({ sort }));
  const shown = list.pictures;
  const waiting = list.status === 'loading' && shown.length === 0;

  function updateParam(updates: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(updates)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearchParams(next, { replace: true });
  }

  return (
    <AppShell
      activeNav="ranking"
      pageClassName="page-ranking"
      onBackToTop={() => rowsRef.current?.querySelector<HTMLAnchorElement>('h2 a')?.focus({ preventScroll: true })}
    >
      <div className="ranking-shell">
        <div className="ranking-bar">
          <div className="ranking-segments" data-sort={sort} role="group" aria-label="排序方式">
            <button
              type="button"
              aria-pressed={sort === 'likes'}
              onClick={() => updateParam({ sort: null })}
            >
              最受欢迎
            </button>
            <button
              type="button"
              aria-pressed={sort === 'newest'}
              onClick={() => updateParam({ sort: 'newest' })}
            >
              最新收录
            </button>
          </div>
        </div>

        <section className="ranking-grid" aria-label="人气排行榜" aria-busy={list.waitingForFirstPage}>
          <div className={waiting ? 'rows skeleton' : 'rows'} key={sort} ref={rowsRef}>
            {waiting
              ? Array.from({ length: SKELETON_COUNT }, (_, index) => (
                <div key={index} className="row loading-row" aria-hidden="true">
                  <div className="thumb" />
                  <div className="card-info">
                    <span className="sk" style={{ width: ['68%', '53%', '80%', '61%'][index % 4] }} />
                  </div>
                </div>
              ))
              : shown.map((picture, index) => (
                <article key={picture.id} className="row">
                  <div className="thumb">
                    <PictureTile picture={picture} overlay={overlay}>
                      <Thumbnail loading={index < 12 ? undefined : 'lazy'} src={api.image(picture.id, 640)} alt={picture.title} />
                    </PictureTile>
                    {picture.liked && <Icon name="thumb-up-filled" className="icon liked-mark" />}
                  </div>
                  <div className="card-info">
                    <h2>
                      <Link to={picture.href}>
                        <span className="rank-num number">{index + 1}.</span> {picture.title}
                      </Link>
                    </h2>
                  </div>
                </article>
              ))}
          </div>
        </section>

        <ListEnd list={list}>
          {list.pictures.length === 0 && (
            <p className="list-end body-md notice-enter">还没有图片上榜</p>
          )}
        </ListEnd>
      </div>
    </AppShell>
  );
}

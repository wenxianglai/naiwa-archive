import type { CSSProperties, MouseEvent as ReactMouseEvent } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { openedPictureFromHash } from '../components/PictureDetailModal';
import { codeOf, findPicture, listTags, searchPictures, type PictureItem } from '../data/pictures';
import { useVisitor } from '../data/visitor';

// 点中的图片和点的地方。x 和 y 是图片宽和高的百分比
interface PickedCard {
  readonly id: number;
  readonly x: number;
  readonly y: number;
}

// 图片上面的一行字：搜索的结果，或者网址里的编号没有对应的图片
function describeStatus(hash: string, q: string, pictures: PictureItem[], word: string): string {
  if (hash.startsWith('#NW-') && !openedPictureFromHash(hash)) {
    return `没有找到 ${hash.slice(1)}，看看其他奶蛙吧`;
  }
  if (!q) return '';
  if (pictures.length === 0) return `没有找到“${q}”`;
  const found = `找到 ${pictures.length} 只奶蛙`;
  return word === q ? `“${q}” ${found}` : `没有找到“${q}”，改搜“${word}”，${found}`;
}

export function ExplorePage() {
  useVisitor();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const lastCardRef = useRef<HTMLButtonElement | null>(null);

  const rawQuery = searchParams.get('q') ?? '';
  const [picked, setPicked] = useState<PickedCard | null>(null);
  const pickedRef = useRef(picked);
  pickedRef.current = picked;

  // 收起图片上的按钮，焦点回到点过的图片
  const putAway = useCallback(() => {
    lastCardRef.current?.focus({ preventScroll: true });
    setPicked(null);
  }, []);

  useEffect(() => {
    document.title = '奶蛙档案馆 — 探索';
  }, []);

  useEffect(() => {
    const onOutsideClick = (event: MouseEvent) => {
      if (event.target instanceof Element && !event.target.closest('article, .detail')) {
        setPicked(null);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.key === 'Escape' &&
        pickedRef.current &&
        !(event.target instanceof Element && event.target.closest('.detail'))
      ) {
        putAway();
      }
    };
    // 连点两下总是打开图片。第二下落在刚出现的按钮上，PictureDetailModal 会拦下它，所以由这里来打开
    const onDoubleClickFallback = (event: MouseEvent) => {
      const current = pickedRef.current;
      if (current && event.defaultPrevented && event.target instanceof Element && event.target.closest('.gallery')) {
        const pic = findPicture(current.id);
        if (pic) window.location.hash = pic.href;
      }
    };

    window.addEventListener('click', onOutsideClick);
    window.addEventListener('keydown', onKeyDown);
    document.addEventListener('click', onDoubleClickFallback, true);
    return () => {
      window.removeEventListener('click', onOutsideClick);
      window.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('click', onDoubleClickFallback, true);
    };
  }, [putAway]);

  // 关掉图片详情以后，图片上的按钮也收起来
  useEffect(() => {
    if (pickedRef.current && !openedPictureFromHash(location.hash)) {
      putAway();
    }
  }, [location.hash, putAway]);

  function handleSearchChange(value: string) {
    setPicked(null);
    setSearchParams(value ? { q: value } : {}, { replace: true });
  }

  // 点一张图片，在它上面盖一层按钮。颜色从点中的地方散开，用键盘时从正中散开
  function handlePick(id: number, event: ReactMouseEvent<HTMLButtonElement>) {
    // 手机很慢时，按钮还没有盖住图片，第二下就来了。这时也打开图片
    if (id === pickedRef.current?.id) {
      window.location.hash = codeOf(id);
      return;
    }

    lastCardRef.current = event.currentTarget;
    const byKeyboard = event.detail === 0;
    // 按下时图片会缩小一点，所以量它外面的格子
    const tile = event.currentTarget.parentElement?.getBoundingClientRect();
    const x = byKeyboard || !tile ? 50 : ((event.clientX - tile.left) / tile.width) * 100;
    const y = byKeyboard || !tile ? 50 : ((event.clientY - tile.top) / tile.height) * 100;
    setPicked({ id, x, y });

    requestAnimationFrame(() => {
      // 焦点移到“详细”，所以按两下回车就能打开图片
      document.querySelector<HTMLElement>('.action-open')?.focus({ preventScroll: true });
      // 按钮被底部导航挡住时，页面往上滚一点
      const lessMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      document
        .querySelector('.actions')
        ?.scrollIntoView({ block: 'nearest', behavior: lessMotion ? 'auto' : 'smooth' });
    });
  }

  const trimmed = rawQuery.trim();
  const { pictures, word } = searchPictures(trimmed);
  const status = describeStatus(location.hash, trimmed, pictures, word);
  const tags = listTags();

  return (
    <AppShell
      activeNav="explore"
      pageClassName="page-explore"
      searchValue={rawQuery}
      onSearchChange={handleSearchChange}
    >
      <h1 className="unseen">探索奶蛙</h1>

      {/* 一行字和图片放在同一个 div 里，没有字的时候，图片上面才不会空出一截 */}
      <div>
        <div role="status">{status && <p className="search-status title-md">{status}</p>}</div>

        <section className="gallery" aria-label="奶蛙画廊">
          {pictures.map((picture) => {
            const isPicked = picture.id === picked?.id;
            return (
              <article key={picture.id} style={{ '--tint': picture.tint } as CSSProperties}>
                <button
                  className="card"
                  type="button"
                  aria-label={picture.label}
                  onClick={(event) => handlePick(picture.id, event)}
                >
                  <img
                    loading="lazy"
                    src={picture.src}
                    alt={`${picture.title} ${picture.tag}`}
                    width={picture.width}
                    height={picture.height}
                  />
                </button>

                {picture.liked && <Icon name="heart-filled" className="icon liked-mark" />}

                {isPicked && picked && (
                  <div
                    className="actions"
                    role="group"
                    aria-label="图片操作"
                    style={{ '--x': `${picked.x}%`, '--y': `${picked.y}%` } as CSSProperties}
                  >
                    <button
                      className="action action-like label-md number"
                      type="button"
                      aria-label={`点赞，${picture.likes}`}
                      aria-pressed={picture.liked}
                      onClick={picture.toggleLiked}
                    >
                      <Icon name={picture.heart} />
                      {picture.likes}
                    </button>
                    <a className="action action-open label-md" href={picture.href}>
                      <Icon name="info" />
                      详细
                    </a>
                  </div>
                )}
              </article>
            );
          })}
        </section>
      </div>

      {pictures.length === 0 && (
        <section className="nothing" aria-label="其他奶蛙">
          <p className="body-md">换个词试试，或者看看这些：</p>
          {tags.map((tag) => (
            <button
              key={tag.name}
              className="button label-lg"
              type="button"
              onClick={() => handleSearchChange(tag.name)}
            >
              {tag.name}
            </button>
          ))}
          <button className="button label-lg" type="button" onClick={() => handleSearchChange('')}>
            看全部奶蛙
          </button>
        </section>
      )}

      {trimmed === '' && (
        <p className="gallery-end body-md">
          {pictures.length} 只奶蛙都在这里了 <Link to="/ranking">看看谁最受欢迎</Link>
        </p>
      )}
    </AppShell>
  );
}

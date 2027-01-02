import type { CSSProperties, MouseEvent as ReactMouseEvent, ReactNode } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { ListEnd } from '../components/ListEnd';
import { MediaFilter, mediaTypeOf } from '../components/MediaFilter';
import { PictureWall } from '../components/PictureWall';
import { useNames } from '../data/categories';
import { readyPages, useExploreNeighbors } from '../data/exploreNeighbors';
import { allPictures, usePictures, type PictureItem, type ShownPictures, type Source } from '../data/pictures';
import { planSearch } from '../data/search';

interface PickedCard {
  readonly button: HTMLButtonElement;
  readonly close: () => void;
}

interface Tap {
  readonly xPercent: number;
  readonly yPercent: number;
  readonly tint: string;
}

/** 按访客写的 text 找到的图片。word 是实际搜索的词 */
interface FoundPictures extends Source {
  readonly text: string;
  readonly word: string;
}

const MOST_SUGGESTIONS = 12;

/** 图片上面的一行字：搜索的结果 */
function describeResult({ source: { text, word }, total, status }: ShownPictures<FoundPictures>): string {
  if (!text || (total === 0 && status !== 'ready')) return '';
  if (total === 0) return `没有找到“${text}”`;
  const found = `找到 ${total} 只奶蛙`;
  // 换过词时，不知道图片是搜索模型按原话找到的，还是按换过的词找到的，所以两种都说得通
  return word === text ? `“${text}” ${found}` : `和“${text}”有关的，${found}`;
}

/** 图片的平均颜色，暗一些，例如 '71, 69, 63' */
function tintOf(image: HTMLImageElement | null | undefined): string {
  const canvas = document.createElement('canvas');
  canvas.width = 1;
  canvas.height = 1;
  const context = canvas.getContext('2d');
  if (!image?.naturalWidth || !context) return '60, 60, 60'; // 图片还没有载入
  context.imageSmoothingQuality = 'high';
  context.drawImage(image, 0, 0, 1, 1);
  const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
  return [red, green, blue].map((value) => Math.round(value * 0.4)).join(', ');
}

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

interface ExploreCardProps {
  readonly picture: PictureItem;
  readonly image: ReactNode;
  readonly onPick: (card: PickedCard) => void;
  readonly putAway: (restoreFocus?: boolean) => void;
}

function ExploreCard({ picture, image, onPick, putAway }: ExploreCardProps) {
  const [picked, setPicked] = useState<Tap | null>(null);

  function handlePick(event: ReactMouseEvent<HTMLButtonElement>) {
    if (picked) {
      putAway();
      return;
    }

    onPick({ button: event.currentTarget, close: () => setPicked(null) });
    const byKeyboard = event.detail === 0;
    // 按下时图片会缩小一点，所以量它外面的格子
    const tile = event.currentTarget.parentElement;
    const bounds = tile?.getBoundingClientRect();
    const xPercent = byKeyboard || !bounds ? 50 : ((event.clientX - bounds.left) / bounds.width) * 100;
    const yPercent = byKeyboard || !bounds ? 50 : ((event.clientY - bounds.top) / bounds.height) * 100;
    setPicked({ xPercent, yPercent, tint: tintOf(event.currentTarget.querySelector('img')) });

    requestAnimationFrame(() => {
      // 焦点移到“详细”，所以按两下回车就能打开图片
      const actions = tile?.querySelector('.actions');
      actions?.querySelector<HTMLElement>('.action-open')?.focus({ preventScroll: true });
      // 按钮被底部导航挡住时，页面往上滚一点
      const lessMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      actions?.scrollIntoView({ block: 'nearest', behavior: lessMotion ? 'auto' : 'smooth' });
    });
  }

  return (
    <>
      <button
        className="card"
        type="button"
        data-code={picture.code}
        aria-label={picture.label}
        onClick={handlePick}
      >
        {image}
      </button>

      {picked && (
        <div
          className="actions"
          role="group"
          aria-label="图片操作"
          style={{ '--x': `${picked.xPercent}%`, '--y': `${picked.yPercent}%`, '--tint': picked.tint } as CSSProperties}
          onClick={(event) => {
            if (event.target === event.currentTarget) putAway(true);
          }}
        >
          <button
            className="action action-like label-md number"
            type="button"
            aria-label={`点赞，${picture.likeNote ?? picture.likes}`}
            aria-pressed={picture.liked}
            onClick={picture.toggleLiked}
          >
            <Icon name={picture.heart} />
            {picture.likeNote ?? picture.likes}
          </button>
          <Link className="action action-open label-md" to={picture.href}>
            <Icon name="info" />
            详细
          </Link>
        </div>
      )}
    </>
  );
}

export function ExplorePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const rawQuery = searchParams.get('q') ?? '';
  const mediaType = mediaTypeOf(searchParams);

  const pickedRef = useRef<PickedCard | null>(null);
  const putAway = useCallback((restoreFocus = false) => {
    if (restoreFocus) pickedRef.current?.button.focus({ preventScroll: true });
    pickedRef.current?.close();
    pickedRef.current = null;
  }, []);

  const renderCard = useCallback((picture: PictureItem, image: ReactNode) => {
    function handlePick(card: PickedCard) {
      putAway();
      pickedRef.current = card;
    }
    return <ExploreCard picture={picture} image={image} onPick={handlePick} putAway={putAway} />;
  }, [putAway]);

  const [submittedQuery, setSubmittedQuery] = useState<string | undefined>(rawQuery);
  const preview = useSettled(rawQuery.trim());
  const submitted = submittedQuery === rawQuery;
  const text = submitted ? rawQuery.trim() : preview;
  const names = useNames(rawQuery !== '');
  const list = usePictures(
    ...planSearch(text, names, submitted).map(({ search, word }): FoundPictures => ({
      ...allPictures({ ...search, media_type: mediaType }), text, word,
    })),
  );

  useEffect(() => {
    document.title = '奶蛙档案馆 — 探索';
  }, []);

  useEffect(() => {
    const onOutsideClick = (event: MouseEvent) => {
      if (event.target instanceof Element && !event.target.closest('article, dialog')) {
        putAway();
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.key === 'Escape' &&
        pickedRef.current &&
        !(event.target instanceof Element && event.target.closest('dialog'))
      ) {
        putAway(true);
      }
    };
    window.addEventListener('click', onOutsideClick);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('click', onOutsideClick);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [putAway]);

  function handleSearchChange(value: string, submit = false) {
    putAway();
    setSubmittedQuery(submit ? value : undefined);
    if (value === rawQuery) return;
    const next = new URLSearchParams(searchParams);
    if (value) next.set('q', value);
    else next.delete('q');
    setSearchParams(next, { replace: true });
  }

  const neighbors = useExploreNeighbors(
    list.source.text === '' && list.source.mediaType !== 'gif', list.pictures, list.source.first,
  );
  const shown = readyPages(list, neighbors?.ready);
  const isNothing = list.status === 'ready' && list.pictures.length === 0;
  const emptyPreview = !submitted && isNothing && text !== '' && text === rawQuery.trim()
    && planSearch(text, names)[0].search.ask !== undefined;
  const result = emptyPreview ? '没有直接匹配的图片' : describeResult(list);

  return (
    <AppShell
      activeNav="explore"
      pageClassName="page-explore"
      searchValue={rawQuery}
      onSearchChange={handleSearchChange}
    >
      <h1 className="unseen" tabIndex={-1}>探索奶蛙</h1>

      <div>
        <MediaFilter />
        <div role="status">{result && <p className="search-status title-md">{result}</p>}</div>

        <PictureWall list={shown} neighbors={neighbors === null ? null : neighbors?.pairs} label="奶蛙画廊">
          {renderCard}
        </PictureWall>
      </div>

      {isNothing && text !== '' && (
        <section className="nothing" aria-label="其他奶蛙">
          {emptyPreview && (
            <button className="button label-lg" type="button" onClick={() => handleSearchChange(rawQuery, true)}>
              搜索相关图片
            </button>
          )}
          <p className="body-md">换个词试试，或者看看这些：</p>
          {names.tags.slice(0, MOST_SUGGESTIONS).map(({ name }) => (
            <button key={name} className="button label-lg" type="button" onClick={() => handleSearchChange(name, true)}>
              {name}
            </button>
          ))}
          <button className="button label-lg" type="button" onClick={() => handleSearchChange('')}>
            {mediaType ? '清除搜索词' : '看全部奶蛙'}
          </button>
        </section>
      )}

      {shown !== list ? (
        <p className="list-end body-md" role="status">正在整理图片，准备好后会自动显示…</p>
      ) : (
        <ListEnd list={list}>
          {text === '' && isNothing && (
            <p className="gallery-end body-md">{mediaType ? '没有这个格式的图片' : '档案馆里还没有图片'}</p>
          )}
        </ListEnd>
      )}
    </AppShell>
  );
}

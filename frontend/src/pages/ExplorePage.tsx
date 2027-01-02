import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { ListEnd } from '../components/ListEnd';
import { PictureWall } from '../components/PictureWall';
import { SearchResults } from '../components/SearchResults';
import { useNames } from '../data/categories';
import { readyPages, useExploreNeighbors } from '../data/exploreNeighbors';
import { allPictures, usePictures, type ShownPictures, type Source } from '../data/pictures';
import { planSearch } from '../data/search';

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

/** 停下来四分之一秒以后的文字。不然每打一个字，就要问一次接口 */
function useSettled(text: string): string {
  const [settled, setSettled] = useState(text);
  useEffect(() => {
    // 清空后马上再输入，也不能在等待期间又显示上一次的结果。
    if (!text) {
      setSettled('');
      return;
    }
    const timer = window.setTimeout(() => setSettled(text), 250);
    return () => window.clearTimeout(timer);
  }, [text]);
  return text === '' ? '' : settled;
}

export function ExplorePage() {
  const [searchParams, setSearchParams] = useSearchParams();

  const rawQuery = searchParams.get('q') ?? '';

  const [submittedQuery, setSubmittedQuery] = useState<string | undefined>(rawQuery);
  const preview = useSettled(rawQuery.trim());
  const submitted = submittedQuery === rawQuery;
  const text = submitted ? rawQuery.trim() : preview;
  const names = useNames(rawQuery !== '');
  const requested = usePictures(
    ...planSearch(text, names, submitted).map(({ search, word }): FoundPictures => ({ ...allPictures(search), text, word })),
  );

  // usePictures 等待新查询时会保留旧图片。上次没找到时也留下原来的提示，避免中间闪过占位图。
  const [emptyKey, setEmptyKey] = useState<string>();
  useEffect(() => {
    if (requested.status !== 'loading') {
      setEmptyKey(requested.status === 'ready' && requested.total === 0 ? requested.source.key : undefined);
    }
  }, [requested.status, requested.total, requested.source.key]);
  const list = requested.status === 'loading' && requested.source.key === emptyKey && requested.total === 0
    ? { ...requested, status: 'ready' as const }
    : requested;

  useEffect(() => {
    document.title = '奶蛙档案馆 — 探索';
  }, []);

  function handleSearchChange(value: string, submit = false) {
    setSubmittedQuery(submit ? value : undefined);
    if (value === rawQuery) return;
    setSearchParams(value ? { q: value } : {}, { replace: true });
  }

  const headingRef = useRef<HTMLHeadingElement>(null);

  const searching = text !== '' && text === rawQuery.trim() && requested.waitingForFirstPage;
  const emptyPreview = !submitted && text !== '' && requested.status === 'ready' && requested.total === 0;
  const result = searching ? `正在搜索“${text}”…` : emptyPreview ? '没有直接匹配的图片' : describeResult(list);
  const neighbors = useExploreNeighbors(list.source.text === '', list.pictures, list.source.first);
  const shown = readyPages(list, neighbors?.ready);
  const isNothing = list.status === 'ready' && list.pictures.length === 0;

  return (
    <AppShell
      activeNav="explore"
      pageClassName="page-explore"
      searchValue={rawQuery}
      onSearchChange={handleSearchChange}
      onBackToTop={() => headingRef.current?.focus({ preventScroll: true })}
    >
      <h1 className="unseen" tabIndex={-1} ref={headingRef}>探索奶蛙</h1>

      <SearchResults
        query={requested.status === 'ready' ? requested.source.key : null}
        pictures={list.pictures}
        total={list.total}
      >
        {/* 一行字和图片放在同一个 div 里，没有字的时候，图片上面才不会空出一截 */}
        <div>
          <div role="status">
            {result && (
              <p className="search-status title-md">
                {isNothing && !searching ? <span className="notice-text">{result}</span> : result}
                {searching && <span className="loading-mark" aria-hidden="true" />}
              </p>
            )}
          </div>

          <PictureWall list={shown} neighbors={neighbors === null ? null : neighbors?.pairs} resetKey={rawQuery} label="奶蛙画廊" />
        </div>

        {isNothing && list.source.text !== '' && !(submitted && searching) && (
          <section className="nothing" aria-label="其他奶蛙">
            {emptyPreview && rawQuery.trim() === text && !/^\d+$/.test(text) && (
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
              看全部奶蛙
            </button>
          </section>
        )}

        {shown !== list ? (
          <p className="list-end body-md" role="status">正在整理图片，准备好后会自动显示…</p>
        ) : (
          <ListEnd list={requested} waitingInHeading={searching}>
            {list.source.text === '' && isNothing && (
              <p className="gallery-end body-md notice-enter">档案馆里还没有图片</p>
            )}
          </ListEnd>
        )}
      </SearchResults>
    </AppShell>
  );
}

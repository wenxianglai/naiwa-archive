// 审核：一张一张地看 inbox/ 里的图片，写好名称、合集和标签后通过，或者退回。也在这里收新图片。
import { memo, useEffect, useLayoutEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { ReadyImage } from '../components/ReadyImage';
import type { Entry, EntryState } from '../data/api';
import { imageOf, waitingImageOf, waitingThumbnailOf } from '../data/api';
import { chooseFiles } from '../data/files';
import {
  batchEntries,
  clearSearch,
  desk,
  entriesIn,
  filterBy,
  entryWith,
  movePage,
  openDesk,
  openEntry,
  PAGE_SIZE,
  queuePage,
  rejectTwin,
  reviewGuard,
  scrollToRow,
  searchFor,
  switchTab,
  takeFiles,
  useReviewRefresh,
  walk,
} from '../features/review/desk';
import { useSuggestions } from '../features/review/useSuggestions';
import { DraftButton } from '../features/backup/DraftDialog';
import { DownloadDialog } from '../features/review/DownloadDialog';
import { ReviewFilters, useReviewOptions } from '../features/review/ReviewFilters';
import { Groups } from '../features/review/Groups';
import { doubtAbout, numberedSize, remarkOn, reviewName, useEntryLabels } from '../features/review/opinion';
import { ReviewForm } from '../features/review/ReviewForm';
import { useInboxScan } from '../features/review/useInboxScan';
import { codeOf, count, sizeOf, weightOf } from '../format';
import { useArrowKeys, useDrop, useTitle } from '../hooks';
import flag from '../images/flag.webp';

const TABS: readonly (readonly [EntryState, string])[] = [
  ['waiting', '待审核'],
  ['accepted', '已通过'],
  ['rejected', '已退回'],
];

const pickFiles = async () => takeFiles(await chooseFiles({ archive: true }));
const pickFolder = async () => takeFiles(await chooseFiles({ folder: true }));

export function ReviewPage() {
  const { digest } = useParams();
  const { state } = useLocation();
  useTitle('审核');
  return <PageData read={() => openDesk(digest, state?.review)}>{() => <ReviewDesk />}</PageData>;
}

function ReviewDesk() {
  const queue = useReviewRefresh();
  const state = queue.state;
  const { tab, query, list, shown, images, filters, entries, accepting } = state;
  const visible = batchEntries(state).length;
  const { rows, start, total } = queuePage();
  const { group } = state;
  const pending = useMemo(() => entries.filter((entry) =>
    entry.state === 'waiting' && !accepting.has(entry.digest)), [entries, accepting]);
  const options = useReviewOptions(pending);
  useInboxScan(state.analysis === 'light' && tab === 'waiting' && pending.some((entry) => entry.media_type !== 'gif'));
  const [isDownloadOpen, setDownloadOpen] = useState(false);
  const navigate = useNavigate();
  useArrowKeys(walk);
  useDrop(takeFiles);
  useSuggestions(queue);

  useEffect(() => {
    navigate(shown ? `/review/${shown.digest}` : '/review', {
      replace: true, state: { review: { tab, group, filters, query } },
    });
  }, [shown, tab, group, filters, query]);
  useLayoutEffect(scrollToRow, []); // 队列刚画出来

  return (
    <main className="page page-review" data-drop="松手，放进待审核">
      <div className="tools">
        <div className="tabs" role="tablist" aria-label="审核">
          {TABS.map(([name, text]) => (
            <button
              key={name}
              type="button"
              role="tab"
              data-tab={name}
              aria-selected={name === tab}
              onClick={() => switchTab(name)}
            >
              {text}
              <span className="badge">{count(entriesIn(name).length)}</span>
            </button>
          ))}
        </div>
        <label className="search">
          <Icon name="search" />
          <input
            id="search"
            type="search"
            placeholder="搜索名称、文件名、标签"
            aria-label="搜索图片"
            value={query}
            onChange={(event) => searchFor(event.target.value)}
          />
        </label>
        <div className="intake-buttons">
          <PressButton className="button button-quiet button-small" onPress={pickFiles}>
            选图片
          </PressButton>
          <PressButton className="button button-quiet button-small" onPress={pickFolder}>
            选文件夹
          </PressButton>
          <button
            className="button button-quiet button-small"
            type="button"
            aria-haspopup="dialog"
            onClick={() => setDownloadOpen(true)}
          >
            爬虫
          </button>
          <Link className="button button-quiet button-small" to="/review/batch" state={{ digest: shown?.digest }}>
            批量加标签
          </Link>
          <DraftButton />
        </div>
      </div>

      {isDownloadOpen && <DownloadDialog onClosed={() => setDownloadOpen(false)} />}
      {tab === 'waiting' && pending.length > 0 && (
        <ReviewFilters options={options} visible={visible} value={filters} change={filterBy} />
      )}
      {tab === 'waiting' && <Groups />}
      {state.pinned && <p className="muted">当前图片已不符合筛选，切图后移出本组。</p>}

      {list.length === 0 ? (
        <Empty />
      ) : (
        <div className="desk" id="desk">
          <div className="queue-column">
            <div className="queue" id="queue" key={start} role="group" aria-label="审核队列">
              {rows.map((entry) => (
                <QueueRow key={entry.digest} entry={entry} isOpen={entry.digest === shown?.digest} />
              ))}
            </div>
            {total > PAGE_SIZE && (
              <nav className="queue-pager" aria-label="审核队列翻页">
                <button type="button" className="button button-quiet button-small" disabled={start === 0}
                  onClick={() => movePage(-1)}>上一页</button>
                <span aria-live="polite">第 {count(start / PAGE_SIZE + 1)} / {count(Math.ceil(total / PAGE_SIZE))} 页</span>
                <button type="button" className="button button-quiet button-small" disabled={start + rows.length >= total}
                  onClick={() => movePage(1)}>下一页</button>
              </nav>
            )}
          </div>
          {shown && (
            <>
              <Stage entry={shown} images={images} />
              <section aria-label="审核信息">
                <ReviewForm entry={shown} choices={options.choices} />
              </section>
            </>
          )}
        </div>
      )}
    </main>
  );
}

// 只重新画当前页里变了的行
const QueueRow = memo(function QueueRow({ entry, isOpen }: { entry: Entry; isOpen: boolean }) {
  const { name, series, tag } = useEntryLabels(entry);
  const fileInfo = entry.state === 'waiting' ? numberedSize(entry) : null;
  const title = entry.state === 'accepted' ? entry.title : name;
  const fallback = fileInfo ? reviewName(entry.name) : entry.name;
  const note = remarkOn(entry) || [series, tag.join('、')].filter(Boolean).join(' · ');
  return (
    <button
      className="row-button q"
      type="button"
      data-id={entry.digest}
      data-checked={entry.state === 'waiting' && !!entry.restore_issues}
      data-warning={entry.state === 'waiting' && !!doubtAbout(entry)}
      aria-pressed={isOpen}
      onClick={() => openEntry(entry)}
    >
      <img key={entry.name} src={waitingThumbnailOf(entry)} alt="" width="56" height="56" loading="lazy" />
      <span>
        <b>{entry.media_type === 'gif' && <span className="gif-badge">GIF</span>}{title ?? fallback}</b>
        {fileInfo && <small className="file-info">{fileInfo}</small>}
        {(note || !fileInfo) && <small>{note || weightOf(entry.bytes)}</small>}
      </span>
    </button>
  );
});

/** 大图。有一张很像的时，两张并排。它在馆里，或者也在队列里 */
function Stage({ entry, images: [image, otherImage] }: { entry: Entry; images: readonly HTMLImageElement[] }) {
  const { accepting } = desk.use();
  return (
    <div className="stage">
      <figure id="picture">
        <ReadyImage key={entry.name} mediaInfo={entry} image={image} href={waitingImageOf(entry.digest)} />
        {otherImage && (
          <figcaption>
            <b>等审核的这张</b>
            <span>
              {entry.name}
              {entry.twin && `，${sizeOf(image)}`}
            </span>
          </figcaption>
        )}
      </figure>
      {entry.similar && (
        <figure id="similar">
          <ReadyImage image={otherImage} href={imageOf(entry.similar, 'original')} aria-label="看馆里那张的原图" />
          <figcaption>
            <b>{codeOf(entry.similar)}</b>
          </figcaption>
        </figure>
      )}
      {entry.twin && (
        <figure id="twin">
          <ReadyImage image={otherImage} href={waitingImageOf(entry.twin)} aria-label="看另一张的原图" />
          <figcaption>
            <b>队列里的另一张</b>
            <span>
              {entryWith(entry.twin)?.name}，{sizeOf(otherImage)}
            </span>
            {accepting.has(entry.twin) ? (
              <span>正在通过</span>
            ) : (
              <PressButton className="text-button" id="reject-twin"
                canPress={reviewGuard(entry, { twin: entry.twin })} onPress={rejectTwin}>
                退回这张
              </PressButton>
            )}
          </figcaption>
        </figure>
      )}
    </div>
  );
}

function Empty() {
  const { tab, folder } = desk.use();
  const isSearching = entriesIn(tab).length > 0; // 有图片，只是没有找到
  const [title, text] = isSearching
    ? ['没有找到图片', '换一个词或重置筛选再试。']
    : {
        waiting: ['都审核完了', `选几张图片或一个文件夹，也可以直接拖进来。放进 ${folder} 的图片也会出现在这里。`],
        accepted: ['还没有通过的图片', '通过的图片会马上在网站上展示。'],
        rejected: ['还没有退回的图片', '退回的图片不会删除，可以重新审核。'],
      }[tab];

  return (
    <section className="empty" id="empty">
      <img src={flag} alt="" />
      <h2 className="title-large" id="empty-title" tabIndex={-1}>
        {title}
      </h2>
      <p id="empty-text">{text}</p>
      {!isSearching && tab === 'waiting' && (
        <div className="button-pair" id="empty-intake">
          <PressButton className="button button-quiet" onPress={pickFiles}>
            选图片
          </PressButton>
          <PressButton className="button" onPress={pickFolder}>
            选文件夹
          </PressButton>
        </div>
      )}
      {isSearching && (
        <button className="button" type="button" id="clear-search" onClick={clearSearch}>
          清除搜索和筛选
        </button>
      )}
    </section>
  );
}

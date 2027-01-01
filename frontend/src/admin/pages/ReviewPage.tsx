// 审核：一张一张地看 inbox/ 里的图片，写好名称、合集和标签后通过，或者退回。也在这里收新图片。
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { Dialog, CloseButton } from '../components/Dialog';
import { QueueSteps } from '../features/review/QueueControls';
import { PageData } from '../components/PageData';
import { ReviewFocusSkeleton } from '../components/PageSkeleton';
import { LoadingStatus } from '../../components/Skeleton';
import { PressButton } from '../components/PressButton';
import { ReadyImage } from '../components/ReadyImage';
import type { Entry, EntryState } from '../data/api';
import { imageOf, restoredImageOf, waitingImageOf } from '../data/api';
import { chooseFiles } from '../data/files';
import {
  cancelHistory,
  batchEntries,
  clearSearch,
  desk,
  entryWith,
  filterBy,
  movePage,
  openDesk,
  openEntry,
  PAGE_SIZE,
  queuePage,
  rejectTwin,
  reviewGuard,
  scrollToRow,
  searchFor,
  type StageImages,
  switchTab,
  tabCount,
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
import { codeOf, count, restoreAction, sizeOf, weightOf } from '../format';
import { useDrop, useTitle } from '../hooks';
import flag from '../images/flag.webp';
import { useCollectionMotion } from '../useCollectionMotion';

const TABS: readonly (readonly [EntryState, string])[] = [
  ['waiting', '待审核'],
  ['accepted', '已通过'],
  ['rejected', '已退回'],
];

const pickFiles = async () => takeFiles(await chooseFiles());
const pickFolder = async () => takeFiles(await chooseFiles({ folder: true }));

export function ReviewPage() {
  const { digest } = useParams();
  const { state } = useLocation();
  useTitle('图片审核');
  return <PageData read={() => openDesk(digest, state?.review)} skeleton="review">{() => <ReviewDesk />}</PageData>;
}

function ReviewDesk() {
  const queue = useReviewRefresh();
  const state = queue.state;
  const { tab, query, list, shown, images, filters, entries, accepting, loadingPage, pageProblem, history } = state;
  const visible = batchEntries(state).length;
  const { rows, start, total } = queuePage();
  const { group } = state;
  const pending = useMemo(() => entries.filter((entry) =>
    entry.state === 'waiting' && !accepting.has(entry.digest)), [entries, accepting]);
  const options = useReviewOptions(pending);
  useInboxScan(state.analysis === 'light' && tab === 'waiting' && pending.length > 0);
  useSuggestions(queue);
  const queueRef = useCollectionMotion('.queue > .q', `${tab}/${group}/${start}`);
  const [isDownloadOpen, setDownloadOpen] = useState(false);
  const navigate = useNavigate();
  const digest = shown?.digest;
  const intake = useRef<HTMLDialogElement>(null);
  const [adding, setAdding] = useState(false);
  useDrop((selection) => {
    intake.current?.close();
    return takeFiles(selection);
  });
  useEffect(() => cancelHistory, []);

  useEffect(() => {
    navigate(digest ? `/review/${digest}` : '/review', {
      replace: true, state: { review: { tab, group, filters, query } },
    });
  }, [digest, tab, group, filters, query]);
  useLayoutEffect(scrollToRow, [loadingPage, start, digest]);

  return (
    <main className="page page-review" data-drop="松手，放进待审核" ref={queueRef}>
      <div className="tools">
        <h1 className="title-large">图片审核</h1>
        <div className="tabs" role="tablist" aria-label="图片审核">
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
              <span className="badge">{count(tabCount(name))}</span>
            </button>
          ))}
        </div>
        <div className="intake-buttons">
          <Link className="button button-quiet button-small" to="/tags" state={{ digest: shown?.digest }}>
            批量加标签
          </Link>
          <DraftButton />
          <button className="button button-small" type="button" aria-haspopup="dialog" onClick={() => setAdding(true)}>
            添加图片
          </button>
        </div>
      </div>

      {adding && (
        <Dialog ref={intake} className="dialog intake-dialog" aria-label="添加图片" onClosed={() => setAdding(false)}>
          <div className="dialog-head"><h2>添加图片</h2><CloseButton /></div>
          <div className="dialog-body">
            <p>把图片拖到这里</p>
            <PressButton className="button button-quiet button-small" data-close onPress={pickFiles}>
              选图片
            </PressButton>
            <PressButton className="button button-quiet button-small" data-close onPress={pickFolder}>
              选文件夹
            </PressButton>
            <button
              className="button button-quiet button-small"
              type="button"
              aria-haspopup="dialog"
              data-close onClick={() => setDownloadOpen(true)}
            >
              爬虫
            </button>
          </div>
        </Dialog>
      )}
      {isDownloadOpen && <DownloadDialog onClosed={() => setDownloadOpen(false)} />}
      <div className="desk" id="desk" aria-busy={loadingPage}>
        <div className="queue-column">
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
          {tab === 'waiting' && pending.length > 0 && (
            <details>
              <summary>筛选与排序 · {count(visible)} 张</summary>
              <ReviewFilters options={options} visible={visible} value={filters} change={filterBy} />
            </details>
          )}
          {tab === 'waiting' && <Groups />}
          {state.pinned && <p className="muted">当前图片已不符合筛选，切图后移出本组。</p>}
          {!pageProblem && list.length > 0 && (
            <>
              <div className="queue" id="queue" key={start} role="group" aria-label="审核队列" inert={loadingPage}>
                {rows.map((entry) => (
                  <QueueRow key={entry.digest} entry={entry} isOpen={entry.digest === shown?.digest} />
                ))}
              </div>
              {total > PAGE_SIZE && (
                <nav className="queue-pager" aria-label="审核队列翻页">
                  <button type="button" className="button button-quiet button-small" disabled={!start || loadingPage}
                    onClick={() => movePage(-1)}>上一页</button>
                  <span className="number" aria-live="polite">
                    {loadingPage ? '正在加载…' : `第 ${count(Math.floor(start / PAGE_SIZE) + 1)} / ${count(Math.ceil(total / PAGE_SIZE))} 页`}
                  </span>
                  <button type="button" className="button button-quiet button-small" disabled={start + rows.length >= total || loadingPage}
                    onClick={() => movePage(1)}>下一页</button>
                </nav>
              )}
            </>
          )}
        </div>
        {loadingPage && (!history || !list.length || shown?.state !== 'accepted') ? (
          <>
            <LoadingStatus>正在读取已通过的图片…</LoadingStatus>
            <div className="skeleton" aria-hidden="true"><ReviewFocusSkeleton /></div>
          </>
        ) : pageProblem ? (
          <section className="empty" role="alert">
            <p>{pageProblem.message}</p>
            <button className="button button-small" type="button" onClick={pageProblem.retry}>重试</button>
          </section>
        ) : list.length === 0 ? (
          <Empty />
        ) : (
          shown && images && (
            <section className="review-focus" aria-label="审核信息">
              <div className="review-stage">
                <Stage entry={shown} images={images} />
                <QueueSteps index={start + rows.findIndex((row) => row.digest === digest)} total={total} move={walk} disabled={loadingPage} />
              </div>
              <ReviewForm entry={shown} choices={options.choices} />
            </section>
          )
        )}
      </div>
    </main>
  );
}

// 队列里可能有几百张，只重新画变了的
const QueueRow = memo(function QueueRow({ entry, isOpen }: { entry: Entry; isOpen: boolean }) {
  const { name, series, tag } = useEntryLabels(entry);
  const fileInfo = entry.state === 'waiting' ? numberedSize(entry) : null;
  const title = entry.state === 'accepted' ? entry.title : name;
  const fallback = fileInfo ? reviewName(entry.name) : entry.name;
  const remark = remarkOn(entry);
  const note = remark || [series, tag.join('、')].filter(Boolean).join(' · ');
  return (
    <button
      className="q queue-tile"
      title={[title ?? fallback, fileInfo, note].filter(Boolean).join(' · ')}
      type="button"
      data-id={entry.digest}
      data-checked={entry.state === 'waiting' && !!entry.restore_issues}
      data-warning={entry.state === 'waiting' && !!doubtAbout(entry)}
      aria-pressed={isOpen}
      onClick={() => openEntry(entry)}
    >
      <img src={waitingImageOf(entry.digest)} alt="" width="56" height="56" loading="lazy" />
      {entry.state === 'waiting' && remark && <i><Icon name="info" /></i>}
      <span>
        <b>{title ?? fallback}</b>
        {fileInfo && <small className="file-info">{fileInfo}</small>}
        {(note || !fileInfo) && <small>{note || weightOf(entry.bytes)}</small>}
      </span>
    </button>
  );
});

function Stage({ entry, images }: { entry: Entry; images: StageImages }) {
  const { accepting } = desk.use();
  const restoredPair =
    entry.state === 'waiting' && entry.restored && images.restored
      ? { digest: entry.restored, image: images.restored }
      : null;
  const action = entry.restore_issues?.length ? restoreAction(entry.restore_issues) : '';
  const originalFigure = (
    <figure id="picture">
      <ReadyImage
        image={images.original}
        href={waitingImageOf(entry.digest)}
        aria-label={restoredPair ? '放大查看原图' : '看原图'}
        title={restoredPair ? '放大查看' : '看原图'}
      />
      {(restoredPair || images.other) && (
        <figcaption>
          <b>{restoredPair ? '原图' : '等审核的这张'}</b>
          <span>
            {entry.name}
            {(restoredPair || entry.twin) && `，${sizeOf(images.original)}`}
          </span>
        </figcaption>
      )}
    </figure>
  );
  const restoredFigure = restoredPair && (
    <figure id="restored">
      <ReadyImage
        image={restoredPair.image}
        href={restoredImageOf(entry.digest, restoredPair.digest)}
        aria-label="放大查看修复后"
        title="放大查看"
      />
      <figcaption>
        <b>{action ? `修复后 · ${action}` : '修复后'}</b>
        <span>{sizeOf(restoredPair.image)}</span>
      </figcaption>
    </figure>
  );
  return (
    <div className={restoredPair ? 'stage stage-compare' : 'stage'}>
      {restoredPair ? (
        <div className="stage-restore">
          {originalFigure}
          {restoredFigure}
        </div>
      ) : (
        originalFigure
      )}
      {entry.similar && images.other && (
        <figure id="similar">
          <ReadyImage image={images.other} href={imageOf(entry.similar, 'original')} aria-label="看馆里那张的原图" />
          <figcaption>
            <b>{codeOf(entry.similar)}</b>
          </figcaption>
        </figure>
      )}
      {entry.twin && images.other && (
        <figure id="twin">
          <ReadyImage image={images.other} href={waitingImageOf(entry.twin)} aria-label="看另一张的原图" />
          <figcaption>
            <b>队列里的另一张</b>
            <span>
              {entryWith(entry.twin)?.name}，{sizeOf(images.other)}
            </span>
            {accepting.has(entry.twin) ? (
              <span className="loading-label" role="status">
                <span className="loading-mark" aria-hidden="true" />
                正在通过
              </span>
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
  const isSearching = tabCount(tab) > 0; // 有图片，只是没有找到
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
        <span className="notice-text" key={title}>{title}</span>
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

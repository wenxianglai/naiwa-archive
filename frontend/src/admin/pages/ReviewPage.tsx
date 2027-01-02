// 审核：一张一张地看 inbox/ 里的图片，写好名称、合集和标签后通过，或者退回。也在这里收新图片。
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, KeyboardEvent, PointerEvent } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { Dialog, DialogHeader, DialogOption } from '../components/Dialog';
import { NavIcon } from '../components/NavIcon';
import { QueueSteps } from '../features/review/QueueControls';
import { PageData } from '../components/PageData';
import { ReviewFocusSkeleton } from '../components/PageSkeleton';
import { LoadingStatus } from '../../components/Skeleton';
import { PressButton } from '../components/PressButton';
import { ReviewStage } from '../features/review/ReviewStage';
import type { Entry, EntryState } from '../data/api';
import { waitingImageOf } from '../data/api';
import { chooseFiles } from '../data/files';
import {
  cancelHistory,
  batchEntries,
  clearSearch,
  desk,
  extendAccepted,
  useReviewRefresh,
  openDesk,
  openEntry,
  scrollToRow,
  searchFor,
  switchTab,
  tabCount,
  takeFiles,
  walk,
} from '../features/review/desk';
import { DraftButton } from '../features/backup/DraftDialog';
import { DownloadDialog } from '../features/review/DownloadDialog';
import { useReviewOptions } from '../features/review/ReviewFilters';
import { Groups } from '../features/review/Groups';
import { RestoreBatch, useRestoreJob } from '../features/review/RestoreBatch';
import { numberedSize, remarkOn, reviewName, useEntryLabels } from '../features/review/opinion';
import { useInboxScan } from '../features/review/useInboxScan';
import { useSuggestions } from '../features/review/useSuggestions';
import { canRestore } from '../data/status';
import { observeThumbnail } from '../features/review/thumbnail';
import { rememberQueuePosition } from '../features/review/queuePosition';
import { ReviewForm, ReviewRestore } from '../features/review/ReviewForm';
import { count, weightOf } from '../format';
import { useDrop, useTitle } from '../hooks';
import flag from '../images/flag.webp';
import { useCollectionMotion } from '../useCollectionMotion';

const TABS: readonly (readonly [EntryState, string])[] = [
  ['waiting', '待审核'],
  ['accepted', '已通过'],
  ['rejected', '已退回'],
];

const MIN_QUEUE_WIDTH = 208;
const MIN_PREVIEW_WIDTH = 320;
const DIVIDER_WIDTH = 24;
const RESIZE_STEP = 24;

const pickFiles = async () => takeFiles(await chooseFiles());
const pickFolder = async () => takeFiles(await chooseFiles({ folder: true }));

export function ReviewPage() {
  const { digest } = useParams();
  const { state } = useLocation();
  useTitle('图片审核');
  return <PageData read={() => openDesk(digest, state?.review)} skeleton="review">{() => <ReviewDesk />}</PageData>;
}

function ReviewDesk() {
  const queueState = useReviewRefresh();
  useSuggestions(queueState);
  const restoreEnabled = canRestore.use();
  const { tab, group, query, filters, list, shown, images, entries, accepting,
    loadingPage, pageProblem, history, loadingMore, moreProblem } = desk.use();
  const total = history?.total ?? list.length;
  const pending = useMemo(() => entries.filter((entry) =>
    entry.state === 'waiting' && !accepting.has(entry.digest)), [entries, accepting]);
  const options = useReviewOptions(pending);
  useInboxScan(queueState.state.analysis === 'light' && tab === 'waiting' && pending.length > 0);
  const pageRef = useCollectionMotion('.queue > .q', `${tab}/${group}`);
  const toolsRef = useRef<HTMLDivElement>(null);
  const queueOptionsRef = useRef<HTMLDivElement>(null);
  const queueRef = useRef<HTMLDivElement>(null);
  const hasQueue = !pageProblem && list.length > 0;
  const [showBackTop, setShowBackTop] = useState(false);
  const [isDownloadOpen, setDownloadOpen] = useState(false);
  const deskRef = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    x: number; width: number; next: number; frame: number; restore: () => void;
  } | null>(null);
  const [deskWidth, setDeskWidth] = useState(0);
  const [preferredQueueWidth, setPreferredQueueWidth] = useState<number>();
  const maxQueueWidth = Math.max(MIN_QUEUE_WIDTH, Math.min(
    Math.floor(deskWidth * 0.6), deskWidth - MIN_PREVIEW_WIDTH - DIVIDER_WIDTH,
  ));
  const defaultQueueWidth = deskWidth <= 1116 ? 232 : 272;
  const queueWidth = Math.min(preferredQueueWidth ?? defaultQueueWidth, maxQueueWidth);
  const navigate = useNavigate();
  const digest = shown?.digest;
  const intake = useRef<HTMLDialogElement>(null);
  const [adding, setAdding] = useState(false);
  const restoreDialog = useRef<HTMLDialogElement>(null);
  const [restoreOpen, setRestoreOpen] = useState(false);
  const batch = useRestoreJob();
  useDrop((selection) => {
    intake.current?.close();
    return takeFiles(selection);
  });
  useEffect(() => cancelHistory, []);

  useLayoutEffect(() => {
    const deskElement = deskRef.current;
    if (!deskElement) return;
    const measure = () => setDeskWidth(deskElement.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(deskElement);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => {
    const queue = queueRef.current;
    if (!hasQueue || !queue) return;
    const measureQueueTop = () => {
      // 以页面起点为准，滚动浏览时队列高度不变。
      const top = Math.ceil(queue.getBoundingClientRect().top + window.scrollY);
      queue.style.setProperty('--queue-top', `${top}px`);
    };
    measureQueueTop();
    const observer = new ResizeObserver(measureQueueTop);
    const header = document.querySelector('.admin-frame > .header');
    for (const element of [header, toolsRef.current, queueOptionsRef.current]) {
      if (element) observer.observe(element, { box: 'border-box' });
    }
    return () => observer.disconnect();
  }, [hasQueue, tab]);

  useLayoutEffect(() => () => {
    if (!drag.current) return;
    cancelAnimationFrame(drag.current.frame);
    deskRef.current?.style.setProperty('--review-queue-width', `${drag.current.width}px`);
    drag.current = null;
  }, [tab, hasQueue]);

  function clampWidth(width: number) {
    return Math.min(maxQueueWidth, Math.max(MIN_QUEUE_WIDTH, width));
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary || drag.current || !queueRef.current) return;
    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = {
      x: event.clientX, width: queueWidth, next: queueWidth, frame: 0,
      restore: rememberQueuePosition(queueRef.current),
    };
  }

  // 每帧只应用最后一次移动，松手时才提交宽度，避免反复渲染审核表单。
  function paintWidth() {
    const active = drag.current;
    if (!active || !deskRef.current) return;
    active.frame = 0;
    deskRef.current.style.setProperty('--review-queue-width', `${active.next}px`);
    active.restore();
  }

  function moveDivider(event: PointerEvent<HTMLDivElement>) {
    const active = drag.current;
    if (!active || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const next = clampWidth(active.width + event.clientX - active.x);
    if (next === active.next) return;
    active.next = next;
    if (!active.frame) active.frame = requestAnimationFrame(paintWidth);
  }

  function finishResize() {
    const active = drag.current;
    if (!active) return;
    if (active.frame) {
      cancelAnimationFrame(active.frame);
      paintWidth();
    }
    drag.current = null;
    if (active.next !== active.width) setPreferredQueueWidth(active.next);
  }

  function resizeWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    if (drag.current || !queueRef.current || !deskRef.current) return;
    let next: number;
    switch (event.key) {
      case 'ArrowLeft': next = clampWidth(queueWidth - RESIZE_STEP); break;
      case 'ArrowRight': next = clampWidth(queueWidth + RESIZE_STEP); break;
      case 'Home': next = MIN_QUEUE_WIDTH; break;
      case 'End': next = maxQueueWidth; break;
      default: return;
    }
    event.preventDefault();
    const restore = rememberQueuePosition(queueRef.current);
    deskRef.current.style.setProperty('--review-queue-width', `${next}px`);
    restore();
    setPreferredQueueWidth(next);
  }

  useEffect(() => {
    navigate(digest ? `/review/${digest}` : '/review', {
      replace: true, state: { review: { tab, group, filters, query } },
    });
  }, [digest, tab, group, filters, query]);
  const rowIndex = list.findIndex((row) => row.digest === digest);
  useLayoutEffect(() => {
    scrollToRow();
    setShowBackTop((queueRef.current?.scrollTop ?? 0) >= 400);
  }, [loadingPage, tab, group, query, digest]);

  useEffect(() => {
    const queue = queueRef.current;
    if (tab !== 'accepted' || !queue || !history || loadingPage || loadingMore || pageProblem || moreProblem) return;
    const observer = new IntersectionObserver((changes) => {
      const visible = changes.find((change) => change.isIntersecting);
      if (visible) void extendAccepted(visible.target === queue.firstElementChild && history.offset > 0 ? -1 : 1);
    }, { root: queue, rootMargin: '64px 0px' });
    if (history.offset > 0 && queue.firstElementChild) observer.observe(queue.firstElementChild);
    if (history.offset + list.length < history.total && queue.lastElementChild) observer.observe(queue.lastElementChild);
    return () => observer.disconnect();
  }, [tab, history, list.length, loadingPage, loadingMore, pageProblem, moreProblem]);

  function backToQueueTop() {
    const queue = queueRef.current;
    if (!queue) return;
    queue.focus({ preventScroll: true });
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    queue.scrollTo({ top: 0, behavior: reduced ? 'instant' : 'smooth' });
  }

  return (
    <main className="page page-review" data-drop="松手，放进待审核" ref={pageRef}>
      <div className="tools" ref={toolsRef}>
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
        <label className="search review-search">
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
        <div className="intake-buttons" role="group" aria-label="图片审核工具">
          <Link className="intake-action" to="/tags" state={{ digest: shown?.digest }}>
            <span className="intake-icon"><NavIcon name="tags" /></span>
            <span>批量加标签</span>
            <Icon name="chevron-right" />
          </Link>
          <DraftButton />
          {tab === 'waiting' && restoreEnabled && (
            <button className="intake-action" type="button" aria-haspopup="dialog" onClick={() => setRestoreOpen(true)}>
              <span className="intake-icon"><Icon name="verified" /></span>
              <span>批量检测与修复</span>
              <Icon name="chevron-right" />
            </button>
          )}
          <button className="intake-action" data-primary type="button" aria-haspopup="dialog" onClick={() => setAdding(true)}>
            <span className="intake-icon"><NavIcon name="submissions" /></span>
            <span>添加图片</span>
            <Icon name="chevron-right" />
          </button>
        </div>
      </div>

      {tab === 'waiting' && restoreEnabled && restoreOpen && (
        <Dialog ref={restoreDialog} className="dialog" aria-label="批量检测与修复" onClosed={() => setRestoreOpen(false)}>
          <DialogHeader icon="review">批量检测与修复</DialogHeader>
          <div className="dialog-body">
            <RestoreBatch {...batch} />
            {!batch.problem && (!batch.job
              ? <p className="muted" role="status">正在读取修复进度…</p>
              : batch.job.state === 'idle' && batchEntries().length === 0
                ? <p className="muted">当前分组没有待检测的图片</p>
                : null)}
          </div>
        </Dialog>
      )}

      {adding && (
        <Dialog ref={intake} className="dialog intake-dialog" aria-label="添加图片" onClosed={() => setAdding(false)}>
          <DialogHeader icon="submissions">添加图片</DialogHeader>
          <div className="dialog-body">
            <p className="muted">把图片拖到这里，或选择添加方式</p>
            <PressButton className="dialog-option" data-close onPress={pickFiles}>
              <DialogOption icon="pictures" label="选图片" description="从电脑或手机中选择一张或多张图片" />
            </PressButton>
            <PressButton className="dialog-option" data-close onPress={pickFolder}>
              <DialogOption icon="series" label="选文件夹" description="一次导入文件夹里的图片" />
            </PressButton>
            <button
              className="dialog-option"
              type="button"
              aria-haspopup="dialog"
              data-close onClick={() => setDownloadOpen(true)}
            >
              <DialogOption icon="site" label="爬虫" description="搜索并预览网上的候选图片" />
              <Icon name="chevron-right" />
            </button>
          </div>
        </Dialog>
      )}
      {isDownloadOpen && <DownloadDialog onClosed={() => setDownloadOpen(false)} />}
      <div className="desk" id="desk" ref={deskRef} aria-busy={loadingPage}
        style={{ '--review-queue-width': `${queueWidth}px`, '--review-divider-width': `${DIVIDER_WIDTH}px` } as CSSProperties}>
        <div className="queue-column" id="review-queue">
          <div id="queue-options" ref={queueOptionsRef}>
            {tab === 'waiting' && <Groups batch={batch} showStatus={!restoreOpen} />}
          </div>
          {hasQueue && (
            <>
              <div className="queue-scroll">
                <div className="queue" id="queue" key={tab} ref={queueRef} role="group"
                  tabIndex={0} aria-label="审核队列" inert={loadingPage}
                  onScroll={(event) => setShowBackTop(event.currentTarget.scrollTop >= 400)}>
                  <QueueRows list={list} digest={digest} />
                </div>
                {showBackTop && (
                  <button type="button" className="queue-back-top" aria-controls="queue" onClick={backToQueueTop}>
                    <Icon name="chevron-down" />跳转上方
                  </button>
                )}
              </div>
              {loadingMore && <LoadingStatus>正在读取已通过的图片…</LoadingStatus>}
              {moreProblem && (
                <div className="muted" role="alert">
                  <p>{moreProblem.message}</p>
                  <button className="button button-small" type="button" onClick={moreProblem.retry}>重试</button>
                </div>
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
            <>
              <div
                className="review-divider"
                role="separator"
                tabIndex={0}
                aria-orientation="vertical"
                aria-label="调整审核队列宽度"
                aria-controls="review-queue"
                aria-valuemin={MIN_QUEUE_WIDTH}
                aria-valuemax={maxQueueWidth}
                aria-valuenow={queueWidth}
                aria-valuetext={`${queueWidth} 像素`}
                onPointerDown={startResize}
                onPointerMove={moveDivider}
                onLostPointerCapture={finishResize}
                onKeyDown={resizeWithKeyboard}
              />
              <section
                className="review-focus"
                id="review-panel"
                aria-label="审核信息"
              >
                <div className="review-stage">
                  <ReviewStage entry={shown} images={images} restoreControl={<ReviewRestore entry={shown} />} />
                  <QueueSteps index={(history?.offset ?? 0) + rowIndex} total={total} move={walk} disabled={loadingPage || loadingMore} />
                </div>
                <ReviewForm entry={shown} choices={options.choices} />
              </section>
            </>
          )
        )}
      </div>
    </main>
  );
}

// 拖动分隔条和编辑表单时不重新遍历整条队列。
const QueueRows = memo(function QueueRows({ list, digest }: { list: readonly Entry[]; digest?: string }) {
  return list.map((entry) => (
    <QueueRow key={entry.digest} entry={entry} isOpen={entry.digest === digest} />
  ));
});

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
      aria-pressed={isOpen}
      onClick={() => openEntry(entry)}
    >
      <img
        ref={observeThumbnail} data-src={waitingImageOf(entry.digest)}
        alt="" width="148" height="148" decoding="async"
      />
      <span>
        <b>{title ?? fallback}</b>
        {fileInfo && <small className="file-info">{fileInfo}</small>}
        {(note || !fileInfo) && <small>{note || weightOf(entry.bytes)}</small>}
      </span>
    </button>
  );
});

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

import { useEffect, useEffectEvent, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { Bone, LoadingStatus } from '../../components/Skeleton';
import { Icon } from '../../components/Icon';
import { PageData } from '../components/PageData';
import { NavIcon } from '../components/NavIcon';
import { SkeletonTabs } from '../components/PageSkeleton';
import { PressButton } from '../components/PressButton';
import { useConfirmation } from '../components/useConfirmation';
import { api, imageOf, request } from '../data/api';
import { duplicates, PAGE_SIZE, type Job, type Pair, type ScanMode, type Selection } from '../data/duplicates';
import { pendingDuplicates } from '../data/status';
import { Compare, History, ManualPicker } from '../features/duplicates/Review';
import { MergeDialog, UndoDialog } from '../features/duplicates/MergeDialog';
import { observeThumbnail } from '../features/review/thumbnail';
import { QueueDropdown } from '../features/review/QueueDropdown';
import { count, nameOf } from '../format';
import { useTitle } from '../hooks';
import { dismiss, say } from '../messages';

const scanModes = [
  { value: 'auto', label: '自动' },
  { value: 'full', label: '全量重扫' },
  { value: 'report', label: '已有报告' },
] as const;

const tabs = {
  pending: '待复核',
  confirmed: '已确认',
  dismissed: '非重复',
  history: '合并记录',
};
type Tab = keyof typeof tabs;
type PairTab = Exclude<Tab, 'history'>;
type Totals = Partial<Record<Tab, number>>;
const sections = Object.keys(tabs) as Tab[];
type Action = { kind: 'pick' } | { kind: 'merge'; pair: Selection; keep?: number } | { kind: 'undo'; id: number };

function ComparisonSkeleton({ tab }: { tab: PairTab }) {
  return (
    <div className="duplicate-desk">
      <div className="pair-list">
        <div className="pair-scroll">
          {Array.from({ length: 10 }, (_, i) => (
            <div key={i} className="pair-tile">
              <Bone radius={0} />
              <Bone radius={0} />
            </div>
          ))}
        </div>
      </div>
      <div className="comparison">
        <div className="duplicate-compare">
          {[0, 1].map((i) => (
            <figure key={i}>
              <div className="sk-comparison-image" />
              <figcaption className="sk-pair-text">
                <Bone width={i ? '52%' : '42%'} height={16} />
                <Bone width="76%" /><Bone width="46%" /><Bone width={i ? '68%' : '56%'} />
              </figcaption>
            </figure>
          ))}
        </div>
        <div className="decision-buttons">
          {tab !== 'dismissed' && <Bone width={94} height={38} />}
          <Bone width={110} height={38} />
        </div>
      </div>
    </div>
  );
}

function DuplicateSkeleton({ tab }: { tab: Tab }) {
  return (
    <>
      <LoadingStatus>{tab === 'history' ? '正在读取合并记录…' : '正在读取查重结果…'}</LoadingStatus>
      <div className="skeleton" aria-hidden="true">
        {tab === 'history' ? (
          <div className="merge-history">
            <Bone width={320} />
            {Array.from({ length: 8 }, (_, i) => (
              <div className="merge-row" key={i}>
                <div className="sk-pair-text"><Bone width={172} height={16} /><Bone width={140} /></div>
                <Bone width={108} height={38} />
              </div>
            ))}
          </div>
        ) : <ComparisonSkeleton tab={tab} />}
      </div>
    </>
  );
}

function DuplicatePageSkeleton() {
  return (
    <div className="page page-duplicates">
      <div className="tools skeleton" aria-hidden="true">
        <h1 className="title-large">查重</h1>
        <SkeletonTabs labels={Object.values(tabs)} counts />
        <div className="scan-actions"><Bone width={304} height={44} radius={12} /></div>
      </div>
      <DuplicateSkeleton tab="pending" />
    </div>
  );
}

export function DuplicatesPage() {
  useTitle('查重');
  return (
    <PageData
      read={async () => (await api.status()).temporary ? null : duplicates.job()}
      skeleton={<DuplicatePageSkeleton />}
    >
      {(job) => job ? <Desk initial={job} /> : (
        <main className="page"><section className="empty">
          <h1 className="title-large">示例图库不支持查重</h1>
          <p>请打开本机 8765 端口的正式后台。</p>
        </section></main>
      )}
    </PageData>
  );
}

function ScanNotice({ job, pollFailed }: { job: Job; pollFailed: boolean }) {
  const [dismissed, setDismissed] = useState(false);
  if (dismissed || job.state === 'idle') return null;

  const failed = pollFailed || job.state === 'failed';
  const done = job.state === 'done';
  const title = pollFailed ? '无法读取进度' : {
    running: '正在扫描在架图片',
    stopping: '正在停止扫描…',
    publishing: '正在更新复核列表…',
    stopped: '扫描已停止',
    failed: '扫描失败',
    done: job.cached ? '已载入报告' : '扫描完成',
  }[job.state];
  const detail = pollFailed ? '请点击上方的「重试」' : {
    running: '离开页面后仍会继续',
    stopping: null,
    publishing: null,
    stopped: '已保留上次的复核列表',
    failed: job.error || '请重新扫描',
    done: <>已检查 <b>{count(job.processed ?? 0)}</b> 张，找到 <b>{count(job.pairs ?? 0)}</b> 对</>,
  }[job.state];

  return (
    <div className="scan-status" role="status" data-tone={failed ? 'error' : done ? 'success' : 'info'}>
      <span className="scan-symbol"><Icon name={done ? 'check' : 'info'} /></span>
      <div className="scan-message">
        <strong>{title}</strong>
        {detail && <span>{detail}</span>}
      </div>
      <button type="button" aria-label="关闭查重通知" title="关闭通知" onClick={() => setDismissed(true)}>
        <Icon name="close" />
      </button>
    </div>
  );
}

function Desk({ initial }: { initial: Job }) {
  const [job, setJob] = useState(initial);
  const [starting, setStarting] = useState(false);
  const [mode, setMode] = useState<ScanMode>('auto');
  const [pollFailed, setPollFailed] = useState(false);
  const [tab, setTab] = useState<Tab>('pending');
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [totals, setTotals] = useState<Totals>({});
  useEffect(() => {
    if (totals.pending !== undefined) pendingDuplicates.set(totals.pending);
  }, [totals.pending]);
  const knownTotals = useEffectEvent(() => totals);
  const [action, setAction] = useState<Action | null>(null);
  const running = ['running', 'publishing', 'stopping'].includes(job.state);

  async function startScan() {
    dismiss();
    setStarting(true);
    try {
      setJob(await duplicates.start(mode));
    } finally {
      setStarting(false);
    }
  }

  function refresh() {
    setTotals({});
    setVersion((v) => v + 1);
  }

  function switchTab(next: Tab) {
    dismiss();
    setTab(next);
    setOffset(0);
    if (next === tab) refresh();
  }

  // 未打开的标签只取一条记录来读取总数，统计失败不影响复核。
  useEffect(() => {
    const controller = new AbortController();
    const known = knownTotals();
    for (const key of sections) {
      if (key === tab || known[key] !== undefined) continue;
      const path = key === 'history' ? 'merges?' : `duplicates?status=${key}&`;
      request<{ total: number }>(path + 'limit=1', { signal: controller.signal }).then(
        ({ total }) => {
          if (!controller.signal.aborted) setTotals(old => ({ ...old, [key]: total }));
        },
        () => {},
      );
    }
    return () => controller.abort();
  }, [tab, version]);

  useEffect(() => {
    if (!running || pollFailed) return;
    let active = true;
    const timer = window.setTimeout(async () => {
      try {
        const next = await duplicates.job();
        if (!active) return;
        setJob(next);
        setPollFailed(false);
        if (next.state === 'done') refresh();
      } catch {
        if (active) setPollFailed(true);
      }
    }, 1200);
    return () => { active = false; window.clearTimeout(timer); };
  }, [job, running, pollFailed]);

  function merged(id: number) {
    setAction(null);
    dismiss();
    setTab('history');
    setOffset(0);
    refresh();
    say('两张图片已合并', () => setAction({ kind: 'undo', id }));
  }

  function undone() {
    setAction(null);
    refresh();
    say('已撤销合并，两张图片已恢复');
  }

  return (
    <main className="page page-duplicates">
      <div className="tools">
        <h1 className="title-large">查重</h1>
        <div className="tabs" role="tablist" aria-label="查重">
          {sections.map((key) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => switchTab(key)}>
              {tabs[key]}{totals[key] !== undefined && <span className="badge">{count(totals[key])}</span>}
            </button>
          ))}
        </div>
        <div className="intake-buttons scan-actions" role="group" aria-label="查重工具">
          <button className="intake-action" onClick={() => { dismiss(); setAction({ kind: 'pick' }); }}>
            <span className="intake-icon"><NavIcon name="pictures" /></span>
            手动选图
          </button>
          {running ? (
            <PressButton className="intake-action scan-mode" disabled={job.state !== 'running'}
              onPress={async () => { if (job.id) setJob(await duplicates.stop(job.id)); setPollFailed(false); }}>
              停止扫描
            </PressButton>
          ) : (
            <div className="intake-action scan-mode">
              <QueueDropdown name="扫描方式" prefix={null} choices={scanModes}
                disabled={starting} value={mode} change={setMode} />
            </div>
          )}
          {pollFailed ? (
            <button className="intake-action" onClick={() => setPollFailed(false)}>重试</button>
          ) : starting || running ? (
            <div className="intake-action">
              <span className="analysis-progress" role="progressbar" aria-label="查重进度" />
            </div>
          ) : (
            <PressButton className="intake-action" data-primary onPress={startScan}>
              <span className="intake-icon"><NavIcon name="refresh" /></span>
              {mode === 'report' ? '载入报告' : '开始扫描'}
            </PressButton>
          )}
        </div>
      </div>
      {!starting && <ScanNotice key={`${job.id}-${job.state}-${pollFailed}`} job={job} pollFailed={pollFailed} />}
      {tab === 'history' ? (
        <PageData
          key={`history-${offset}-${version}`}
          read={() => duplicates.history(offset)}
          skeleton={<DuplicateSkeleton tab={tab} />}
        >
          {({ items, total }) => (
            <>
              <ActiveCount tab={tab} total={total} update={setTotals} />
              <History items={items} onUndo={(id) => setAction({ kind: 'undo', id })} />
              <Pager offset={offset} total={total} move={setOffset} />
            </>
          )}
        </PageData>
      ) : (
        <PageData
          key={`${tab}-${version}`}
          read={() => duplicates.list(tab, 0)}
          skeleton={<DuplicateSkeleton tab={tab} />}
        >
          {({ items, total }) => (
            <>
              <ActiveCount tab={tab} total={total} update={setTotals} />
              <Queue initial={items} tab={tab} total={total} reload={refresh}
                onMerge={(pair, keep) => setAction({ kind: 'merge', pair, keep })} />
            </>
          )}
        </PageData>
      )}
      {action?.kind === 'pick' && <ManualPicker close={() => setAction(null)} choose={(pair) => setAction({ kind: 'merge', pair })} />}
      {action?.kind === 'merge' && <MergeDialog pair={action.pair} keep={action.keep} close={() => setAction(null)} done={merged} />}
      {action?.kind === 'undo' && <UndoDialog id={action.id} close={() => setAction(null)} done={undone} />}
    </main>
  );
}

function ActiveCount({ tab, total, update }: {
  tab: Tab;
  total: number;
  update: Dispatch<SetStateAction<Totals>>;
}) {
  useEffect(() => {
    update(old => ({ ...old, [tab]: total }));
  }, [tab, total, update]);
  return null;
}

function Pager({ offset, total, move }: { offset: number; total: number; move: (offset: number) => void }) {
  if (!offset && total <= PAGE_SIZE) return null;
  return (
    <div className="duplicate-pager">
      <button className="button button-quiet button-small" disabled={!offset} onClick={() => move(offset - PAGE_SIZE)}>上一页</button>
      <span className="number">{offset / PAGE_SIZE + 1} / {Math.ceil(total / PAGE_SIZE) || 1}</span>
      <button className="button button-quiet button-small" disabled={offset + PAGE_SIZE >= total}
        onClick={() => move(offset + PAGE_SIZE)}>下一页</button>
    </div>
  );
}

interface QueueProps {
  initial: Pair[];
  total: number;
  tab: PairTab;
  onMerge: (pair: Selection, keep?: number) => void;
  reload: () => void;
}

const score = (pair: Pair) => Number((100 * pair.score).toFixed(1)) + '%';

function Queue({ initial, total, tab, onMerge, reload }: QueueProps) {
  const [items, setItems] = useState(initial);
  const [failed, setFailed] = useState(false);
  const [showStart, setShowStart] = useState(false);
  const queueRef = useRef<HTMLDivElement>(null);
  const lastTile = useRef<HTMLButtonElement>(null);

  function backToStart() {
    const queue = queueRef.current;
    if (!queue) return;
    queue.focus({ preventScroll: true });
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    queue.scrollTo({ top: 0, left: 0, behavior: reduced ? 'instant' : 'smooth' });
  }

  // 观察末张卡片，兼容桌面纵向滚动和窄屏横滑。
  useEffect(() => {
    const tile = lastTile.current;
    if (!tile || failed || items.length >= total) return;
    let active = true;
    const observer = new IntersectionObserver(([entry]) => {
      if (!active || !entry.isIntersecting) return;
      observer.disconnect();
      duplicates.list(tab, items.length).then(({ items: more }) => {
        if (!active) return;
        const seen = new Set(items.map(row => row.id));
        const added = more.filter(row => !seen.has(row.id));
        if (added.length) setItems([...items, ...added]);
        else setFailed(true);
      }, () => { if (active) setFailed(true); });
    }, { root: tile.parentElement, rootMargin: '320px' });
    observer.observe(tile);
    return () => { active = false; observer.disconnect(); };
  }, [items, total, tab, failed]);

  const { ask, confirmation } = useConfirmation();
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const [keep, setKeep] = useState<number>();
  const pair = items[index];
  if (!pair) return (
    <section className="empty">
      <h1 className="title-large">{tab === 'pending' ? '没有待复核的图片' : '这里还没有图片'}</h1>
      <p>{tab === 'pending' ? '扫描图库查找相似图片，也可以手动选两张图片进行比较。' : '在待复核中处理图片后，可以在这里回看。'}</p>
    </section>
  );

  async function openMerge() {
    if (tab !== 'confirmed') {
      if (!await ask({
        icon: 'duplicates', title: '确认重复图片', action: '确认重复',
        message: '先确认这对图片重复，再预览合并。取消合并后，图片对仍在「已确认」中。',
      })) return;
      setBusy(true);
      try {
        await duplicates.decide(pair, 'confirm');
        reload();
      } finally {
        setBusy(false);
      }
    }
    onMerge({ a: pair.a, b: pair.b, candidate: pair.id }, keep);
  }

  async function decide(action: 'dismiss' | 'reopen') {
    setBusy(true);
    try {
      await duplicates.decide(pair, action);
      say(action === 'dismiss' ? '已标记为非重复' : '已放回待复核');
      reload();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="duplicate-desk">
      {confirmation}
      <section className="pair-list" aria-label={tabs[tab]}>
        <div className="pair-scroll" id="pair-queue" ref={queueRef} tabIndex={-1}
          onScroll={({ currentTarget }) => setShowStart(Math.max(currentTarget.scrollTop, currentTarget.scrollLeft) >= 400)}>
          {items.map((row, i) => (
            <button key={row.id} ref={i === items.length - 1 ? lastTile : undefined} disabled={busy} className="pair-tile" aria-pressed={index === i}
              aria-label={`${nameOf(row.a)} 和 ${nameOf(row.b)}，相似 ${score(row)}`}
              title={`${nameOf(row.a)} 和 ${nameOf(row.b)} · #${row.a.id} · #${row.b.id} · ${row.model_version} · 第 ${count(i + 1)} 对`}
              onClick={() => { dismiss(); if (index !== i) setKeep(undefined); setIndex(i); }}>
              {[row.a, row.b].map((pic) => (
                <span className="pair-photo" key={pic.id}>
                  <img ref={observeThumbnail} data-src={imageOf(pic.id, 320, pic.digest)} alt="" decoding="async" />
                </span>
              ))}
              <span className="queue-score">{score(row)}</span>
            </button>
          ))}
          {failed && <button className="text-button" onClick={() => setFailed(false)}>重试加载更多</button>}
        </div>
        {showStart && (
          <button type="button" className="queue-back-top" aria-controls="pair-queue" onClick={backToStart}>
            <Icon name="chevron-down" />
            <span>跳转上方</span>
            <span className="pair-start-label">跳转开头</span>
          </button>
        )}
      </section>
      <section className="comparison" aria-label={`比较图片 · 第 ${count(index + 1)} 对 · ${pair.model_version}`}>
        <Compare pair={pair} score={score(pair)} keep={keep}
          choose={tab === 'dismissed' || busy ? undefined : setKeep} />
        <div className="decision-buttons">
          {tab !== 'pending' && <PressButton disabled={busy} className="button button-quiet button-small" onPress={() => decide('reopen')}>重新复核</PressButton>}
          {tab === 'pending' && (
            <PressButton disabled={busy} className="button button-quiet" aria-keyshortcuts="n"
              onPress={() => decide('dismiss')}>非重复</PressButton>
          )}
          {tab !== 'dismissed' && <PressButton className="button button-quiet" disabled={busy} aria-keyshortcuts="m"
            onPress={openMerge}>合并图片</PressButton>}
        </div>
      </section>
    </div>
  );
}

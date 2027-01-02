import { useEffect, useEffectEvent, useState, type Dispatch, type SetStateAction } from 'react';
import { Bone, LoadingStatus } from '../../components/Skeleton';
import { PageData } from '../components/PageData';
import { SkeletonTabs } from '../components/PageSkeleton';
import { PressButton } from '../components/PressButton';
import { useConfirmation } from '../components/useConfirmation';
import { api, imageOf, request } from '../data/api';
import { duplicates, PAGE_SIZE, type Job, type Pair, type ScanMode, type Selection, type Status } from '../data/duplicates';
import { pendingDuplicates } from '../data/status';
import { Compare, History, ManualPicker } from '../features/duplicates/Review';
import { MergeDialog, UndoDialog } from '../features/duplicates/MergeDialog';
import { count, nameOf } from '../format';
import { useTitle } from '../hooks';
import { dismiss, say } from '../messages';

const tabs = {
  pending: '待复核',
  deferred: '稍后再看',
  confirmed: '已确认',
  dismissed: '非重复',
  history: '合并记录',
};
type Tab = keyof typeof tabs;
type Totals = Partial<Record<Tab, number>>;
const sections = Object.keys(tabs) as Tab[];
type Action = { kind: 'pick' } | { kind: 'merge'; pair: Selection; keep?: number } | { kind: 'undo'; id: number };

function ComparisonSkeleton({ tab }: { tab: Status }) {
  return (
    <div className="duplicate-desk">
      <div className="pair-list">
        <div className="pair-scroll">
          {Array.from({ length: 10 }, (_, i) => (
            <div key={i} className="row-button">
              <Bone width={52} height={52} radius={12} />
              <Bone width={52} height={52} radius={12} />
              <div className="sk-pair-text"><Bone width={78} /><Bone width={64} height={10} /></div>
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
          {(tab === 'pending' || tab === 'deferred') && <Bone width={104} height={38} />}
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
        <div className="scan-actions">
          <Bone width={110} height={38} /><Bone width={84} height={38} /><Bone width={110} height={38} />
        </div>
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

function Desk({ initial }: { initial: Job }) {
  const [job, setJob] = useState(initial);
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

  const statusText = {
    idle: '',
    running: '正在扫描在架图片，离开页面后仍会继续。',
    stopping: '正在停止扫描…',
    publishing: '正在更新复核列表…',
    stopped: '扫描已停止，保留上次的复核列表。',
    failed: job.error ?? '扫描没有完成，请重试。',
    done: `${job.cached ? '已载入报告' : '扫描完成'}，检查 ${count(job.processed ?? 0)} 张，找到 ${count(job.pairs ?? 0)} 对。`,
  }[job.state];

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
        <div className="scan-actions">
          <button className="button button-quiet button-small" onClick={() => { dismiss(); setAction({ kind: 'pick' }); }}>手动选图</button>
          {running ? (
            <PressButton className="button button-small" disabled={job.state !== 'running'}
              onPress={async () => { if (job.id) setJob(await duplicates.stop(job.id)); setPollFailed(false); }}>停止扫描</PressButton>
          ) : (
            <>
              <select aria-label="扫描方式" value={mode} onChange={(e) => setMode(e.target.value as ScanMode)}>
                <option value="auto">自动</option>
                <option value="full">全量重扫</option>
                <option value="report">已有报告</option>
              </select>
              <PressButton className="button button-small" onPress={async () => { dismiss(); setJob(await duplicates.start(mode)); }}>
                {mode === 'report' ? '载入报告' : '开始扫描'}
              </PressButton>
            </>
          )}
        </div>
      </div>
      {(pollFailed || statusText) && (
        <div className="scan-status muted" role="status">
          {pollFailed ? '没有读到扫描进度。' : statusText}
          {pollFailed && <button className="text-button" onClick={() => setPollFailed(false)}>重试</button>}
        </div>
      )}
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
          key={`${tab}-${offset}-${version}`}
          read={() => duplicates.list(tab, offset)}
          skeleton={<DuplicateSkeleton tab={tab} />}
        >
          {({ items, total }) => (
            <>
              <ActiveCount tab={tab} total={total} update={setTotals} />
              <Queue items={items} tab={tab} offset={offset} onMerge={(pair, keep) => setAction({ kind: 'merge', pair, keep })}
                reload={() => {
                  if (items.length === 1 && offset) setOffset(offset - PAGE_SIZE);
                  refresh();
                }} />
              <Pager offset={offset} total={total} move={setOffset} />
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
  items: Pair[];
  offset: number;
  tab: Status;
  onMerge: (pair: Selection, keep?: number) => void;
  reload: () => void;
}

const score = (pair: Pair) => Number((100 * pair.score).toFixed(1)) + '%';

function Queue({ items, offset, tab, onMerge, reload }: QueueProps) {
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

  async function decide(action: Parameters<typeof duplicates.decide>[1]) {
    setBusy(true);
    try {
      await duplicates.decide(pair, action);
      say({ confirm: '已确认重复，可在「已确认」中合并', dismiss: '已标记为非重复', defer: '已放入「稍后再看」', reopen: '已放回待复核' }[action]);
      reload();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="duplicate-desk">
      {confirmation}
      <section className="pair-list" aria-label={tabs[tab]}>
        <div className="pair-scroll">
          {items.map((row, i) => (
            <button key={row.id} disabled={busy} className="row-button" aria-pressed={index === i}
              aria-label={`${nameOf(row.a)} 和 ${nameOf(row.b)}，相似 ${score(row)}`}
              title={`#${row.a.id} · #${row.b.id} · ${row.model_version} · 第 ${count(offset + i + 1)} 对`}
              onClick={() => { dismiss(); if (index !== i) setKeep(undefined); setIndex(i); }}>
              {[row.a, row.b].map((pic) => <img key={pic.id} loading="lazy" src={imageOf(pic.id, 320, pic.digest)} alt="" />)}
              <b>{nameOf(row.a)}</b><span className="queue-score">{score(row)}</span>
            </button>
          ))}
        </div>
      </section>
      <section className="comparison" aria-label={`比较图片 · 第 ${count(offset + index + 1)} 对 · ${pair.model_version}`}>
        <Compare pair={pair} score={score(pair)} keep={keep}
          choose={tab === 'dismissed' || busy ? undefined : setKeep} />
        <div className="decision-buttons">
          {tab !== 'pending' && <PressButton disabled={busy} className="button button-quiet button-small" onPress={() => decide('reopen')}>重新复核</PressButton>}
          {(tab === 'pending' || tab === 'deferred') && (
            <>
              {tab === 'pending' && <PressButton disabled={busy} className="text-button" onPress={() => decide('defer')}>稍后再看</PressButton>}
              <PressButton disabled={busy} className="text-button" onPress={() => decide('confirm')}>只确认重复</PressButton>
              <PressButton disabled={busy} className="button button-quiet" aria-keyshortcuts="n"
                onPress={() => decide('dismiss')}>非重复</PressButton>
            </>
          )}
          {tab !== 'dismissed' && <PressButton className="button" disabled={busy} aria-keyshortcuts="m"
            onPress={openMerge}>合并图片</PressButton>}
        </div>
        {tab === 'pending' && <p className="muted decision-note">只确认重复会保留两张图片。合并前可以预览并修改。</p>}
      </section>
    </div>
  );
}

import { useEffect, useState } from 'react';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { api, imageOf } from '../data/api';
import { duplicates, PAGE_SIZE, type Job, type Pair, type ScanMode, type Selection, type Status } from '../data/duplicates';
import { Compare, History, ManualPicker } from '../features/duplicates/Review';
import { MergeDialog, UndoDialog } from '../features/duplicates/MergeDialog';
import { count } from '../format';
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
type Action = { kind: 'pick' } | { kind: 'merge'; pair: Selection } | { kind: 'undo'; id: number };

export function DuplicatesPage() {
  useTitle('查重');
  return (
    <PageData read={async () => (await api.status()).temporary ? null : duplicates.job()}>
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
  const [action, setAction] = useState<Action | null>(null);
  const running = ['running', 'publishing', 'stopping'].includes(job.state);

  function refresh() {
    setVersion((v) => v + 1);
  }

  function switchTab(next: Tab) {
    dismiss();
    setTab(next);
    setOffset(0);
    refresh();
  }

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
    switchTab('history');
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
        <div className="tabs" role="tablist" aria-label="查重">
          {(Object.keys(tabs) as Tab[]).map((key) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => switchTab(key)}>
              {tabs[key]}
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
        <PageData key={`history-${offset}-${version}`} read={() => duplicates.history(offset)}>
          {({ items, total }) => (
            <>
              <History items={items} onUndo={(id) => setAction({ kind: 'undo', id })} />
              <Pager offset={offset} total={total} move={setOffset} />
            </>
          )}
        </PageData>
      ) : (
        <PageData key={`${tab}-${offset}-${version}`} read={() => duplicates.list(tab, offset)}>
          {({ items, total }) => (
            <>
              <Queue items={items} tab={tab} total={total} offset={offset} onMerge={(pair) => setAction({ kind: 'merge', pair })}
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
      {action?.kind === 'merge' && <MergeDialog pair={action.pair} close={() => setAction(null)} done={merged} />}
      {action?.kind === 'undo' && <UndoDialog id={action.id} close={() => setAction(null)} done={undone} />}
    </main>
  );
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
  total: number;
  offset: number;
  tab: Status;
  onMerge: (pair: Selection) => void;
  reload: () => void;
}

const score = (pair: Pair) => (100 * pair.score).toFixed(1) + '%';

function Queue({ items, total, offset, tab, onMerge, reload }: QueueProps) {
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const pair = items[index];
  if (!pair) return (
    <section className="empty">
      <h1 className="title-large">{tab === 'pending' ? '没有待复核的图片' : '这里还没有图片'}</h1>
      <p>{tab === 'pending' ? '扫描图库查找相似图片，也可以手动选两张图片进行比较。' : '在待复核中处理图片后，可以在这里回看。'}</p>
    </section>
  );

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
      <section className="pair-list">
        <h2 className="title-small">{tabs[tab]} <span className="badge">{count(total)}</span></h2>
        <div className="pair-scroll">
          {items.map((row, i) => (
            <button key={row.id} disabled={busy} className="row-button" aria-pressed={index === i} onClick={() => { dismiss(); setIndex(i); }}>
              {[row.a, row.b].map((pic) => <img key={pic.id} loading="lazy" src={imageOf(pic.id, 320, pic.digest)} alt="" />)}
              <span><b>{score(row)} 相似</b><small>#{row.a.id}{row.a.media_type === 'gif' && ' GIF'} · #{row.b.id}{row.b.media_type === 'gif' && ' GIF'}</small></span>
            </button>
          ))}
        </div>
      </section>
      <section className="comparison">
        <div className="comparison-head">
          <h2 className="title-small">相似度 {score(pair)}</h2>
          <span className="muted">{pair.model_version} · 第 {count(offset + index + 1)} 对</span>
        </div>
        <Compare pair={pair} />
        <div className="decision-buttons">
          {tab !== 'pending' && <PressButton disabled={busy} className="button button-quiet button-small" onPress={() => decide('reopen')}>重新复核</PressButton>}
          {(tab === 'pending' || tab === 'deferred') && (
            <>
              <PressButton disabled={busy} className="button button-quiet button-small" onPress={() => decide('dismiss')}>非重复</PressButton>
              {tab === 'pending' && <PressButton disabled={busy} className="button button-quiet button-small" onPress={() => decide('defer')}>稍后再看</PressButton>}
              <PressButton disabled={busy} className="button button-small" onPress={() => decide('confirm')}>确认重复</PressButton>
            </>
          )}
          {tab === 'confirmed' && <button className="button button-small"
            onClick={() => onMerge({ a: pair.a, b: pair.b, candidate: pair.id })}>合并图片</button>}
        </div>
        {tab === 'pending' && <p className="muted decision-note">确认重复只记录决定，两张图片仍会展示。</p>}
      </section>
    </div>
  );
}

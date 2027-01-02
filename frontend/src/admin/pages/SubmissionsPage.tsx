import { EmptyPanel } from '../components/EmptyPanel';
import { useEffect, useRef, useState } from 'react';
import { Avatar } from '../components/Avatar';
import { useAuthorAvatars } from '../features/review/useAuthorAvatars';
import { QueueLabels, QueueSteps, revealSelection } from '../features/review/QueueControls';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { api, submissionImageOf, type PendingSubmission } from '../data/api';
import { pendingSubmissions } from '../data/status';
import { codeOf, count, timeOf } from '../format';
import { useTitle } from '../hooks';
import { formOf, labelsIn } from '../labels';
import { say } from '../messages';
import '../styles/submissions.css';

async function load() {
  const [queue, names] = await Promise.all([api.submissions(), api.names()]);
  pendingSubmissions.set(queue.count);
  return { ...queue, names };
}

export function SubmissionsPage() {
  useTitle('用户投稿');
  return <PageData read={load} skeleton="submissions">{(data) => <Queue initial={data} />}</PageData>;
}

type Data = Awaited<ReturnType<typeof load>>;
type Scan = 'manual' | 'idle' | 'checking' | 'clear' | 'flagged';
const scanText = { manual: '云端请人工核对水印', idle: '还没检测水印', checking: '检测中…', clear: '未发现水印', flagged: '疑似有水印，不能收录' };
const scanKey = (row: PendingSubmission) => row.id + '/' + row.digest;

function Queue({ initial }: { initial: Data }) {
  const [data, setData] = useState(initial);
  const [selected, select] = useState<number>();
  const [busy, setBusy] = useState(false);
  const avatars = useAuthorAvatars(!!data.items.length);
  const [scans, setScans] = useState<Record<string, Scan>>({});
  const [progress, setProgress] = useState('');
  const stopped = useRef(false);
  useEffect(() => () => { stopped.current = true; }, []);

  async function check(row: PendingSubmission) {
    const key = scanKey(row);
    setScans((old) => ({ ...old, [key]: 'checking' }));
    try {
      const { issues } = await api.scanSubmission(row);
      setScans((old) => ({ ...old, [key]: issues.includes('watermark') ? 'flagged' : 'clear' }));
    } catch (error) {
      setScans((old) => ({ ...old, [key]: 'idle' }));
      throw error;
    }
  }

  async function scanRows(rows: PendingSubmission[]) {
    if (busy) return;
    stopped.current = false;
    setBusy(true);
    try {
      for (const [i, row] of rows.entries()) {
        if (stopped.current) break;
        if (rows.length > 1) setProgress(`${i + 1} / ${rows.length}`);
        await check(row);
      }
    } finally {
      setProgress('');
      setBusy(false);
    }
  }
  const unchecked = data.items.filter((item) => !scans[scanKey(item)] || scans[scanKey(item)] === 'idle');
  const index = Math.max(0, data.items.findIndex((item) => item.id === selected));
  const current = data.items[index];

  function move(step: -1 | 1) {
    const next = data.items[index + step];
    if (next) select(next.id);
  }

  async function refresh() {
    setBusy(true);
    try {
      setData(await load());
    } finally {
      setBusy(false);
    }
  }

  async function decide(decision: Parameters<typeof api.reviewSubmission>[1]) {
    if (busy || !current) return;
    setBusy(true);
    try {
      const result = await api.reviewSubmission(current, decision);
      const left = data.count - 1;
      pendingSubmissions.set(left);
      setData({ ...data, count: left, items: data.items.filter((row) => row.id !== current.id) });
      say(result.meme_id ? `${codeOf(result.meme_id)} 已收录，投稿人 ${current.username} #${current.user_id}` :
        `投稿 #${current.id} 已退回`);
      setData(await load());
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="page page-submissions">
      <header className="submissions-heading">
        <h1 className="title-large">用户投稿</h1>
        <PressButton className="button button-small section-action" disabled={busy} onPress={refresh}>刷新队列</PressButton>
      </header>
      {!current ? (
        <EmptyPanel kind="submissions">暂无待审核的投稿</EmptyPanel>
      ) : (
        <div className="submission-desk">
          <div className="submission-list">
            <nav aria-label="待审核投稿">
              {data.items.map((row) => (
                <button key={row.id} className="queue-tile" title={`${row.username} · 投稿 #${row.id}`}
                  ref={selected === row.id ? revealSelection : undefined}
                  type="button" disabled={busy} aria-current={row.id === current.id}
                  onClick={() => select(row.id)}>
                  <img src={submissionImageOf(row.id, true)} loading="lazy" alt="" />
                  <span>投稿 #{row.id}<small>{row.username} #{row.user_id}</small></span>
                  {scans[scanKey(row)] === 'flagged' && <i data-kind="danger" aria-label="疑似有水印">!</i>}
                  {scans[scanKey(row)] === 'clear' && <i aria-label="未发现水印">✓</i>}
                </button>
              ))}
              {data.count > data.items.length && <p className="muted">先显示最早的 100 张，处理后自动补入。</p>}
            </nav>
            {data.manual ? null : progress ? (
              <button type="button" className="button button-quiet button-small" onClick={() => { stopped.current = true; }}>
                停止检测 · {progress}
              </button>
            ) : (
              <PressButton className="button button-quiet button-small" disabled={busy || !unchecked.length}
                onPress={() => scanRows(unchecked)}>
                {!unchecked.length ? '本页已检测完毕' : data.count > data.items.length
                  ? `检测本页水印（${count(unchecked.length)} 张）` : '一次检测全部水印'}
              </PressButton>
            )}
          </div>
          <div className="review-focus">
            <Review key={scanKey(current)} row={current}
              avatar={avatars.get(current.user_id) ?? null} scan={data.manual ? 'manual' : scans[scanKey(current)] ?? 'idle'}
              checkWatermark={() => scanRows([current])} names={data.names} busy={busy} decide={decide}
              index={index} total={data.items.length} move={move} />
          </div>
        </div>
      )}
    </main>
  );
}

interface Props {
  row: PendingSubmission;
  avatar: number | null;
  scan: Scan;
  checkWatermark: () => Promise<void>;
  names: Data['names'];
  busy: boolean;
  index: number;
  total: number;
  move: (step: -1 | 1) => void;
  decide: (decision: Parameters<typeof api.reviewSubmission>[1]) => Promise<void>;
}

function Review({ row, avatar, scan, checkWatermark, names, busy, decide, index, total, move }: Props) {
  const [form, setForm] = useState(() => formOf({ name: null, tag: [], series: null }));
  const [reason, setReason] = useState('');
  const [rejecting, setRejecting] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <>
      <figure>
        <a href={submissionImageOf(row.id)} target="_blank" rel="noreferrer">
          <img src={submissionImageOf(row.id)} alt={`投稿 #${row.id}，打开大图`}
            onLoad={() => setReady(true)} onError={() => setFailed(true)} />
        </a>
        <figcaption>
          <b role="status" data-scan={scan}>{failed ? '图片不可用，请刷新队列' : scanText[scan]}</b>
          <div className="submission-caption">
            <Avatar user={{ username: row.username, avatar_id: avatar }} />
            <strong>{row.username}#{row.user_id}</strong>
            <span>{timeOf(row.created_at)} · {row.width} × {row.height}</span>
          </div>
        </figcaption>
        <QueueSteps index={index} total={total} move={move} disabled={busy || rejecting} />
      </figure>
      <section className="submission-editor" aria-label="审核投稿">
        {rejecting ? (
          <>
            <label className="field">
              <span className="label">退回原因（投稿人可见）</span>
              <textarea className="input" maxLength={120} value={reason} disabled={busy}
                onChange={(event) => setReason(event.target.value)} placeholder="请说明需要调整的地方" />
            </label>
            <div className="button-pair">
              <button className="button button-quiet" disabled={busy} onClick={() => setRejecting(false)}>取消</button>
              <PressButton className="button button-danger" disabled={busy || !reason.trim()}
                onPress={() => decide({ reason: reason.trim() })}>确认退回</PressButton>
            </div>
          </>
        ) : (
          <>
            <QueueLabels names={names} form={form} disabled={busy} onChange={setForm} />
            {(scan === 'manual' || scan === 'clear') && <p className="muted">通过后图片将公开收录，自动关联此账号。投稿人公开主页后才显示署名。</p>}
            <div className="button-pair">
              <button className="button button-quiet" disabled={busy} aria-keyshortcuts="r" onClick={() => setRejecting(true)}>退回</button>
              {(scan === 'manual' || scan === 'clear') ? (
                <PressButton key="approve" className="button" disabled={busy || !ready || failed} aria-keyshortcuts="a"
                  onPress={() => decide({ metadata: labelsIn(form) })}>通过并收录</PressButton>
              ) : (
                <PressButton key="scan" className="button" disabled={busy || !ready || failed || scan === 'checking'}
                  onPress={checkWatermark}>{scan === 'flagged' ? '重新检测' : scan === 'checking' ? '检测中…' : '检测水印'}</PressButton>
              )}
            </div>
          </>
        )}
      </section>
    </>
  );
}

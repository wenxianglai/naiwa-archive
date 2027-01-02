import { EmptyPanel } from '../components/EmptyPanel';
import { useState } from 'react';
import { Avatar } from '../components/Avatar';
import { useAuthorAvatars } from '../features/review/useAuthorAvatars';
import { Link } from 'react-router-dom';
import { QueueLabels, QueueSteps, revealSelection } from '../features/review/QueueControls';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { api, submissionImageOf, type PendingSubmission } from '../data/api';
import { pendingSubmissions } from '../data/status';
import { codeOf, timeOf } from '../format';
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
const scanKey = (row: PendingSubmission) => row.id + '/' + row.digest;

function Queue({ initial }: { initial: Data }) {
  const [data, setData] = useState(initial);
  const [selected, select] = useState<number>();
  const [busy, setBusy] = useState(false);
  const avatars = useAuthorAvatars(!!data.items.length);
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
      <div className="tools">
        <Link className="submission-back" aria-label="返回审核" to="/review">←</Link>
        <h1 className="title-large">用户投稿</h1>
        <PressButton className="button button-quiet button-small refresh-queue" disabled={busy} onPress={refresh}>刷新队列</PressButton>
      </div>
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
                </button>
              ))}
              {data.count > data.items.length && <p className="muted">先显示最早的 100 张，处理后自动补入。</p>}
            </nav>
          </div>
          <div className="review-focus">
            <Review key={scanKey(current)} row={current}
              avatar={avatars.get(current.user_id) ?? null} names={data.names} busy={busy} decide={decide}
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
  names: Data['names'];
  busy: boolean;
  index: number;
  total: number;
  move: (step: -1 | 1) => void;
  decide: (decision: Parameters<typeof api.reviewSubmission>[1]) => Promise<void>;
}

function Review({ row, avatar, names, busy, decide, index, total, move }: Props) {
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
          {failed && <b role="status">图片不可用，请刷新队列</b>}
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
            <p className="muted">通过后图片将公开收录，自动关联此账号。投稿人公开主页后才显示署名。</p>
            <div className="button-pair">
              <button className="button button-quiet" disabled={busy} aria-keyshortcuts="r" onClick={() => setRejecting(true)}>退回</button>
              <PressButton className="button" disabled={busy || !ready || failed} aria-keyshortcuts="a"
                onPress={() => decide({ metadata: labelsIn(form) })}>通过并收录</PressButton>
            </div>
          </>
        )}
      </section>
    </>
  );
}

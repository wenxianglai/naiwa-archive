import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Bone, LoadingStatus } from '../../components/Skeleton';
import { PressButton } from '../components/PressButton';
import { api, imageOf, type CommentDecision, type CommentQueue, type CommentStatus, type ReviewComment } from '../data/api';
import { pendingComments } from '../data/status';
import { codeOf, count, timeOf } from '../format';
import { useTitle } from '../hooks';
import { say } from '../messages';
import '../styles/commentReview.css';

const labels = { pending: '待审核', approved: '已通过', rejected: '已退回' };
const actions = { approve: '已通过', reject: '已退回', delete: '已删除' };

export function CommentReviewPage() {
  useTitle('评论审核');
  const [params, setParams] = useSearchParams();
  const tab = params.get('status');
  const status: CommentStatus = tab === 'approved' || tab === 'rejected' ? tab : 'pending';
  const picture = Number(params.get('picture')) || undefined;
  const [input, setInput] = useState(picture ? codeOf(picture) : '');
  const [round, reload] = useState(0);
  const number = Number(input.trim().replace(/^NW-/i, ''));
  const invalid = input.trim() !== '' && (!Number.isSafeInteger(number) || number < 1);
  const pending = pendingComments.use();

  function show(next: CommentStatus, id?: number) {
    setParams({ status: next, ...(id ? { picture: String(id) } : {}) }, { replace: true });
    setInput(id ? codeOf(id) : '');
    reload(round + 1);
  }

  return (
    <main className="page page-comment-review">
      <div className="tools">
        <h1 className="title-large">评论审核</h1>
        <button className="button button-quiet button-small" type="button" onClick={() => reload(round + 1)}>
          刷新列表
        </button>
      </div>
      <div className="tools">
        <div className="tabs" role="group" aria-label="审核状态">
          {(['pending', 'approved', 'rejected'] as const).map((key) => (
            <button type="button" key={key} aria-pressed={status === key} onClick={() => show(key, picture)}>
              {labels[key]}{key === 'pending' && pending > 0 && <span className="badge">{count(pending)}</span>}
            </button>
          ))}
        </div>
        <form onSubmit={(event) => {
          event.preventDefault();
          if (!invalid) show(status, number || undefined);
        }}>
          <input className="input" placeholder="图片编号，如 NW-000042" aria-label="筛选图片编号"
            value={input} aria-invalid={invalid} onChange={(event) => setInput(event.target.value)} />
          <button type="submit" className="text-button" disabled={invalid}>筛选</button>
          {!!picture && <button className="text-button" type="button" onClick={() => show(status)}>清除</button>}
        </form>
      </div>
      <Queue key={`${status}-${picture}-${round}`} status={status} picture={picture} />
    </main>
  );
}

function CommentSkeleton({ pending }: { pending: boolean }) {
  return (
    <>
      <LoadingStatus>正在读取评论…</LoadingStatus>
      <div className="skeleton" aria-hidden="true">
        {Array.from({ length: 7 }, (_, i) => (
          <div className="moderation-row" key={i}>
            <div className="moderation-picture">
              <Bone width={72} height={72} radius={12} />
              <Bone width={70} height={10} />
            </div>
            <div className="moderation-body">
              <div className="moderation-by"><Bone width={94} /><Bone width={156} height={10} /></div>
              <Bone width={['62%', '82%', '44%'][i % 3]} height={15} />
              {i % 3 === 1 && <Bone width="38%" height={15} />}
            </div>
            <div className="moderation-actions">
              {pending && <><Bone width={76} height={38} /><Bone width={76} height={38} /></>}
              <Bone width={42} />
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

function Queue({ status, picture }: { status: CommentStatus; picture?: number }) {
  const [data, setData] = useState<CommentQueue>();
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<number>();
  const [rejecting, setRejecting] = useState<number>();
  const [reason, setReason] = useState('');
  useEffect(() => {
    let active = true;
    api.comments(status, picture).then((result) => {
      if (!active) return;
      setData(result);
      if (status === 'pending' && !picture) pendingComments.set(result.count);
    }, (err: Error) => { if (active) setProblem(err.message); });
    if (picture || status !== 'pending') {
      api.comments('pending').then((result) => { if (active) pendingComments.set(result.count); }).catch(() => {});
    }
    return () => { active = false; };
  }, [status, picture]);

  if (problem) return <p role="alert">{problem}，请刷新列表重试。</p>;
  if (!data) return <CommentSkeleton pending={status === 'pending'} />;

  async function decide(row: ReviewComment, action: CommentDecision) {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api.moderate(row, action, action === 'reject' ? reason.trim() : undefined);
      setConfirm(undefined);
      setRejecting(undefined);
      setReason('');
      setData((old) => {
        if (!old) return old;
        const items = old.items.filter((item) => item.id !== row.id && item.root_id !== row.id);
        return { ...old, count: old.count - (old.items.length - items.length), items };
      });
      say(`${actions[action]} ${count(result.count)} 条${row.root_id ? '回复' : '评论'}`);
      // 删除楼层可能同时移除不同状态的回复，重新核对待审数和引用内容。
      const pending = await api.comments('pending');
      pendingComments.set(pending.count);
      if (action === 'delete') setData(status === 'pending' && !picture ? pending : await api.comments(status, picture));
    } finally {
      setBusy(false);
    }
  }

  async function more() {
    if (!data?.next_before || busy) return;
    setBusy(true);
    try {
      const next = await api.comments(status, picture, data.next_before);
      setData({ ...next, items: [...data.items, ...next.items] });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="评论列表">
      {data.count === 0 && <p className="empty">没有符合条件的评论或回复</p>}
      {data.items.map((row) => (
        <article className="moderation-row" key={row.id}>
          <Link className="moderation-picture" to={`/pictures/${codeOf(row.picture)}`}>
            <img src={imageOf(row.picture)} alt="" loading="lazy" />
            <span>{codeOf(row.picture)}</span>
          </Link>
          <div className="moderation-body">
            <div className="moderation-by">
              <strong>{row.username} #{row.user_id}</strong>
              <span>{row.root_id ? '回复' : '评论'} #{row.id} · {timeOf(row.created_at)}</span>
              {!row.visible && <span>图片已下架或合并</span>}
            </div>
            {row.context && <blockquote>回复 · {row.context}</blockquote>}
            <p>{row.text}</p>
            {row.reason && <p className="moderation-reason">退回原因 · {row.reason}</p>}
            {row.replies > 0 && <span className="muted">共 {count(row.replies)} 条回复</span>}
          </div>
          <div className="moderation-actions">
            {rejecting === row.id ? (
              <>
                <label className="field">
                  <span className="label">退回原因（作者可见）</span>
                  <textarea className="input" autoFocus maxLength={120} value={reason} disabled={busy}
                    onChange={(event) => setReason(event.target.value)} />
                </label>
                <button className="text-button" type="button" disabled={busy} onClick={() => setRejecting(undefined)}>取消</button>
                <PressButton className="button button-small button-danger" disabled={busy || !reason.trim()}
                  onPress={() => decide(row, 'reject')}>确认退回</PressButton>
              </>
            ) : confirm === row.id ? (
              <>
                <p role="alert">{row.replies ? `同时删除下方 ${count(row.replies)} 条回复，无法撤销。` : '删除后无法撤销。'}</p>
                <button className="text-button" type="button" disabled={busy} onClick={() => setConfirm(undefined)}>取消</button>
                <PressButton className="button button-small button-danger" disabled={busy}
                  onPress={() => decide(row, 'delete')}>确认删除</PressButton>
              </>
            ) : (
              <>
                {status === 'pending' && <>
                  <PressButton className="button button-small" disabled={busy || !row.visible}
                    onPress={() => decide(row, 'approve')}>通过</PressButton>
                  <button className="button button-small button-quiet" type="button" disabled={busy}
                    onClick={() => { setConfirm(undefined); setRejecting(row.id); setReason(''); }}>退回</button>
                </>}
                <button className="text-button" type="button" disabled={busy}
                  onClick={() => { setRejecting(undefined); setConfirm(row.id); }}>删除</button>
              </>
            )}
          </div>
        </article>
      ))}
      {data.next_before && <PressButton className="button button-quiet" disabled={busy} onPress={more}>加载更多</PressButton>}
    </section>
  );
}

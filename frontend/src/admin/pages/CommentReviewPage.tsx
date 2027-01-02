import { Avatar } from '../components/Avatar';
import { useAuthorAvatars } from '../features/review/useAuthorAvatars';
import { EmptyPanel } from '../components/EmptyPanel';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Bone, LoadingStatus } from '../../components/Skeleton';
import { Icon } from '../../components/Icon';
import { NavIcon } from '../components/NavIcon';
import { QueueSteps, revealSelection } from '../features/review/QueueControls';
import { PressButton } from '../components/PressButton';
import { api, imageOf, type CommentDecision, type CommentQueue, type CommentStatus, type ReviewComment } from '../data/api';
import { pendingComments } from '../data/status';
import { codeOf, count, recentTime } from '../format';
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
  const [filterOpen, setFilterOpen] = useState(!!picture);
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
      <h1 className="title-large">评论审核</h1>
      <div className="tools">
        <div className="tabs" role="group" aria-label="审核状态">
          {(['pending', 'approved', 'rejected'] as const).map((key) => (
            <button type="button" key={key} aria-pressed={status === key} onClick={() => show(key, picture)}>
              {labels[key]}{key === 'pending' && pending > 0 && <span className="badge">{count(pending)}</span>}
            </button>
          ))}
        </div>
        <div className="intake-buttons comment-tools-actions" role="group" aria-label="评论审核工具">
          <button type="button" aria-expanded={filterOpen} aria-controls="picture-filter"
            className="intake-action filter-toggle" onClick={() => setFilterOpen(!filterOpen)}>
            <span className="intake-icon"><NavIcon name="search" /></span>
            <span>{picture ? codeOf(picture) : '筛选图片'}</span>
            <Icon name="chevron-down" />
          </button>
          <button className="intake-action" data-primary type="button" onClick={() => reload(round + 1)}>
            <span className="intake-icon"><NavIcon name="refresh" /></span>
            <span>刷新列表</span>
          </button>
        </div>
        <form id="picture-filter" hidden={!filterOpen} onSubmit={(event) => {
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
  const [selected, select] = useState<number>();
  const [query, setQuery] = useState('');
  const [action, setAction] = useState<'delete' | 'reject'>();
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

  const avatars = useAuthorAvatars(!!data?.items.length);
  const author = (item: ReviewComment) => ({
    username: item.username, avatar_id: avatars.get(item.user_id) ?? null,
  });
  if (problem) return <p role="alert">{problem}，请刷新列表重试。</p>;
  if (!data) return <CommentSkeleton pending={status === 'pending'} />;

  async function decide(row: ReviewComment, action: CommentDecision) {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api.moderate(row, action, action === 'reject' ? reason.trim() : undefined);
      setAction(undefined);
      setReason('');
      setData((old) => {
        if (!old) return old;
        const items = old.items.filter((item) => item.id !== row.id && (action !== 'delete' || item.root_id !== row.id));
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

  const term = query.trim().toLowerCase();
  const rows = data.items.filter((item) => [item.text, item.username, '#' + item.user_id, codeOf(item.picture)]
    .join(' ').toLowerCase().includes(term));
  const index = Math.max(0, rows.findIndex((item) => item.id === selected));
  const row = rows[index];

  if (!data.items.length && !picture && !data.next_before) {
    return <EmptyPanel kind="comments">{`暂无${labels[status]}的评论`}</EmptyPanel>;
  }

  function choose(item: ReviewComment) {
    setAction(undefined);
    setReason('');
    select(item.id);
  }

  return (
    <section className="comment-desk" aria-label="评论列表">
      <div className="comment-queue">
        <label className="search">
          <Icon name="search" />
          <input type="search" disabled={busy} placeholder={data.next_before ? '搜索已加载的评论、用户、图片编号' : '搜索评论、用户、图片编号'} aria-label="搜索已加载的评论、用户、图片编号"
            value={query} onChange={(e) => { setQuery(e.target.value); setAction(undefined); setReason(''); }} />
        </label>
        <div className="comment-list">
          {rows.map((item) => (
            <button key={item.id} className="comment-item" type="button" aria-pressed={row.id === item.id}
              disabled={busy} onClick={() => choose(item)}
              ref={selected === item.id ? revealSelection : undefined}>
              <Avatar user={author(item)} />
              <span className="comment-summary">
                <span><b>{item.username}#{item.user_id}</b><time dateTime={item.created_at}>{recentTime(item.created_at)}</time></span>
                <small>{item.text}</small>
              </span>
              <img src={imageOf(item.picture)} alt={codeOf(item.picture)} loading="lazy" />
            </button>
          ))}
          {data.next_before && <PressButton className="button button-quiet" disabled={busy} onPress={more}>加载更多</PressButton>}
        </div>
      </div>
      {!row ? <p className="empty">没有符合条件的评论或回复</p> : (
        <article className="moderation-row" key={row.id}>
          <div className="moderation-stage">
            <Link className="moderation-picture" to={`/pictures/${codeOf(row.picture)}`}>
              <img src={imageOf(row.picture, 640)} alt="" />
              <span><strong>{row.name}</strong> {codeOf(row.picture)}</span>
            </Link>
            <div className="moderation-body">
              {row.context && <blockquote>回复 · {row.context}</blockquote>}
              <div className="moderation-message">
                <div className="moderation-by">
                  <Avatar user={author(row)} />
                  <Link to={`/users?q=%23${row.user_id}`}>{row.username}#{row.user_id}</Link>
                  <time dateTime={row.created_at} title={`${row.root_id ? '回复' : '评论'} #${row.id}`}>
                    {recentTime(row.created_at)}
                  </time>
                  {!row.visible && <span>图片已下架或合并</span>}
                </div>
                <p>{row.text}</p>
              </div>
              {row.reason && <p className="moderation-reason">退回原因 · {row.reason}</p>}
              {row.replies > 0 && <span className="muted">共 {count(row.replies)} 条回复</span>}
            </div>
            <QueueSteps index={index} total={rows.length} disabled={busy || !!action}
              move={(step) => choose(rows[index + step])} />
          </div>
          <div className="moderation-actions">
            {action === 'reject' ? (
              <>
                <label className="field">
                  <span className="label">退回原因（作者可见）</span>
                  <textarea className="input" autoFocus maxLength={120} value={reason} disabled={busy}
                    onChange={(event) => setReason(event.target.value)} />
                </label>
                <button className="text-button" type="button" disabled={busy} onClick={() => setAction(undefined)}>取消</button>
                <PressButton className="button button-small button-danger" disabled={busy || !reason.trim()}
                  onPress={() => decide(row, 'reject')}>确认退回</PressButton>
              </>
            ) : action === 'delete' ? (
              <>
                <p role="alert">{row.replies ? `同时删除下方 ${count(row.replies)} 条回复，无法撤销。` : '删除后无法撤销。'}</p>
                <button className="text-button" type="button" disabled={busy} onClick={() => setAction(undefined)}>取消</button>
                <PressButton className="button button-small button-danger" disabled={busy}
                  onPress={() => decide(row, 'delete')}>确认删除</PressButton>
              </>
            ) : (
              <>
                {status === 'pending' && <>
                  <PressButton className="button" aria-keyshortcuts="a" disabled={busy || !row.visible}
                    onPress={() => decide(row, 'approve')}>通过</PressButton>
                  <button className="button button-quiet" aria-keyshortcuts="r" type="button" disabled={busy}
                    onClick={() => { setAction('reject'); setReason(''); }}>退回</button>
                </>}
                <button className="text-button" type="button" disabled={busy}
                  onClick={() => setAction('delete')}>删除</button>
              </>
            )}
          </div>
        </article>
      )}
    </section>
  );
}

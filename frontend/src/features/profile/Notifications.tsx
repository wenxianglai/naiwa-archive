import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { Inbox, MessageItem, NotificationCategory } from '../../../naiwa';
import { Icon } from '../../components/Icon';
import { Thumbnail } from '../../components/Thumbnail';
import { avatarOf, getAccount } from '../../data/account';
import { api, explain } from '../../data/api';
import { getInbox, markRead, refreshUnread, setUnread, useUnread } from '../../data/notifications';
import { publicFace } from '../../data/publicProfiles';
import { codeOf } from '../../data/pictures';
import '../../styles/notifications.css';
import { HistorySkeleton } from './HistorySkeleton';

const clock = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

const categories = [
  { id: 'all', label: '全部', empty: '还没有消息' },
  { id: 'likes', label: '点赞', empty: '还没有收到赞' },
  { id: 'comments', label: '评论和回复', empty: '还没有收到评论或回复' },
  { id: 'reviews', label: '审核结果', empty: '还没有审核结果' },
] as const;

const actions: Record<MessageItem['kind'], string> = {
  reply: '回复了你',
  submission: '评论了你的投稿',
  submission_like: '赞了你的投稿',
  comment_like: '赞了你的评论',
  reply_like: '赞了你的回复',
  submission_review: '投稿',
  comment_review: '评论',
  reply_review: '回复',
};

function MessageFace({ item }: { item: MessageItem }) {
  if ('outcome' in item) {
    return (
      <span className="inbox-face inbox-review" data-outcome={item.outcome}>
        <Icon name={item.outcome === 'approved' ? 'check' : 'info'} />
      </span>
    );
  }
  if (!item.author) return <span className="inbox-face inbox-anonymous"><Icon name="heart-filled" /></span>;
  const face = item.kind === 'reply' || item.kind === 'submission'
    ? (item.author.has_custom_avatar ? api.commentAvatar(item.comment_id) : avatarOf(item.author))
    : publicFace(item.author);
  return <img className="inbox-face" src={face} alt="" loading="lazy" />;
}

export function Notifications({ owner }: { owner: number }) {
  const [params, setParams] = useSearchParams();
  const selected = categories.find((item) => item.id === params.get('category')) ?? categories[0];
  const category = selected.id;
  const unreadOnly = params.get('unread_only') === 'true';
  const [box, setBox] = useState<Inbox>();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const unread = useUnread();
  const version = useRef(0);

  function filter(next: NotificationCategory, only: boolean) {
    if (next === category && only === unreadOnly) return;
    const search = new URLSearchParams(params);
    if (next === 'all') search.delete('category');
    else search.set('category', next);
    if (only) search.set('unread_only', 'true');
    else search.delete('unread_only');
    setParams(search, { replace: true });
  }

  async function load(before?: number) {
    const run = ++version.current;
    setBusy(true);
    setProblem('');
    try {
      const next = await getInbox({ before, category, unread_only: unreadOnly });
      if (run !== version.current || owner !== getAccount()?.id || next.user_id !== owner) return;
      if (category === 'all') setUnread(owner, next.unread);
      setBox((last) => before && last ? { ...next, data: [...last.data, ...next.data] } : next);
    } catch (error) {
      if (run === version.current) setProblem(explain(error));
    } finally {
      if (run === version.current) setBusy(false);
    }
  }

  useEffect(() => {
    document.title = '奶蛙档案馆 — 消息通知';
    setBox(undefined);
    void load();
    return () => { version.current++; };
  }, [owner, category, unreadOnly]);

  async function markAll() {
    const through = box?.data[0]?.id;
    if (!through || busy) return;
    const run = ++version.current;
    setBusy(true);
    setProblem('');
    try {
      await markRead({ through, category });
      if (owner !== getAccount()?.id) return;
      if (category !== 'all' || run !== version.current) void refreshUnread();
      if (run === version.current) await load();
    } catch (error) {
      if (run !== version.current) return;
      setProblem(explain(error));
      setBusy(false);
    }
  }

  async function open(item: MessageItem) {
    if (item.read) return;
    const run = version.current;
    try {
      await markRead({ id: item.id });
      if (run !== version.current) return;
      setBox((current) => current && ({
        ...current, unread: Math.max(0, current.unread - 1),
        data: unreadOnly ? current.data.filter((row) => row.id !== item.id)
          : current.data.map((row) => row.id === item.id ? { ...row, read: true } : row),
      }));
    } catch (error) {
      if (run === version.current) setProblem(explain(error));
    } finally {
      void refreshUnread();
    }
  }

  return (
    <section className="inbox" aria-label="站内消息">
      <div className="inbox-heading">
        <Link className="inbox-back" to="/profile" aria-label="返回我的"><Icon name="chevron-left" /></Link>
        <h1 className="headline-md">消息通知</h1>
        <button type="button" className="label-lg" disabled={busy} onClick={() => load()}>刷新</button>
      </div>
      <div className="inbox-categories" role="group" aria-label="消息分类">
        {categories.map(({ id, label }) => (
          <button key={id} type="button" className="label-lg" aria-pressed={category === id}
            onClick={() => filter(id, unreadOnly)}>{label}</button>
        ))}
      </div>
      <div className="inbox-tools label-lg">
        <label>
          <input type="checkbox" checked={unreadOnly} onChange={(e) => filter(category, e.target.checked)} />
          只看未读
        </label>
        <span role="status" className="number">{box && `${box.unread} 条未读`}</span>
        <button type="button" disabled={busy || !box?.unread || !box.data.length} onClick={markAll}>
          {category === 'all' ? '全部已读' : '本类全部已读'}
        </button>
      </div>
      {problem && <p role="alert" className="notice-text">{problem}</p>}
      {box && category === 'all' && unread !== box.unread && !busy && (
        <button type="button" className="inbox-refresh label-lg" onClick={() => load()}>消息有更新，点击刷新</button>
      )}
      {box && !box.data.length && !busy && (
        <div className="inbox-empty" role="status">
          <Icon name={unreadOnly ? 'check' : category === 'likes' ? 'heart-filled' : 'comment'} />
          <h2 className="title-md">{unreadOnly ? '没有未读消息' : selected.empty}</h2>
          {unreadOnly ? (
            <button type="button" className="inbox-refresh label-lg" onClick={() => filter(category, false)}>显示已读消息</button>
          ) : category === 'all' && <p className="body-md">审核结果和收到的赞、评论、回复都会显示在这里。</p>}
        </div>
      )}
      {box?.data.map((item) => {
        const code = item.meme_id === null ? '' : codeOf(item.meme_id);
        const link = item.kind === 'submission_review' && item.meme_id === null
          ? `/profile?tab=submissions&submission=${item.submission_id}`
          : `/picture/${code}` + (item.comment_id === null ? '' : `?comment=${item.comment_id}`);
        const title = item.kind === 'submission_review' ? `投稿 #${item.submission_id}` : code;
        return (
          <Link key={item.id} className="inbox-row" data-unread={!item.read || undefined}
            to={link} onClick={() => void open(item)}>
            <MessageFace item={item} />
            <div className="inbox-copy">
              <p className="body-md">
                {'outcome' in item
                  ? <strong>你的{actions[item.kind]}{item.outcome === 'approved' ? '已通过审核' : '已退回'}</strong>
                  : <><strong>{item.author?.nickname ?? '有人'}</strong> {actions[item.kind]}</>}
              </p>
              <p className="inbox-text body-lg">{item.text ?? item.name ?? title}</p>
              {'reason' in item && item.reason && <p className="inbox-reason body-md">退回原因 · {item.reason}</p>}
              <div className="inbox-meta">
                {!item.read && <span>未读</span>}
                <time className="number" dateTime={item.created_at}>{clock.format(new Date(item.created_at))}</time>
                {item.text && <span>{item.name || code}</span>}
              </div>
            </div>
            {item.meme_id !== null && (
              <div className="inbox-thumb"><Thumbnail src={api.image(item.meme_id, 320)} alt={code} loading="lazy" /></div>
            )}
          </Link>
        );
      })}
      {busy && (!box ? <HistorySkeleton messages /> : <p className="inbox-status body-md" role="status">正在加载消息…</p>)}
      {!busy && box?.next_before && (
        <button type="button" className="inbox-refresh label-lg" onClick={() => load(box.next_before!)}>加载更多</button>
      )}
    </section>
  );
}

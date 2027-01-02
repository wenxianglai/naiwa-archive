import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Icon, type IconName } from '../../../components/Icon';
import { Dialog, DialogHeader } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { api, imageOf, submissionImageOf, type AccountEvent, type AccountFeature, type User } from '../../data/api';
import { codeOf, recentTime } from '../../format';
import { activityName, readStatus } from '../../data/status';
import { say } from '../../messages';
import { UserProfile } from './UserDetails';

const features = [
  ['comment', '评论', 'comment'], ['submit', '投稿', 'upload'], ['like', '点赞', 'thumb-up'],
  ['save', '收藏', 'star'], ['name', '改名字', 'pencil'], ['avatar', '换头像', 'person'],
] as const satisfies readonly [AccountFeature, string, IconName][];
const kinds = { all: '全部', comment: '评论', like: '点赞', submit: '投稿' };
const states = { pending: '待审核', approved: '已通过', accepted: '已收录', rejected: '已退回' };
type Filter = keyof typeof kinds;
type Decision = 'ban' | 'unban' | readonly AccountEvent[];

export function restrictionText(user: User) {
  if (user.restrictions?.includes('ban')) return '已封禁';
  const names = features.filter(([key]) => user.restrictions?.includes(key)).map(([, name]) => name);
  if (names.length > 2) return `关了 ${names.length} 项功能`;
  return names.length ? '不能' + names.join('、') : '';
}

function EventBody({ event }: { event: AccountEvent }) {
  const { kind, picture, id, title, at, status } = event;
  const image = picture ? imageOf(picture) : status === 'pending' ? submissionImageOf(id, true) : null;
  const icon = kind === 'like' ? 'thumb-up-filled' : kind === 'comment' ? 'comment' : 'upload';
  const body = <>
    <span>{image ? <img src={image} alt="" /> : <span className="event-placeholder" />}<Icon name={icon} /></span>
    <div>
      <small>{kinds[kind]} · {recentTime(at)}{status && ' · ' + states[status]}</small>
      <b>{title || (picture && codeOf(picture))}</b>
    </div>
  </>;
  return picture ? <Link className="liked" to={`/pictures/${codeOf(picture)}`}>{body}</Link>
    : <div className="liked">{body}</div>;
}

export function AccountPanel({ user, update }: { user: User; update: (next: User) => void }) {
  const [filter, setFilter] = useState<Filter>('all');
  const [rows, setRows] = useState<readonly AccountEvent[]>();
  const [version, setVersion] = useState(0);
  const [problem, setProblem] = useState('');
  const [decision, setDecision] = useState<Decision>();
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const activityLabel = activityName.use();
  const banned = user.restrictions?.includes('ban');
  const title = decision === 'ban' ? '封禁账号' : decision === 'unban' ? '解除封禁' : '删除动态';

  useEffect(() => {
    let active = true;
    setRows(undefined);
    setProblem('');
    api.accountEvents(user.id, filter).then(
      (events) => { if (active) setRows(events); },
      (error: Error) => { if (active) setProblem(error.message); },
    );
    return () => { active = false; };
  }, [filter, user.id, version]);

  async function change(feature: AccountFeature, disabled: boolean, message: string) {
    setBusy(true);
    try {
      const restrictions = await api.restrict(user, feature, disabled);
      update({ ...user, restrictions });
      dialog.current?.close();
      say(`「${user.username}」${message}`);
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (!decision) return;
    if (decision === 'ban' || decision === 'unban') {
      return change('ban', decision === 'ban', decision === 'ban' ? '已封禁' : '已解除封禁');
    }
    setBusy(true);
    try {
      const result = await api.removeEvents(user.id, decision);
      update({ ...user, likes: Math.max(0, user.likes - decision.filter((row) => row.kind === 'like').length) });
      dialog.current?.close();
      setRows(undefined);
      setVersion((n) => n + 1);
      if (decision.some((row) => row.kind === 'comment' && row.status === 'pending')) {
        void readStatus().catch(() => {});
      }
      say(`已删除 ${result.count} 条动态`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <aside className="user account-panel" aria-label="用户详情">
      <UserProfile user={user} />
      <section aria-label="近期动态">
        <div className="user-activity">
          <h3 className="title-small">动态</h3>
          <div role="group" aria-label="动态类型">
            {(Object.keys(kinds) as Filter[]).map((key) => (
              <button key={key} type="button" aria-pressed={filter === key}
                onClick={() => { if (key !== filter) { setRows(undefined); setFilter(key); } }}>{kinds[key]}</button>
            ))}
          </div>
        </div>
        {problem ? <p role="alert">{problem} <button type="button" onClick={() => setVersion(version + 1)}>重试</button></p>
          : !rows ? <p role="status">正在读取…</p>
          : !rows.length ? <p className="muted">还没有{filter === 'all' ? '动态' : kinds[filter]}</p>
          : rows.map((row) => (
            <div className="account-event" key={row.kind + row.id}>
              <EventBody event={row} />
              <button type="button" aria-label={`删除这条${kinds[row.kind]}动态`} onClick={() => setDecision([row])}>
                <Icon name="delete" />
              </button>
            </div>
          ))}
        <div className="event-actions">
          <Link className="text-button" to={`/activity?user=${user.id}`}>查看{activityLabel}</Link>
          {rows && rows.length > 1 && <button type="button" className="remove-shown" onClick={() => setDecision(rows)}>
            删除这 {rows.length} 条
          </button>}
        </div>
      </section>
      <section aria-label="功能">
        <h3 className="title-small">功能</h3>
        <div className="account-features">
          {features.map(([key, name, icon]) => {
            const off = user.restrictions?.includes(key) ?? false;
            return <PressButton key={key} role="switch" disabled={busy || banned} aria-checked={!off && !banned}
              aria-label={name} onPress={() => change(key, !off, (off ? '又可以' : '不能') + name + '了')}>
              <Icon name={icon} />{name}<i aria-hidden="true" />
            </PressButton>;
          })}
        </div>
        <p className="muted">{banned ? '账号已封禁。解封后恢复原来的功能设置。'
          : '图片点赞也会加入收藏，需同时开启两项。评论点赞只需开启点赞。'}</p>
        <button type="button" className="button account-ban" disabled={busy}
          onClick={() => setDecision(banned ? 'unban' : 'ban')}>
          <Icon name="shield" />{banned ? '解除封禁' : '封禁账号'}
        </button>
      </section>
      {decision && <Dialog ref={dialog} className="dialog account-confirm" aria-label={title}
        onClosed={() => setDecision(undefined)}>
        <DialogHeader icon="users">{title}</DialogHeader>
        <div className="dialog-body">
          <b>{user.username} #{user.id}</b>
          {decision === 'ban' ? <p>所有设备将立即退出，解封前无法登录。已有内容会保留。</p>
            : decision === 'unban' ? <p>该账号可以重新登录。之前关闭的功能仍会保持关闭。</p>
            : <>
              <p>确定删除选中的 {decision.length} 条动态吗？此操作无法撤销。</p>
              <ul>{decision.map((row) => (
                <li key={row.kind + row.id}>{kinds[row.kind]} · {row.title || (row.picture && codeOf(row.picture))}</li>
              ))}</ul>
              {decision.some((e) => e.kind === 'comment') && <p>评论会被删除。有回复时请到评论页处理。</p>}
              {decision.some((e) => e.kind === 'like') && <p>图片点赞将被取消，图片也会从该用户的喜欢列表移除。</p>}
              {decision.some((e) => e.kind === 'submit') && <p>投稿只从动态中移除，不影响审核记录和图库图片。</p>}
            </>}
        </div>
        <div className="dialog-foot button-pair">
          <button type="button" data-close className="button button-quiet">取消</button>
          <PressButton className={decision === 'unban' ? 'button' : 'button button-danger'}
            disabled={busy} onPress={confirm}>确认{title}</PressButton>
        </div>
      </Dialog>}
    </aside>
  );
}

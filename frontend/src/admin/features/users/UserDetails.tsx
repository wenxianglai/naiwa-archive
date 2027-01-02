import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Avatar } from '../../components/Avatar';
import type { Action, User } from '../../data/api';
import { api, imageOf } from '../../data/api';
import { Icon } from '../../../components/Icon';
import { nameWith } from '../../data/library';
import { KINDS } from '../activity/activity';
import { activityName } from '../../data/status';
import { codeOf, count, dateOf, recentTime } from '../../format';

export function UserDetails({ user, activity }: { user: User; activity?: readonly Action[] }) {
  const [filter, setFilter] = useState<Action['kind'] | 'all'>('all');
  const events = useMemo(() => activity?.filter((a) => a.user === user.id).reverse() ?? [], [activity, user.id]);
  const choices = KINDS.filter((k) => events.some((a) => a.kind === k.kind));
  const visible = events.filter((a) => filter === 'all' || filter === a.kind).slice(0, 6);
  const [liked, setLiked] = useState<readonly number[] | null>(null);
  const [problem, setProblem] = useState('');

  useEffect(() => {
    if (events.length) return;
    let current = true;
    api.likedBy(user).then(
      (ids) => { if (current) setLiked(ids); },
      (error: Error) => { if (current) setProblem(error.message); },
    );
    return () => { current = false; };
  }, [user, events.length]);

  return (
    <aside className="user" aria-label="用户详情">
      <UserProfile user={user} />
      <div>
        <div className="user-activity">
          <h3 className="title-small">动态</h3>
          {choices.length > 1 ? (
            <div role="group" aria-label="动态类型">
              <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>全部</button>
              {choices.map(({ kind, name }) => (
                <button type="button" key={kind} aria-pressed={filter === kind} onClick={() => setFilter(kind)}>{name}</button>
              ))}
            </div>
          ) : <span className="muted">共 {count(user.likes)} 个赞</span>}
        </div>
        {visible.length > 0 ? visible.map(({ picture, kind, at }, index) => {
          const meta = KINDS.find((k) => k.kind === kind)!;
          return (
            <Link className="liked" key={at + index} to={`/pictures/${codeOf(picture)}`}>
              <span><img src={imageOf(picture)} alt="" /><Icon name={meta.icon} /></span>
              <div><small>{meta.name} · {recentTime(at)}</small><b>{nameWith(picture)}</b></div>
            </Link>
          );
        }) : (
          <>
            {problem && <p role="alert">{problem}</p>}
            {!liked && !problem && <p role="status">正在读取…</p>}
            {liked?.length === 0 && <p className="muted">还没有点赞</p>}
            {liked?.map((id) => (
              <Link className="liked" key={id} to={`/pictures/${codeOf(id)}`}>
                <img src={imageOf(id)} alt="" />
                {nameWith(id)}
              </Link>
            ))}
          </>
        )}
      </div>
      <Link className="text-button" to={`/activity?user=${user.id}`}>
        查看{activityName.use()}
      </Link>
    </aside>
  );
}

export function UserProfile({ user }: { user: User }) {
  return (
    <div className="profile">
      <Avatar className="avatar avatar-large" user={user} />
      <div>
        <h2 className="title-large">{user.username} <small className="muted">#{user.id}</small></h2>
        <p className="muted">
          {dateOf(user.created_at)} 加入 · {user.last_login_at ? `上次登录 ${recentTime(user.last_login_at)}` : '还没有登录过'}
        </p>
      </div>
    </div>
  );
}

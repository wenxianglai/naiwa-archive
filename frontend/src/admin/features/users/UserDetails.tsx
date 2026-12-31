import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Avatar } from '../../components/Avatar';
import type { User } from '../../data/api';
import { api, imageOf } from '../../data/api';
import { activityName } from '../../data/status';
import { codeOf, count, dateOf, timeOf } from '../../format';

export function UserDetails({ user }: { user: User }) {
  const [liked, setLiked] = useState<readonly number[] | null>(null);
  const [problem, setProblem] = useState('');

  useEffect(() => {
    let current = true;
    api.likedBy(user).then(
      (ids) => { if (current) setLiked(ids); },
      (error: Error) => { if (current) setProblem(error.message); },
    );
    return () => { current = false; };
  }, [user]);

  return (
    <aside className="user" aria-label="用户详情">
      <div className="profile">
        <Avatar className="avatar avatar-large" user={user} />
        <div>
          <h2 className="title-large">{user.username} <small className="muted">#{user.id}</small></h2>
          <p className="muted">
            {dateOf(user.created_at)} 加入 · {user.last_login_at ? `上次登录 ${timeOf(user.last_login_at)}` : '还没有登录过'}
          </p>
        </div>
      </div>
      <div>
        <div className="user-activity">
          <h3 className="title-small">最近点赞</h3>
          <span className="muted">共 {count(user.likes)} 个赞</span>
        </div>
        {problem && <p role="alert">{problem}</p>}
        {!liked && !problem && <p role="status">正在读取…</p>}
        {liked?.length === 0 && <p className="muted">还没有点赞</p>}
        {liked?.map((id) => (
          <Link className="liked" key={id} to={`/pictures/${codeOf(id)}`}>
            <img src={imageOf(id)} alt="" />
            {codeOf(id)}
          </Link>
        ))}
      </div>
      <Link className="text-button" to={`/activity?user=${user.id}`}>
        查看{activityName.use()}
      </Link>
    </aside>
  );
}

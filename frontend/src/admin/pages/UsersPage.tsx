// 用户：谁注册了，点了多少赞。官方头像在第二个标签页。昵称和密码只有用户自己能改，账号也只有自己能注销。
import { EmptyPanel } from '../components/EmptyPanel';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { Avatar } from '../components/Avatar';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import type { Action, OfficialAvatar, User } from '../data/api';
import { api, avatarOf } from '../data/api';
import { AvatarDialog } from '../features/users/AvatarDialog';
import { AccountPanel, restrictionText } from '../features/users/AccountPanel';
import { UserDetails } from '../features/users/UserDetails';
import { count, dateOf, recentTime } from '../format';
import { useTitle } from '../hooks';
import { say } from '../messages';
import { useCollectionMotion } from '../useCollectionMotion';

const readUsers = () => Promise.all([api.users(), api.avatars()]);

export function UsersPage() {
  useTitle('用户');
  const { tab } = useParams();
  return (
    <PageData read={readUsers} skeleton={tab === 'avatars' ? 'avatars' : 'users'}>
      {([users, avatars]) => <Users users={users} firstAvatars={avatars} />}
    </PageData>
  );
}

interface UsersProps {
  readonly users: readonly User[];
  readonly firstAvatars: readonly OfficialAvatar[];
}

function Users({ users: initial, firstAvatars }: UsersProps) {
  const [users, setUsers] = useState(initial);
  function update(next: User) {
    setUsers((rows) => rows.map((row) => row.id === next.id ? next : row));
  }
  const isAvatars = useParams().tab === 'avatars';
  const listRef = useCollectionMotion(isAvatars ? '.avatar-card' : '.user-row');
  const navigate = useNavigate();
  const [avatars, setAvatars] = useState(firstAvatars);
  const [params] = useSearchParams();
  const [words, setWords] = useState(params.get('q') ?? '');
  const [avatarQuery, setAvatarQuery] = useState('');
  const [isAdding, setIsAdding] = useState(false);

  const reloadAvatars = async () => setAvatars(await api.avatars());
  // 换标签页时不留历史，所以用 ← 回不到上一个标签页
  const showTab = (address: string) => navigate(address, { replace: true });

  return (
    <main className="page page-users" ref={listRef}>
      <div className="tools">
        <h1 className="title-large">用户</h1>
        <div className="tabs" role="tablist" aria-label="用户">
          <button type="button" role="tab" aria-selected={!isAvatars} onClick={() => showTab('/users')}>
            用户{users.length > 0 && <span className="badge">{count(users.length)}</span>}
          </button>
          <button type="button" role="tab" aria-selected={isAvatars} onClick={() => showTab('/users/avatars')}>
            官方头像{avatars.length > 0 && <span className="badge">{count(avatars.length)}</span>}
          </button>
        </div>
        {isAvatars ? (
          <label className="search">
            <Icon name="search" />
            <input type="search" placeholder="搜索头像名称" aria-label="搜索头像名称"
              value={avatarQuery} onChange={(e) => setAvatarQuery(e.target.value)} />
          </label>
        ) : users.length > 0 && (
          <label className="search">
            <Icon name="search" />
            <input
              id="search"
              type="search"
              placeholder="搜索用户名、#ID"
              aria-label="搜索用户"
              value={words}
              onChange={(event) => setWords(event.target.value)}
            />
          </label>
        )}
      </div>

      {isAvatars ? (
        <Avatars avatars={avatars} query={avatarQuery.trim().toLowerCase()} reload={reloadAvatars} onAdd={() => setIsAdding(true)} />
      ) : (
        <UserTable users={users} update={update} words={words.trim().toLowerCase()} />
      )}

      {isAdding && <AvatarDialog reload={reloadAvatars} onClosed={() => setIsAdding(false)} />}
    </main>
  );
}

interface UserTableProps {
  readonly update: (next: User) => void;
  readonly users: readonly User[];
  readonly words: string;
}

function UserTable({ users, update, words }: UserTableProps) {
  const [chosen, setChosen] = useState<number>();
  const details = useRef<HTMLDivElement>(null);
  const [activity, setActivity] = useState<readonly Action[]>();
  const needsLegacyActivity = users.length > 0 && !users[0]?.restrictions;
  useEffect(() => {
    if (!needsLegacyActivity) return;
    let active = true;
    api.activity().then((actions) => { if (active) setActivity(actions); }).catch(() => {});
    return () => { active = false; };
  }, [needsLegacyActivity]);
  const maximum = useMemo(() => users.reduce((max, user) => Math.max(max, user.likes), 1), [users]);
  const exactId = /^#\d+$/.test(words) ? Number(words.slice(1)) : null;
  const found = users.filter(({ username, id }) => exactId !== null ? id === exactId
    : `${username}#${id}`.toLowerCase().includes(words));

  if (users.length === 0) {
    return <EmptyPanel kind="users">还没有用户</EmptyPanel>;
  }
  if (found.length === 0) {
    return (
      <section className="empty notice-enter" id="not-found">
        <h2 className="title-large">没有找到这个人</h2>
        <p>换个昵称或用户 ID 试试。</p>
      </section>
    );
  }
  const current = found.find((user) => user.id === chosen) ?? found[0]!;
  const today = dateOf(new Date().toISOString());
  return (
    <div className="user-browser" id="found">
      <section aria-label="用户列表">
        <div className="user-head" aria-hidden="true">
          <span>用户</span><span>点赞</span><span>加入时间</span><span>上次登录</span>
        </div>
        {found.map((user) => (
          <button
            className="user-row"
            type="button"
            key={user.id}
            aria-pressed={user === current}
            onClick={() => {
              setChosen(user.id);
              details.current?.focus();
            }}
          >
            <span className="identity">
              <Avatar user={user} />
              <span className="identity-name">
                <span><b>{user.username}</b> <span className="muted">#{user.id}</span></span>
                {restrictionText(user) && <small className="problem">{restrictionText(user)}</small>}
              </span>
            </span>
            <span className="user-likes" aria-label={`${user.likes} 个赞`}>
              {count(user.likes)}<small> 个赞</small>
              <i aria-hidden="true"><i style={{ width: (100 * user.likes / maximum) + '%' }} /></i>
            </span>
            <span className="muted">{dateOf(user.created_at)}</span>
            <span className="muted">
              {user.last_login_at && dateOf(user.last_login_at) === today &&
                <i className="login-today" aria-hidden="true" />}
              {user.last_login_at ? recentTime(user.last_login_at) : '还没有登录过'}
            </span>
          </button>
        ))}
      </section>
      <div ref={details} tabIndex={-1} className="user-details">
        {current.restrictions
          ? <AccountPanel key={current.id} user={current} update={update} />
          : <UserDetails key={current.id} user={current} activity={activity} />}
      </div>
    </div>
  );
}

interface AvatarsProps {
  readonly query: string;
  readonly avatars: readonly OfficialAvatar[];
  readonly reload: () => Promise<void>;
  readonly onAdd: () => void;
}

/** 用户在网站上能选的那些头像 */
function Avatars({ avatars, reload, onAdd, query }: AvatarsProps) {
  if (avatars.length === 0) {
    return (
      <section className="empty" id="no-avatars">
        <h2 className="title-large">还没有头像</h2>
        <p>添加的头像，注册的人就可以在网站上选用。</p>
        <button className="button" type="button" onClick={onAdd}>
          添加头像
        </button>
      </section>
    );
  }

  async function toggle({ id, name, active }: OfficialAvatar) {
    await api.setAvatarActive(id, !active);
    await reload();
    say(`${name} 已${active ? '停用' : '启用'}`, () => api.setAvatarActive(id, active).then(reload));
  }

  const matches = avatars.filter((avatar) => avatar.name.toLowerCase().includes(query));
  return (
    <section aria-label="官方头像">
      <p className="muted">{matches.length ? '停用后别人不能再选，已经在用的人不变。' : '没有找到这个头像，换个名称试试。'}</p>
      <div className="avatar-grid" id="avatars">
        {matches.map((avatar) => (
          <div className="avatar-card" key={avatar.id} data-id={avatar.id} data-active={avatar.active}>
            <span className="avatar avatar-large" aria-hidden="true">
              <img src={avatarOf(avatar.id)} alt="" />
            </span>
            <b>{avatar.name}</b>
            <PressButton className="button button-quiet button-small" onPress={() => toggle(avatar)}>
              {avatar.active ? '停用' : '启用'}
            </PressButton>
          </div>
        ))}
        <button className="avatar-card avatar-add" id="add-avatar" type="button" onClick={onAdd}>
          <Icon name="plus" />
          添加头像
          <small className="muted">JPG 或 PNG</small>
        </button>
      </div>
    </section>
  );
}

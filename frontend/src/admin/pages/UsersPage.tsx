// 用户：谁注册了，点了多少赞。官方头像在第二个标签页。昵称和密码只有用户自己能改，账号也只有自己能注销。
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { Avatar } from '../components/Avatar';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import type { OfficialAvatar, User } from '../data/api';
import { api, avatarOf } from '../data/api';
import { AvatarDialog } from '../features/users/AvatarDialog';
import { UserDialog } from '../features/users/UserDialog';
import { count, dateOf, timeOf } from '../format';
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

function Users({ users, firstAvatars }: UsersProps) {
  const isAvatars = useParams().tab === 'avatars';
  const listRef = useCollectionMotion(isAvatars ? '.avatar-card' : 'tbody > tr');
  const navigate = useNavigate();
  const [avatars, setAvatars] = useState(firstAvatars);
  const [words, setWords] = useState('');
  const [open, setOpen] = useState<{ user: User; liked: readonly number[] } | null>(null);
  const [isAdding, setIsAdding] = useState(false);

  const openUser = async (user: User) => setOpen({ user, liked: await api.likedBy(user) });
  const reloadAvatars = async () => setAvatars(await api.avatars());
  // 换标签页时不留历史，所以用 ← 回不到上一个标签页
  const showTab = (address: string) => navigate(address, { replace: true });

  return (
    <main className="page page-users" ref={listRef}>
      <div className="tools">
        <div className="tabs" role="tablist" aria-label="用户">
          <button type="button" role="tab" aria-selected={!isAvatars} onClick={() => showTab('/users')}>
            用户<span className="badge">{count(users.length)}</span>
          </button>
          <button type="button" role="tab" aria-selected={isAvatars} onClick={() => showTab('/users/avatars')}>
            官方头像<span className="badge">{count(avatars.length)}</span>
          </button>
        </div>
        {isAvatars ? (
          <button className="button button-small" type="button" id="add-avatar" onClick={() => setIsAdding(true)}>
            添加头像
          </button>
        ) : (
          <label className="search">
            <Icon name="search" />
            <input
              id="search"
              type="search"
              placeholder="搜索用户名、ID"
              aria-label="搜索用户"
              value={words}
              onChange={(event) => setWords(event.target.value)}
            />
          </label>
        )}
      </div>

      {isAvatars ? (
        <Avatars avatars={avatars} reload={reloadAvatars} onAdd={() => setIsAdding(true)} />
      ) : (
        <UserTable users={users} words={words.trim().toLowerCase()} onOpen={openUser} />
      )}

      {open && <UserDialog user={open.user} liked={open.liked} onClosed={() => setOpen(null)} />}
      {isAdding && <AvatarDialog reload={reloadAvatars} onClosed={() => setIsAdding(false)} />}
    </main>
  );
}

interface UserTableProps {
  readonly users: readonly User[];
  readonly words: string;
  readonly onOpen: (user: User) => Promise<void>;
}

function UserTable({ users, words, onOpen }: UserTableProps) {
  // 网站上显示的是 用户名#ID，所以这样搜也找得到
  const found = users.filter(({ username, id }) => `${username}#${id}`.toLowerCase().includes(words));

  if (users.length === 0) {
    return (
      <section className="empty" id="nobody">
        <h2 className="title-large">还没有人注册</h2>
        <p>有人在网站上注册以后，会出现在这里。</p>
      </section>
    );
  }
  if (found.length === 0) {
    return (
      <section className="empty notice-enter" id="not-found">
        <h2 className="title-large">没有找到这个人</h2>
        <p>换个用户名或 ID 试试。</p>
      </section>
    );
  }
  return (
    <div className="scroll" id="found">
      <table className="table users">
        <thead>
          <tr>
            <th scope="col">用户</th>
            <th scope="col">点赞</th>
            <th scope="col">加入时间</th>
            <th scope="col">上次登录</th>
          </tr>
        </thead>
        <tbody id="rows">
          {found.map((user) => (
            <tr key={user.id} data-id={user.id}>
              <th scope="row">
                <PressButton className="row-button" onPress={() => onOpen(user)}>
                  <Avatar user={user} />
                  <span>
                    <b>{user.username}</b>
                    <small>#{user.id}</small>
                  </span>
                </PressButton>
              </th>
              <td className="number">{count(user.likes)}</td>
              <td className="number muted">{dateOf(user.created_at)}</td>
              <td className="number muted">{user.last_login_at ? timeOf(user.last_login_at) : '还没有登录过'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface AvatarsProps {
  readonly avatars: readonly OfficialAvatar[];
  readonly reload: () => Promise<void>;
  readonly onAdd: () => void;
}

/** 用户在网站上能选的那些头像 */
function Avatars({ avatars, reload, onAdd }: AvatarsProps) {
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

  return (
    <div className="avatar-grid" id="avatars">
      {avatars.map((avatar) => (
        <div className="avatar-card" key={avatar.id} data-id={avatar.id} data-active={avatar.active}>
          <span className="avatar avatar-large" aria-hidden="true">
            <img src={avatarOf(avatar.id)} alt="" />
          </span>
          <b>{avatar.name}</b>
          {!avatar.active && <small className="muted">已停用</small>}
          <PressButton className="button button-quiet button-small" onPress={() => toggle(avatar)}>
            {avatar.active ? '停用' : '启用'}
          </PressButton>
        </div>
      ))}
    </div>
  );
}

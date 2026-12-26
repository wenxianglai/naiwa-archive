// 用户详情：最近点赞了什么。从这里可以去看动态，也可以删除账号。
import { useRef } from 'react';
import { Link } from 'react-router-dom';
import { Avatar } from '../../components/Avatar';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import type { User } from '../../data/api';
import { api, imageOf } from '../../data/api';
import { codeOf, count, dateOf, timeOf } from '../../format';
import { say } from '../../messages';

interface UserDialogProps {
  readonly user: User;
  /** 最近点赞的图片的编号，最多三张 */
  readonly liked: readonly number[];
  readonly onDeleted: () => void;
  readonly onClosed: () => void;
}

export function UserDialog({ user, liked, onDeleted, onClosed }: UserDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const name = `「${user.username}#${user.id}」`;

  async function deleteUser() {
    if (!window.confirm(`确定要删除用户${name}吗？该操作无法撤销，Ta 的点赞也会一并移除。`)) return;
    await api.deleteUser(user);
    dialogRef.current?.close();
    onDeleted();
    say(`已删除${name}`);
  }

  return (
    <Dialog className="dialog" aria-labelledby="user-title" ref={dialogRef} onClosed={onClosed}>
      <div className="dialog-head">
        <h2 id="user-title">用户详情</h2>
        <CloseButton />
      </div>
      <div className="dialog-body user">
        <div className="profile">
          <Avatar className="avatar avatar-large" user={user} />
          <div>
            <h3 className="title-large">{user.username}</h3>
            <p className="muted number">#{user.id}</p>
          </div>
        </div>
        <dl className="facts">
          <dt>点赞</dt>
          <dd>{count(user.likes)}</dd>
          <dt>加入时间</dt>
          <dd>{dateOf(user.created_at)}</dd>
          <dt>上次登录</dt>
          <dd>{user.last_login_at ? timeOf(user.last_login_at) : '还没有登录过'}</dd>
        </dl>
        {liked.length > 0 && (
          <div>
            <span className="label">最近点赞</span>
            <div className="liked">
              {liked.map((id) => (
                <img key={id} src={imageOf(id)} alt={codeOf(id)} />
              ))}
            </div>
          </div>
        )}
        <div className="user-actions">
          <Link className="button button-quiet button-small" to={`/activity?user=${user.id}`}>
            查看动态
          </Link>
          <PressButton className="button button-danger button-small" onPress={deleteUser}>
            删除账号
          </PressButton>
        </div>
      </div>
    </Dialog>
  );
}

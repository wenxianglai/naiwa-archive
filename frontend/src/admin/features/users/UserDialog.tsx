// 用户详情：最近点赞了什么。从这里可以去看这个人的动态。
import { useRef } from 'react';
import { Link } from 'react-router-dom';
import { Avatar } from '../../components/Avatar';
import { CloseButton, Dialog } from '../../components/Dialog';
import type { User } from '../../data/api';
import type { api } from '../../data/api';
import { LibraryCover } from '../../components/LibraryCover';
import { activityName } from '../../data/status';
import { codeOf, count, dateOf, timeOf } from '../../format';

interface UserDialogProps {
  readonly user: User;
  /** 最近点赞的图片的编号，最多三张 */
  readonly liked: Awaited<ReturnType<typeof api.likedBy>>;
  readonly onClosed: () => void;
}

export function UserDialog({ user, liked, onClosed }: UserDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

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
              {liked.map((picture) => {
                const id = typeof picture === 'number' ? picture : picture.id;
                return <LibraryCover key={id} picture={picture} alt={codeOf(id)} />;
              })}
            </div>
          </div>
        )}
        <div>
          <Link className="button button-quiet button-small" to={`/activity?user=${user.id}`}>
            查看{activityName.use()}
          </Link>
        </div>
      </div>
    </Dialog>
  );
}

// 图片详情里的评论：标题、排序、写评论的框和评论列表
import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { LoginErrand } from '../../components/LoginPrompt';
import { avatarOf, useAccount } from '../../data/account';
import { countLikes, deleteComment, useComments, writeComment, type PictureComment } from '../../data/comments';
import type { PictureItem } from '../../data/pictures';
import { CommentForm } from './CommentForm';
import { CommentThread } from './CommentThread';
import { useCommentMotion } from './useCommentMotion';

interface Order {
  readonly by: 'hot' | 'new';
  /** 选排序时每条评论有几个赞。后来点的不算，不然评论会从手指下面跑掉 */
  readonly likes: ReadonlyMap<string, number>;
}

function orderBy(by: Order['by'], comments: readonly PictureComment[]): Order {
  return { by, likes: new Map(comments.map((comment) => [comment.id, countLikes(comment)])) };
}

/** 自己写的总在最前面 */
function putInOrder(
  threads: readonly PictureComment[],
  { by, likes }: Order,
  ownId: number | undefined,
): readonly PictureComment[] {
  const rankOf = ({ id, author }: PictureComment) => {
    if (author.id === ownId) return Number.MAX_VALUE;
    return by === 'hot' ? (likes.get(id) ?? 0) : 0;
  };
  return [...threads].sort((a, b) => rankOf(b) - rankOf(a) || b.writtenAt - a.writtenAt);
}

const errand: LoginErrand = { steps: 1 };

export function Comments({ picture }: { picture: PictureItem }) {
  const account = useAccount();
  const comments = useComments(picture);
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const [order, setOrder] = useState(() => orderBy('hot', comments));
  const [answered, setAnswered] = useState<PictureComment | null>(null); // 正在回复哪一条，同时只有一个回复框

  const threads = putInOrder(comments.filter(({ parentId }) => parentId === null), order, account?.id);
  const listRef = useCommentMotion(threads);

  function handleDelete(commentId: string) {
    deleteComment(commentId);
    headingRef.current?.focus({ preventScroll: true }); // 按钮和评论一起消失了，用键盘的人从标题接着走
  }

  return (
    <section className="comments" aria-label="评论">
      <div className="comments-head">
        <h2 ref={headingRef} tabIndex={-1}>
          评论
        </h2>
        <span className="comments-count body-md number">{comments.length}</span>
        <div className="comments-order">
          <button type="button" aria-pressed={order.by === 'hot'} onClick={() => setOrder(orderBy('hot', comments))}>
            最热
          </button>
          <button type="button" aria-pressed={order.by === 'new'} onClick={() => setOrder(orderBy('new', comments))}>
            最新
          </button>
        </div>
      </div>

      <div className="comments-write">
        <img className="comment-avatar" src={avatarOf(account)} alt="" />
        {account ? (
          <CommentForm
            about={picture.id}
            label="写评论"
            placeholder="说点什么"
            onSend={(text) => writeComment({ pictureId: picture.id, parentId: null, replyTo: null, text })}
          />
        ) : (
          <Link className="comments-login" to="/login" state={errand}>
            登录以后就能评论
            <span className="label-lg">登录</span>
          </Link>
        )}
      </div>

      <div className="comments-list" ref={listRef}>
        {threads.length === 0 && <p className="comments-empty notice-enter">还没有评论</p>}
        {threads.map((thread) => (
          <CommentThread
            key={thread.id}
            thread={thread}
            replies={comments.filter(({ parentId }) => parentId === thread.id)}
            answered={account ? answered : null}
            onAnswer={setAnswered}
            onDelete={handleDelete}
          />
        ))}
      </div>
    </section>
  );
}

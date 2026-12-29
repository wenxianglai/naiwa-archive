// 图片详情里的评论：标题、排序、写评论的框和评论列表
import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { LoginErrand } from '../../components/LoginPrompt';
import { Bone, LoadingStatus } from '../../components/Skeleton';
import { avatarOf, useAccount } from '../../data/account';
import { authorOf, countLikes, deleteComment, useComments, vote, writeComment, type PictureComment } from '../../data/comments';
import { isDemo } from '../../data/samples';
import { useDiscussion } from '../../data/useDiscussion';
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

function CommentSkeleton() {
  return (
    <>
      <LoadingStatus>正在加载评论…</LoadingStatus>
      <div className="skeleton" aria-hidden="true">
        {['68%', '89%', '50%'].map((width) => (
          <div className="comment-thread" key={width}>
            <div className="comment">
              <span className="comment-avatar sk" />
              <div className="comment-body">
                <Bone width={84} />
                <Bone width={width} height={15} />
                <Bone width={128} height={10} />
              </div>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

export function Comments({ picture }: { picture: PictureItem }) {
  const account = useAccount();
  const [params] = useSearchParams();
  const raw = params.get('comment') ?? '';
  const valid = isDemo ? /^sample-\d+-\d+(-\d+)?$/.test(raw) : /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw));
  const target = valid ? raw : undefined;
  return <Discussion key={`${account?.id ?? 'guest'}-${target}`} picture={picture} target={target} />;
}

function Discussion({ picture, target }: { picture: PictureItem; target?: string }) {
  const account = useAccount();
  const samples = useComments(picture);
  const live = useDiscussion(picture.id, target && !isDemo ? Number(target) : undefined);
  const comments = isDemo ? samples : live.comments;
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const [order, setOrder] = useState(() => orderBy('hot', comments));
  const [answered, setAnswered] = useState<PictureComment | null>(null); // 正在回复哪一条，同时只有一个回复框

  const roots = comments.filter(({ parentId }) => parentId === null);
  const threads = isDemo ? putInOrder(roots, order, account?.id) : roots;
  const by = isDemo ? order.by : live.order;
  const listRef = useCommentMotion(threads);
  const waiting = live.loading && comments.length === 0;
  const located = useRef(false);
  const match = target && comments.find((row) => row.id === target && row.real?.status !== 'pending');
  const missing = target && !live.loading && !live.error && !match;

  // 等首批评论和折叠的回复渲染完再定位。翻页、投票或回到标签页时保留阅读位置。
  useEffect(() => {
    if (!target || located.current || live.loading || live.error) return;
    const frame = requestAnimationFrame(() => {
      const element = document.getElementById(missing ? 'comment-missing' : `comment-${target}`);
      if (!element) return;
      located.current = true;
      element.focus({ preventScroll: true });
      element.scrollIntoView({ block: element.offsetHeight > window.innerHeight * .7 ? 'start' : 'center', behavior: 'instant' });
    });
    return () => cancelAnimationFrame(frame);
  }, [target, live.loading, live.error, missing]);

  function sort(next: Order['by']) {
    if (isDemo) setOrder(orderBy(next, comments));
    else void live.read(next);
  }

  async function send(text: string, target?: PictureComment) {
    if (!isDemo) return live.send(text, target);
    writeComment({
      pictureId: picture.id,
      parentId: target ? target.parentId ?? target.id : null,
      replyTo: target?.parentId ? authorOf(target, account).display_name : null,
      text,
    });
  }

  async function handleDelete(commentId: string) {
    if (isDemo) deleteComment(commentId);
    else if (!await live.remove(commentId)) return;
    if (answered?.id === commentId || answered?.parentId === commentId) setAnswered(null);
    headingRef.current?.focus({ preventScroll: true }); // 按钮和评论一起消失了，用键盘的人从标题接着走
  }

  return (
    <section className="comments" aria-label="评论">
      <div className="comments-head">
        <h2 ref={headingRef} tabIndex={-1}>
          评论
        </h2>
        {waiting ? (
          <span className="comments-count skeleton"><Bone width={24} /></span>
        ) : <span className="comments-count body-md number">{isDemo ? comments.length : live.total}</span>}
        <div className="comments-order">
          <button type="button" aria-pressed={by === 'hot'} onClick={() => sort('hot')}>
            最热
          </button>
          <button type="button" aria-pressed={by === 'new'} onClick={() => sort('new')}>
            最新
          </button>
        </div>
      </div>

      {missing && <p className="comment-notice" id="comment-missing" tabIndex={-1}>这条评论已删除或暂不可见。</p>}
      <div className="comments-write">
        <img className="comment-avatar" src={avatarOf(account)} alt="" />
        {account ? (
          <CommentForm
            about={picture.id}
            label="写评论"
            placeholder="说点什么"
            onSend={send}
          />
        ) : (
          <Link className="comments-login" to="/login" state={errand}>
            登录以后就能评论
            <span className="label-lg">登录</span>
          </Link>
        )}
      </div>

      {live.error && <p className="comment-notice" role="alert">{live.error}
        <button type="button" className="comment-reload" onClick={() => sort(by)}>重新加载</button>
      </p>}
      <div className="comments-list" ref={listRef}>
        {waiting && <CommentSkeleton />}
        {threads.length === 0 && !live.loading && !live.error && <p className="comments-empty notice-enter">还没有评论</p>}
        {threads.map((thread) => (
          <CommentThread
            key={thread.id}
            thread={thread}
            target={match ? match.id : undefined}
            replies={comments.filter(({ parentId }) => parentId === thread.id)}
            answered={account ? answered : null}
            onAnswer={setAnswered}
            onDelete={handleDelete}
            onSend={send}
            onVote={isDemo ? vote : live.vote}
          />
        ))}
      </div>
      {live.loading && !waiting && <p className="comment-notice" role="status">正在加载评论…</p>}
      {!live.loading && live.more && <button type="button" className="comment-reload" onClick={live.more}>加载更多评论</button>}
    </section>
  );
}

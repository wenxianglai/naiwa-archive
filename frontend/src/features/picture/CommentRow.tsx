// 一条评论，或者一条回复。评论下面的回复和回复框是 children
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { askToLogIn, avatarOf, useAccount } from '../../data/account';
import { authorOf, countLikes, reportSample, type PictureComment, type Vote } from '../../data/comments';
import { api } from '../../data/api';
import { CommentMenu } from './CommentMenu';

/** 例如 2026-12-25 09:30 */
function describeTime(time: number): string {
  const date = new Date(time);
  const two = (value: number) => String(value).padStart(2, '0');
  const day = [date.getFullYear(), two(date.getMonth() + 1), two(date.getDate())].join('-');
  return `${day} ${two(date.getHours())}:${two(date.getMinutes())}`;
}

interface CommentRowProps {
  readonly comment: PictureComment;
  readonly located: boolean;
  /** 点了“回复” */
  readonly onAnswer: (comment: PictureComment) => void;
  readonly onDelete: (commentId: string) => void;
  readonly onVote: (comment: PictureComment, choice: Vote) => void;
  readonly children?: ReactNode;
}

export function CommentRow({ comment, located, onAnswer, onDelete, onVote, children }: CommentRowProps) {
  const { id, parentId, replyTo, text, writtenAt, votes, sample, real } = comment;
  const account = useAccount();
  const author = authorOf(comment, account);
  const likes = countLikes(comment);
  const myVote = real ? real.vote : account ? votes[account.id] : undefined;
  const published = !real || real.status === 'approved';
  const isReply = parentId !== null;
  const to = sample ? `/user/${sample.handle}` :
    real && account?.id !== author.id ? `/user/${author.id}` : '/profile';
  const face = real?.author.has_custom_avatar ? api.commentAvatar(real.id) : sample?.face ?? avatarOf(author);
  const state = { fromPicture: comment.pictureId, fromComment: !!real };
  const name = <Link className="comment-author" to={to} state={state}>{author.display_name}</Link>;

  function handleAnswer() {
    if (account) onAnswer(comment);
    else askToLogIn('comment');
  }

  return (
    <div className="comment">
      <Link className="comment-person" to={to} state={state} aria-label={`查看${author.display_name}的主页`}>
        <img className="comment-avatar" src={face} loading="lazy" alt="" />
      </Link>
      <div className="comment-body">
        {!isReply && <p>{name}</p>}
        <p className="comment-text" id={`comment-${id}`} tabIndex={located ? -1 : undefined} data-located={located || undefined}>
          {isReply && name}
          {replyTo && <span className="comment-reply-to">回复 {replyTo}</span>}
          {text}
        </p>
        {real?.status === 'rejected' && real.reason && (
          <p className="comment-notice comment-reason">退回原因 · {real.reason}</p>
        )}
        <div className="comment-foot number">
          <span>{describeTime(writtenAt)}</span>
          {!published && <span className="comment-review">{real.status === 'pending' ? '待审核' : '未通过'} · 仅自己可见</span>}
          <div className="comment-actions">
            {published && <>
              <button
                className="comment-action"
                type="button"
                aria-label={likes > 0 ? `赞，${likes}` : '赞'}
                aria-pressed={myVote === 'up'}
                onClick={() => onVote(comment, 'up')}
              >
                <Icon name={myVote === 'up' ? 'thumb-up-filled' : 'thumb-up'} />
                {likes > 0 && likes}
              </button>
              <button
                className="comment-action"
                type="button"
                aria-label="踩"
                aria-pressed={myVote === 'down'}
                onClick={() => onVote(comment, 'down')}
              >
                <Icon name={myVote === 'down' ? 'thumb-down-filled' : 'thumb-down'} />
              </button>
              <button className="comment-action" type="button" onClick={handleAnswer}>
                回复
              </button>
            </>}
            {account?.id === author.id && <CommentMenu choice="删除" onChoose={() => onDelete(id)} />}
            {sample && (
              <CommentMenu choice={sample.isReported ? '已举报' : '举报'} onChoose={() => reportSample(comment)} />
            )}
          </div>
        </div>
        {children}
      </div>
    </div>
  );
}

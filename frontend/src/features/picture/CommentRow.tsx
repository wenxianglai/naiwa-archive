// 一条评论，或者一条回复。评论下面的回复和回复框是 children
import type { ReactNode } from 'react';
import { Icon } from '../../components/Icon';
import { askToLogIn, avatarOf, useAccount } from '../../data/account';
import { authorOf, countLikes, reportSample, vote, type PictureComment } from '../../data/comments';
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
  /** 点了“回复” */
  readonly onAnswer: (comment: PictureComment) => void;
  readonly onDelete: (commentId: string) => void;
  readonly children?: ReactNode;
}

export function CommentRow({ comment, onAnswer, onDelete, children }: CommentRowProps) {
  const { id, parentId, replyTo, text, writtenAt, votes, sample } = comment;
  const account = useAccount();
  const author = authorOf(comment, account);
  const likes = countLikes(comment);
  const myVote = account ? votes[account.id] : undefined;
  const isReply = parentId !== null;

  function handleAnswer() {
    if (account) onAnswer(comment);
    else askToLogIn('comment');
  }

  return (
    <div className="comment">
      <img className="comment-avatar" src={sample?.face ?? avatarOf(author)} alt="" />
      <div className="comment-body">
        {!isReply && <p className="comment-author">{author.display_name}</p>}
        <p className="comment-text">
          {isReply && <span className="comment-author">{author.display_name}</span>}
          {replyTo && <span className="comment-reply-to">回复 {replyTo}</span>}
          {text}
        </p>
        <div className="comment-foot number">
          <span>{describeTime(writtenAt)}</span>
          <div className="comment-actions">
            <button
              className="comment-action"
              type="button"
              aria-label={likes > 0 ? `赞，${likes}` : '赞'}
              aria-pressed={myVote === 'up'}
              onClick={() => vote(comment, 'up')}
            >
              <Icon name={myVote === 'up' ? 'thumb-up-filled' : 'thumb-up'} />
              {likes > 0 && likes}
            </button>
            <button
              className="comment-action"
              type="button"
              aria-label="踩"
              aria-pressed={myVote === 'down'}
              onClick={() => vote(comment, 'down')}
            >
              <Icon name={myVote === 'down' ? 'thumb-down-filled' : 'thumb-down'} />
            </button>
            <button className="comment-action" type="button" onClick={handleAnswer}>
              回复
            </button>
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

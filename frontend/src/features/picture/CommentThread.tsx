// 一条评论、它下面的回复和回复框
import { useState } from 'react';
import { useAccount } from '../../data/account';
import { authorOf, type PictureComment, type Vote } from '../../data/comments';
import { CommentForm } from './CommentForm';
import { CommentRow } from './CommentRow';
import { useCommentMotion } from './useCommentMotion';

const FEW = 2; // 回复比这多时先收起来

interface CommentThreadProps {
  readonly thread: PictureComment;
  readonly target?: string;
  readonly replies: readonly PictureComment[];
  /** 正在回复的评论，也可能在别的评论下面 */
  readonly answered: PictureComment | null;
  readonly onAnswer: (comment: PictureComment | null) => void;
  readonly onDelete: (commentId: string) => void;
  readonly onSend: (text: string, target: PictureComment) => Promise<void>;
  readonly onVote: (comment: PictureComment, choice: Vote) => void;
}

export function CommentThread({ thread, target, replies, answered, onAnswer, onDelete, onSend, onVote }: CommentThreadProps) {
  const account = useAccount();
  const [isUnfolded, setIsUnfolded] = useState(() =>
    replies.slice(FEW).some((reply) => reply.id === target || (reply.real && reply.real.status !== 'approved')),
  );
  const visible = isUnfolded ? replies : replies.slice(0, FEW);
  const repliesRef = useCommentMotion(visible);
  const isAnsweredHere = answered !== null && (answered.parentId ?? answered.id) === thread.id;
  const answeredName = answered && authorOf(answered, account).display_name;

  async function handleSend(text: string) {
    if (!answered) return;
    await onSend(text, answered);
    setIsUnfolded(true); // 刚写的排在最后，收起来就看不到了
    onAnswer(null);
  }

  return (
    <article className="comment-thread">
      <CommentRow comment={thread} located={thread.id === target} onAnswer={onAnswer} onDelete={onDelete} onVote={onVote}>
        <div ref={repliesRef}>
          {visible.map((reply) => (
            <CommentRow key={reply.id} comment={reply} located={reply.id === target} onAnswer={onAnswer} onDelete={onDelete} onVote={onVote} />
          ))}
        </div>

        {replies.length > FEW && (
          <button
            className="comment-action comment-fold"
            type="button"
            aria-expanded={isUnfolded}
            onClick={() => setIsUnfolded(!isUnfolded)}
          >
            {isUnfolded ? '收起' : `共 ${replies.length} 条回复，点击查看`}
          </button>
        )}

        {isAnsweredHere && (
          <CommentForm
            key={answered.id}
            about={answered.id}
            label={`回复 ${answeredName}`}
            placeholder={`回复 ${answeredName}`}
            onSend={handleSend}
            onCancel={() => onAnswer(null)}
          />
        )}
      </CommentRow>
    </article>
  );
}

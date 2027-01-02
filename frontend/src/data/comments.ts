// 评论区共用的展示字段和示例图库的本地互动。真实记录由 useDiscussion 读取。
import type { CommentView, Profile } from '../../naiwa';
import { askToLogIn, getAccount, onAccountSwitch, type Account } from './account';
import type { PictureItem } from './pictures';
import { sampleComments } from './samples';
import { createStore } from './store';

export type Vote = 'up' | 'down';

export interface PictureComment {
  readonly id: string;
  readonly pictureId: number;
  /** 在哪条评论下面。只有回复才有，评论本身是 null */
  readonly parentId: string | null;
  /** 回复的是另一条回复时，写那条回复的人 */
  readonly replyTo: string | null;
  /** 写的时候的昵称和头像 */
  readonly author: Pick<Profile, 'id' | 'display_name' | 'avatar_id'>;
  readonly text: string;
  readonly writtenAt: number;
  /** 谁点了赞或者踩，按用户 ID 记 */
  readonly votes: Readonly<Record<number, Vote>>;
  readonly real?: CommentView;
  /** 只有示例评论有，见 samples.ts */
  readonly sample?: {
    readonly face: string;
    readonly handle: string;
    /** 一开始就有几个赞 */
    readonly likes: number;
    readonly isReported: boolean;
  };
}

const comments = createStore(sampleComments);
onAccountSwitch(() => comments.set(sampleComments));

/** 一张图片的评论和回复，先写的在前 */
export function useComments(picture: PictureItem): readonly PictureComment[] {
  return comments
    .use()
    .filter(({ pictureId }) => pictureId === picture.id)
    .sort((a, b) => a.writtenAt - b.writtenAt);
}

function replaceComment(changed: PictureComment): void {
  comments.set([...comments.get().filter(({ id }) => id !== changed.id), changed]);
}

export function writeComment(fields: Pick<PictureComment, 'pictureId' | 'parentId' | 'replyTo' | 'text'>): void {
  const account = getAccount();
  if (!account) return askToLogIn('comment');
  const { id, display_name, avatar_id } = account;
  const comment: PictureComment = {
    ...fields,
    id: `${Date.now()}-${Math.random()}`,
    author: { id, display_name, avatar_id },
    writtenAt: Date.now(),
    votes: {},
  };
  comments.set([...comments.get(), comment]);
}

/** 赞和踩只能选一样，再点一次就收回 */
export function vote(comment: PictureComment, choice: Vote): void {
  const account = getAccount();
  if (!account) return askToLogIn('comment');
  const { [account.id]: before, ...votes } = comment.votes;
  replaceComment({ ...comment, votes: before === choice ? votes : { ...votes, [account.id]: choice } });
}

/** 接口还收不了举报，所以只有示例评论可以举报 */
export function reportSample(comment: PictureComment): void {
  if (comment.sample) replaceComment({ ...comment, sample: { ...comment.sample, isReported: true } });
}

/** 删掉一条评论，它下面的回复也一起删掉 */
export function deleteComment(commentId: string): void {
  comments.set(comments.get().filter(({ id, parentId }) => id !== commentId && parentId !== commentId));
}

export const countLikes = ({ votes, sample, real }: PictureComment): number =>
  real?.likes ?? (Object.values(votes).filter((choice) => choice === 'up').length + (sample?.likes ?? 0));

/** 自己的评论跟着账号现在的昵称和头像，别人的是写的时候的 */
export const authorOf = ({ author }: PictureComment, account: Account): PictureComment['author'] =>
  account?.id === author.id ? account : author;

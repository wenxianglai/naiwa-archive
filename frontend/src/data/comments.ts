// 图片的评论。接口里还没有，所以暂时存在浏览器里，只有这台设备看得到。
// 以后接口有了评论，要改这个文件，还有 features/picture/ 里用到它的组件
import type { Profile } from '../../naiwa';
import { askToLogIn, getAccount, type Account } from './account';
import type { PictureItem } from './pictures';
import { sampleComments } from './samples';
import { createSavedStore } from './store';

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
  /** 只有示例评论有，见 samples.ts */
  readonly sample?: {
    readonly face: string;
    /** 一开始就有几个赞 */
    readonly likes: number;
    readonly isReported: boolean;
  };
}

/** 存的内容可能坏了一部分。少了这几样，评论就画不出来 */
const isComplete = (saved: Partial<PictureComment> | null): saved is PictureComment =>
  typeof saved?.text === 'string' && typeof saved.writtenAt === 'number' && !!saved.author && !!saved.votes;

const comments = createSavedStore('naiwa-comments', (saved): readonly PictureComment[] =>
  Array.isArray(saved) ? saved.filter(isComplete) : [],
);

/** 一张图片的评论和回复，先写的在前 */
export function useComments(picture: PictureItem): readonly PictureComment[] {
  const saved = comments.use().filter(({ pictureId }) => pictureId === picture.id);
  const samples = sampleComments(picture).map((sample) => saved.find(({ id }) => id === sample.id) ?? sample);
  const all = [...samples, ...saved.filter(({ sample }) => !sample)];
  return all
    .filter(({ parentId }) => parentId === null || all.some(({ id }) => id === parentId))
    .sort((a, b) => a.writtenAt - b.writtenAt);
}

/** 存下改过的一条。示例评论从这时起才存下来 */
function replaceComment(changed: PictureComment): void {
  comments.update((all) => [...all.filter(({ id }) => id !== changed.id), changed]);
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
  comments.update((all) => [...all, comment]);
}

/** 赞和踩只能选一样，再点一次就收回 */
export function vote(comment: PictureComment, choice: Vote): void {
  const account = getAccount();
  if (!account) return askToLogIn('comment');
  const { [account.id]: before, ...votes } = comment.votes;
  replaceComment({ ...comment, votes: before === choice ? votes : { ...votes, [account.id]: choice } });
}

/** 接口还收不了举报，所以只有示例评论可以举报，也只在这台设备上记一下 */
export function reportSample(comment: PictureComment): void {
  if (comment.sample) replaceComment({ ...comment, sample: { ...comment.sample, isReported: true } });
}

/** 删掉一条评论，它下面的回复也一起删掉 */
export function deleteComment(commentId: string): void {
  comments.update((all) => all.filter(({ id, parentId }) => id !== commentId && parentId !== commentId));
}

/** 注销账号以后，删掉这个人写的评论，和它们下面的回复 */
export function forgetWriter(userId: number): void {
  comments.update((all) => {
    const theirs = new Set(all.filter(({ author }) => author.id === userId).map(({ id }) => id));
    return all.filter(({ id, parentId }) => !theirs.has(id) && !(parentId && theirs.has(parentId)));
  });
}

export const countLikes = ({ votes, sample }: PictureComment): number =>
  Object.values(votes).filter((choice) => choice === 'up').length + (sample?.likes ?? 0);

/** 自己的评论跟着账号现在的昵称和头像，别人的是写的时候的 */
export const authorOf = ({ author }: PictureComment, account: Account): PictureComment['author'] =>
  account?.id === author.id ? account : author;

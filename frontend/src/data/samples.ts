// 示例评论和示例主页只在 bun run dev:demo 中使用。
import demoComments from '../../demo/comments.json';
import demoProfiles from '../../demo/profiles.json';
import type { PictureComment } from './comments';
import type { PictureItem } from './pictures';

/** 是否正在使用示例图库。打包时 DEV 是 false，所以示例评论不会放进网站 */
export const isDemo = import.meta.env.DEV && import.meta.env.MODE === 'demo';

// 评论和用户资料只从这里读，避免把示例数据打包进网站。
const demo = isDemo ? demoComments : null;
const faces: Readonly<Record<string, string>> = demo?.faces ?? {};
export const sampleProfiles = isDemo ? demoProfiles.map((person) => ({
  ...person,
  face: `/demo/faces/${faces[person.name]}.webp`,
})) : [];

interface Written {
  readonly by: string;
  readonly at: string;
  readonly likes: number;
  readonly text: string;
}

function describeComment(
  { by, at, likes, text }: Written,
  place: Pick<PictureComment, 'id' | 'pictureId' | 'parentId'>,
): PictureComment {
  const profile = sampleProfiles.find(({ name }) => name === by);
  if (!profile) throw new Error(`缺少示例用户资料：${by}`);
  return {
    ...place,
    replyTo: null,
    author: { id: 0, display_name: by, avatar_id: null }, // 没有这个账号
    text,
    writtenAt: new Date(at).getTime(),
    votes: {},
    sample: { face: profile.face, handle: profile.handle, likes, isReported: false },
  };
}

export const sampleComments: readonly PictureComment[] = !demo
  ? []
  : demo.threads.flatMap((thread, number) =>
      thread.pictures.flatMap((pictureId) => {
        const id = `sample-${pictureId}-${number}`;
        return [
          describeComment(thread, { id, pictureId, parentId: null }),
          ...thread.replies.map((reply, place) => describeComment(reply, { id: `${id}-${place}`, pictureId, parentId: id })),
        ];
      }),
    );

export type SampleProfile = (typeof sampleProfiles)[number];

export interface Activity {
  kind: 'post' | 'like' | 'talk';
  at: string;
  time?: string;
  pictures: PictureItem[];
  text?: string;
  replyTo?: string;
  isReply?: boolean;
  commentId?: string;
}

/** 多张图共用一组示例评论。动态只列一次，优先链接到访客刚看过的图。 */
export function profileActivity(person: SampleProfile, pictures: readonly PictureItem[], from?: number) {
  const byId = new Map(pictures.map((picture) => [picture.id, picture]));
  const feed: Activity[] = [];
  for (const { kind, at, pictures: ids } of person.feed) {
    const available = ids.flatMap((id) => byId.get(id) ?? []);
    if (available.length && (kind === 'post' || kind === 'like')) feed.push({ kind, at, pictures: available });
  }
  for (const [index, thread] of (demo?.threads ?? []).entries()) {
    const available = thread.pictures.flatMap((id) => byId.get(id) ?? []);
    const picture = available.find(({ id }) => id === from) ?? available[0];
    if (!picture) continue;
    for (const [position, comment] of [thread, ...thread.replies].entries()) {
      if (comment.by !== person.name) continue;
      feed.push({
        kind: 'talk',
        commentId: `sample-${picture.id}-${index}${position ? '-' + (position - 1) : ''}`,
        at: comment.at,
        pictures: [picture],
        text: comment.text,
        replyTo: comment === thread ? undefined : thread.by,
      });
    }
  }
  feed.sort((a, b) => b.at.localeCompare(a.at));
  const images = (kind: 'post' | 'like') => feed.flatMap((entry) => entry.kind === kind ? entry.pictures : []);
  return { feed, posts: images('post'), likes: images('like') };
}

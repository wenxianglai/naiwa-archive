// 评论和回复只在示例图库里有，要特意用 bun run dev:demo 打开，见 isDemo
import demoComments from '../../demo/comments.json';
import type { PictureComment } from './comments';

/** 是不是用 bun run dev:demo 打开的示例图库。打包时 DEV 是 false，所以示例评论不会放进网站 */
export const isDemo = import.meta.env.DEV && import.meta.env.MODE === 'demo';

// 别的文件不要直接读 demo/comments.json，不然示例评论会打包进网站
const demo = isDemo ? demoComments : null;
const faces: Readonly<Record<string, string>> = demo?.faces ?? {};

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
  return {
    ...place,
    replyTo: null,
    author: { id: 0, display_name: by, avatar_id: null }, // 没有这个账号
    text,
    writtenAt: new Date(at).getTime(),
    votes: {},
    sample: { face: `/demo/faces/${faces[by]}.webp`, likes, isReported: false },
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

// 接口还没有图片的名字、日期和作者，用 bun run dev 看页面时来自 demo/library.json 的示例，页面才和设计稿一样。
// 评论和回复只在示例图库里有，要特意用 bun run dev:demo 打开，见 isDemo。打包好的网站里，这两样都没有
import demoComments from '../../demo/comments.json';
import demoLibrary from '../../demo/library.json';
import type { PictureComment } from './comments';
import type { PictureItem } from './pictures';

/** 是不是用 bun run dev:demo 打开的示例图库。打包时 DEV 是 false，所以评论和示例都不会放进网站 */
export const isDemo = import.meta.env.DEV && import.meta.env.MODE === 'demo';

// 别的地方只用 demo 和 sampleComments，不要直接用上面两个文件
const demo = isDemo ? { ...demoLibrary, ...demoComments } : null;
const faces: Readonly<Record<string, string>> = demo?.faces ?? {};

type Picture = Pick<PictureItem, 'id' | 'tags'>;

/** 换了别的图库，同一个编号就是另一张图片，所以标签也要一样 */
const findSample = ({ id, tags }: Picture) =>
  demo?.pictures.find((picture) => picture.id === id && picture.tag.join() === tags.join());

export function sampleFacts(picture: Picture): Pick<PictureItem, 'name' | 'firstSeen' | 'addedOn' | 'author'> {
  const sample = findSample(picture);
  if (!demo || !sample) return { name: null, firstSeen: null, addedOn: null, author: null };
  const { name, firstSeen, author } = sample;
  return { name, firstSeen, addedOn: demo.addedOn, author };
}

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

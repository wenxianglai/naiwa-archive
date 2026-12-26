// 接口里还没有图片的名字、日期和作者，也没有别人写的评论。用 bun run dev 看页面时，这些来自 demo/ 里的示例，
// 页面才和设计稿一样。打包好的网站里没有示例。以后接口有了这些内容，就删掉这个文件
import demoComments from '../../demo/comments.json';
import demoLibrary from '../../demo/library.json';
import type { PictureComment } from './comments';
import type { PictureItem } from './pictures';

// 打包时 DEV 是 false，所以上面两个文件都不会放进网站。别的地方只用 demo，不要直接用它们
const demo = import.meta.env.DEV ? { ...demoLibrary, ...demoComments } : null;
const faces: Readonly<Record<string, string>> = demo?.faces ?? {};

type Picture = Pick<PictureItem, 'id' | 'tags'>;

/** 换了别的图库，同一个编号就是另一张图片，所以标签也要一样 */
const findSample = ({ id, tags }: Picture) =>
  demo?.pictures.find((picture) => picture.id === id && picture.tag.join() === tags.join());

/** 是不是示例图库里的图片 */
export const isSample = (picture: Picture): boolean => findSample(picture) !== undefined;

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

/** 一张图片下面的示例评论和回复 */
export function sampleComments(picture: Picture): readonly PictureComment[] {
  if (!demo || !isSample(picture)) return [];
  const pictureId = picture.id;
  return demo.threads.flatMap((thread, number) => {
    if (!thread.pictures.includes(pictureId)) return [];
    const id = `sample-${pictureId}-${number}`;
    return [
      describeComment(thread, { id, pictureId, parentId: null }),
      ...thread.replies.map((reply, place) => describeComment(reply, { id: `${id}-${place}`, pictureId, parentId: id })),
    ];
  });
}

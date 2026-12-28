// 把选来的或者拖来的文件放进 inbox/，也能再拿走。这里不管画面怎么显示。
import type { AddedEntry, EntryState, Labels } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import { readDraft, readStoredDraft, replaceDraft, takeAwayDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { isPicture, sortFiles } from '../../data/files';
import { codeOf, count, someOf } from '../../format';
import { doEach } from '../../messages';
import { reviewName } from './opinion';

interface AddedPicture extends AddedEntry {
  /** manifest.json 里来的草稿 */
  readonly draft?: Labels;
}

/** 一起选来的一批文件。加的时候会改它，所以连不上后台时可以接着加 */
export interface Batch {
  /** 还没有加的文件 */
  readonly left: File[];
  readonly labels: ReadonlyMap<string, Labels>;
  /** 里面还有几个文件夹没有读 */
  readonly folders: number;
  readonly pictures: AddedPicture[];
  /** 断网重试时仍能识别本次导入写入的草稿。 */
  staged?: { digest: string; labels: Labels };
  readonly refused: { readonly name: string; readonly reason: string }[];
}

export async function prepareBatch({ files, folders }: FileSelection): Promise<Batch> {
  const sorted = await sortFiles(files, reviewName);
  return { left: [...sorted.files], labels: sorted.labels, folders, pictures: [], refused: [] };
}

/** 清单草稿必须先落盘，否则空标题会在审核时退回到文件名。 */
async function stageDraft(batch: Batch, file: File) {
  const labels = batch.labels.get(file.name);
  if (!labels) return;
  const { digest, existing } = await api.inspect(file);
  if (existing) return;
  const draft = readStoredDraft(digest);
  if (draft?.name !== undefined) return;
  const next = draft ? { ...draft, name: labels.name } : labels;
  if (!replaceDraft(digest, next)) throw new Error('无法保存清单草稿，请检查浏览器存储空间后重试');
  if (!draft) batch.staged = { digest, labels };
}

function removeUnchanged(digest: string, draft?: Labels) {
  if (draft && JSON.stringify(draft) === JSON.stringify(readDraft(digest))) takeAwayDraft(digest);
}

/** 一张一张地放进 inbox/，一张收不了不会挡住别的。连不上后台时停在那里，再叫一次就接着加 */
export async function addToInbox(batch: Batch): Promise<void> {
  await doEach([...batch.left], '正在加入', async (file) => {
    try {
      if (!(await isPicture(file))) throw new Error('不是 JPG 或 PNG');
      await stageDraft(batch, file);
      const picture = await api.addToInbox(file);
      if (picture.state === 'accepted' && batch.staged) removeUnchanged(batch.staged.digest, batch.staged.labels);
      batch.pictures.push({ ...picture, draft: batch.staged?.labels });
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      if (batch.staged) removeUnchanged(batch.staged.digest, batch.staged.labels);
      batch.refused.push({ name: file.name, reason: (error as Error).message });
    }
    batch.staged = undefined;
    batch.left.shift();
  });
}

/** 从 inbox/ 里拿走这批新加的图片，已经通过或退回的不动。manifest.json 里来的草稿也不留。返回拿走了几张 */
export async function takeBack(batch: Batch): Promise<number> {
  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const removed = new Set((await api.undoAdd(added)).removed);
  for (const { digest, draft, added: isNew } of batch.pictures) {
    if (!isNew || removed.has(digest)) removeUnchanged(digest, draft);
  }
  return removed.size;
}

/** 把一批文件的结果说成一句话，没有的就不说 */
export function describeBatch({ left, folders, pictures, refused }: Batch): string {
  const known = (state: EntryState) => pictures.filter((picture) => !picture.added && picture.state === state);
  const added = pictures.filter((picture) => picture.added);
  const waiting = known('waiting');
  const accepted = known('accepted');
  const rejected = known('rejected');
  const codes = accepted.map(({ meme, deleted }) => codeOf(meme!) + (deleted ? ' 已下架' : ''));
  const reasons = refused.map(({ name, reason }) => `${name}（${reason}）`);
  return [
    added.length > 0 && `加进来 ${count(added.length)} 张`,
    waiting.length > 0 && `${count(waiting.length)} 张本来就在等审核`,
    accepted.length > 0 && `${count(accepted.length)} 张馆里已经有了（${someOf(codes)}）`,
    rejected.length > 0 && `${count(rejected.length)} 张以前退回过`,
    refused.length > 0 && `${count(refused.length)} 个文件收不了：${someOf(reasons)}`,
    folders > 0 && `里面的 ${count(folders)} 个文件夹没有读`,
    left.length > 0 && `还有 ${count(left.length)} 张没有加`,
  ]
    .filter(Boolean)
    .join('，');
}

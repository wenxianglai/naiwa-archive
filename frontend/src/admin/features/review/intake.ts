// 把本地文件或下载的图片放进 inbox/，也能再拿走。这里不管画面怎么显示。
import type { AddedEntry, DownloadItem, EntryState } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import type { Draft } from '../../data/drafts';
import { readDraft, saveManifest, takeAwayDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { isPicture, sortFiles } from '../../data/files';
import { codeOf, count, someOf } from '../../format';
import { doEach } from '../../messages';

interface AddedPicture extends AddedEntry {
  /** manifest.json 里来的草稿 */
  readonly draft?: Draft;
}

export interface Batch {
  readonly left: readonly File[] | readonly DownloadItem[];
  readonly folders?: number;
  readonly pictures: AddedPicture[];
  readonly refused: { readonly name: string; readonly reason: string }[];
}

/** 一起选来的一批文件。加的时候会改它，所以连不上后台时可以接着加 */
export interface FileBatch extends Batch {
  readonly left: File[];
  readonly labels: ReadonlyMap<string, Draft>;
}

export async function prepareBatch({ files, folders }: FileSelection): Promise<FileBatch> {
  const sorted = await sortFiles(files);
  return { left: [...sorted.files], labels: sorted.labels, folders, pictures: [], refused: [] };
}

/** manifest.json 里写的名称、合集和标签存成草稿，自己写过的不改。返回存好的草稿 */
function saveDraft(batch: FileBatch, { name }: File, { digest, state }: AddedEntry): Draft | undefined {
  const labels = batch.labels.get(name);
  if (!labels || state === 'accepted') return undefined;
  const draft = readDraft(digest);
  if (!draft) {
    saveManifest(digest, labels);
    return labels;
  }
  if (draft.name === undefined && labels.name !== undefined) saveManifest(digest, { ...draft, name: labels.name });
  return undefined;
}

/** 一张一张地放进 inbox/，一张收不了不会挡住别的。连不上后台时停在那里，再叫一次就接着加 */
export async function addToInbox(batch: FileBatch): Promise<void> {
  await doEach([...batch.left], '正在加入', async (file) => {
    try {
      if (!(await isPicture(file))) throw new Error('不是 JPG 或 PNG');
      const picture = await api.addToInbox(file);
      batch.pictures.push({ ...picture, draft: saveDraft(batch, file, picture) });
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      batch.refused.push({ name: file.name, reason: (error as Error).message });
    }
    batch.left.shift();
  });
}

/** 下载遇错就停，把成功的部分交给审核台。 */
export async function downloadPictures(items: readonly DownloadItem[]): Promise<Batch> {
  const pictures: AddedEntry[] = [];
  try {
    await doEach(items, '正在下载', async ({ token }) => {
      pictures.push(await api.downloadToInbox(token));
    });
  } catch (error) {
    const name = items[pictures.length].title;
    const reason = (error as Error).message;
    return { pictures, refused: [{ name, reason }], left: items.slice(pictures.length + 1) };
  }
  return { pictures, refused: [], left: [] };
}

/** 从 inbox/ 里拿走这批新加的图片，已经通过或退回的不动。manifest.json 里来的草稿也不留。返回拿走了几张 */
export async function takeBack(batch: Batch): Promise<number> {
  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const removed = new Set((await api.undoAdd(added)).removed);
  for (const { digest, draft, added: isNew } of batch.pictures) {
    const isUnchanged = draft && JSON.stringify(draft) === JSON.stringify(readDraft(digest));
    if (isUnchanged && (!isNew || removed.has(digest))) takeAwayDraft(digest);
  }
  return removed.size;
}

/** 把一批文件的结果说成一句话，没有的就不说 */
export function describeBatch({ left, folders = 0, pictures, refused }: Batch): string {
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

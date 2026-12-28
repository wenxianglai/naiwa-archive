import type { AddedEntry, DownloadItem, EntryState } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import type { Draft } from '../../data/drafts';
import { readStoredDraft, replaceDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { isPicture, sortFiles } from '../../data/files';
import { codeOf, count, someOf } from '../../format';
import { doEach } from '../../messages';

interface AddedPicture extends AddedEntry {
  readonly draft?: { before: Draft | null; after: Draft };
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
  staged?: { digest: string; draft: NonNullable<AddedPicture['draft']> };
}

export async function prepareBatch({ files, folders }: FileSelection): Promise<FileBatch> {
  const sorted = await sortFiles(files);
  return { left: [...sorted.files], labels: sorted.labels, folders, pictures: [], refused: [] };
}

// 先保存清单，避免存储空间不足时把明确留空的名称误填成文件名。
async function stageDraft(batch: FileBatch, file: File) {
  const labels = batch.labels.get(file.name);
  if (!labels || batch.staged) return;
  if (labels.name === undefined && !labels.tag.length && !labels.series) return;
  const { digest, existing } = await api.inspect(file);
  if (existing) return;
  const before = readStoredDraft(digest);
  if (before && (before.name !== undefined || labels.name === undefined)) return;
  const after = before ? { ...before, name: labels.name } : labels;
  if (!replaceDraft(digest, after)) throw new Error('无法保存清单草稿，请检查浏览器存储空间后重试');
  batch.staged = { digest, draft: { before, after } };
}

function restoreDraft(digest: string, { before, after }: NonNullable<AddedPicture['draft']>) {
  const current = readStoredDraft(digest);
  if (!current || current.name !== after.name || current.series !== after.series ||
      JSON.stringify(current.tag) !== JSON.stringify(after.tag)) return false;
  return replaceDraft(digest, before);
}

/** 一张一张地放进 inbox/，一张收不了不会挡住别的。连不上后台时停在那里，再叫一次就接着加 */
export async function addToInbox(batch: FileBatch): Promise<void> {
  await doEach([...batch.left], '正在加入', async (file) => {
    try {
      if (!(await isPicture(file))) throw new Error('不是 JPG 或 PNG');
      await stageDraft(batch, file);
      const picture = await api.addToInbox(file);
      const staged = batch.staged;
      if (staged && (picture.state === 'accepted' || staged.digest !== picture.digest)) {
        restoreDraft(staged.digest, staged.draft);
        batch.staged = undefined;
      }
      batch.pictures.push({ ...picture, draft: batch.staged?.draft });
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      if (batch.staged) restoreDraft(batch.staged.digest, batch.staged.draft);
      batch.refused.push({ name: file.name, reason: (error as Error).message });
    }
    batch.staged = undefined;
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

export async function takeBack(batch: Batch) {
  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const removed = new Set(added.length ? (await api.undoAdd(added)).removed : []);
  let restored = 0;
  for (const { digest, draft, added: isNew } of [...batch.pictures].reverse()) {
    if (!draft || (isNew && !removed.has(digest))) continue;
    if (restoreDraft(digest, draft)) restored += 1;
  }
  return { removed: removed.size, restored };
}

/** 把一批文件的结果说成一句话，没有的就不说 */
export function describeBatch({ left, folders = 0, pictures, refused }: Batch): string {
  const known = (state: EntryState) => pictures.filter((picture) => !picture.added && picture.state === state);
  const added = pictures.filter((picture) => picture.added);
  const annotated = pictures.filter((picture) => !picture.added && picture.draft);
  const waiting = known('waiting');
  const accepted = known('accepted');
  const rejected = known('rejected');
  const codes = accepted.map(({ meme, deleted }) => codeOf(meme!) + (deleted ? ' 已下架' : ''));
  const reasons = refused.map(({ name, reason }) => `${name}（${reason}）`);
  return [
    added.length > 0 && `加进来 ${count(added.length)} 张`,
    annotated.length > 0 && `已为 ${count(annotated.length)} 张旧图补充标注`,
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

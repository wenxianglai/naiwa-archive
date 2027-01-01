import type { AddedEntry, DownloadItem, EntryState, LargerCandidate } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import type { Draft } from '../../data/drafts';
import { readStoredDraft, replaceDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { archiveFormat, sortFiles } from '../../data/files';
import { codeOf, count, someOf } from '../../format';
import { doEach } from '../../messages';

export interface AddedPicture extends AddedEntry {
  readonly draft?: { before: Draft | null; after: Draft };
  /** 旧后台可能收下了检查后又改变的文件。保留实际收到的图片和凭据，提示人工核对。 */
  readonly warning?: string;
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
  /** 收到结果才换下一张的标识，断线重试能取回同一份撤销凭据。 */
  operationId?: string;
  expectedDigest?: string;
  staged?: { digest: string; draft: NonNullable<AddedPicture['draft']> };
}

export async function prepareBatch({ files, folders }: FileSelection): Promise<FileBatch> {
  const sorted = await sortFiles(files);
  return { left: [...sorted.files], labels: sorted.labels, folders, pictures: [], refused: [] };
}

// 先保存清单，避免存储空间不足时把明确留空的名称误填成文件名。
export function stageManifest(digest: string, labels: Draft) {
  const before = readStoredDraft(digest);
  if (before && (before.name !== undefined || labels.name === undefined)) return;
  const after = before ? { ...before, name: labels.name } : labels;
  if (!replaceDraft(digest, after)) throw new Error('无法保存清单草稿，请检查浏览器存储空间后重试');
  return { digest, draft: { before, after } };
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
      if (!batch.operationId) {
        await archiveFormat(file);
        const labels = batch.labels.get(file.name);
        if (labels) {
          const { digest, existing } = await api.inspect(file);
          batch.expectedDigest = digest;
          if (!existing) batch.staged = stageManifest(digest, labels);
        }
        batch.operationId = crypto.randomUUID();
      }
      batch.pictures.push(await submitFile(file, batch.operationId, batch.staged, batch.expectedDigest));
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      batch.refused.push({ name: file.name, reason: (error as Error).message });
    }
    batch.staged = undefined;
    batch.expectedDigest = undefined;
    batch.operationId = undefined;
    batch.left.shift();
  });
}

/** 审核页与图片上传弹窗使用相同的入队和清单回退规则。 */
export async function submitFile(
  file: File, operationId: string, staged?: FileBatch['staged'], expectedDigest = staged?.digest,
): Promise<AddedPicture> {
  try {
    const picture = await api.addToInbox(file, operationId, expectedDigest);
    if (expectedDigest && expectedDigest !== picture.digest) {
      const warning = `「${file.name}」在检查后已改变，请到审核页核对图片`;
      if (!picture.added) throw new Error(warning);
      if (staged) restoreDraft(staged.digest, staged.draft);
      return { ...picture, warning };
    }
    if (staged && picture.state !== 'waiting') {
      restoreDraft(staged.digest, staged.draft);
      return picture;
    }
    return { ...picture, draft: staged?.draft };
  } catch (error) {
    if (staged && !(error instanceof NoConnection)) restoreDraft(staged.digest, staged.draft);
    throw error;
  }
}

export type ChooseLarger = (item: DownloadItem, match: LargerCandidate) => Promise<'keep' | 'skip' | null>;

/** 下载遇错就停，把成功的部分交给审核台。 */
export async function downloadPictures(items: readonly DownloadItem[], choose: ChooseLarger): Promise<Batch> {
  const pictures: AddedEntry[] = [];
  try {
    await doEach(items, '正在下载', async item => {
      let result = await api.downloadToInbox(item.token);
      if (result.state === 'larger') {
        const decision = await choose(item, result);
        if (!decision) throw new Error('未选择是否保留大图，已停止本批下载');
        result = await api.downloadToInbox(item.token, { decision, existing: result.existing.digest });
        if (result.state === 'larger') throw new Error('相似图片已变化，请重新预览');
      }
      pictures.push(result);
    });
  } catch (error) {
    const name = items[pictures.length].title;
    const reason = (error as Error).message;
    return { pictures, refused: [{ name, reason }], left: items.slice(pictures.length + 1) };
  }
  return { pictures, refused: [], left: [] };
}

export async function takeBack(batch: Pick<Batch, 'pictures'>) {
  const added = batch.pictures.filter((picture) => picture.added);
  const tokens = new Map<string, string>();
  for (const { digest, undo_token } of added) {
    if (undo_token) tokens.set(digest, undo_token);
  }
  const result = tokens.size ? await api.undoAdd(tokens) : { removed: [] };
  const removed = new Set(result.removed);
  // 同批的重复图片共用草稿，未能移除时也要保留后续补写的标注。
  const kept = new Set(added.map(({ digest }) => digest).filter((digest) => !removed.has(digest)));
  let restored = 0;
  for (const { digest, draft } of [...batch.pictures].reverse()) {
    if (!draft || kept.has(digest)) continue;
    if (restoreDraft(digest, draft)) restored += 1;
  }
  return { removed: removed.size, restored, retry: result.retry ?? [] };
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
  // 多个失败文件在提示里逐条展开，避免把整份清单塞进一行或截断。
  const failure = refused.length === 1 ? `${refused[0].name}（${refused[0].reason}）`
    : `${count(refused.length)} 个文件收不了`;
  const warnings = pictures.flatMap(({ warning }) => warning ? [warning] : []);
  return [
    added.length > 0 && `加进来 ${count(added.length)} 张`,
    annotated.length > 0 && `已为 ${count(annotated.length)} 张旧图补充标注`,
    waiting.length > 0 && `${count(waiting.length)} 张本来就在等审核`,
    accepted.length > 0 && `${count(accepted.length)} 张馆里已经有了（${someOf(codes)}）`,
    rejected.length > 0 && `${count(rejected.length)} 张以前退回过`,
    refused.length > 0 && failure,
    folders > 0 && `里面的 ${count(folders)} 个文件夹没有读`,
    left.length > 0 && `还有 ${count(left.length)} 张没有加`,
    someOf(warnings),
  ]
    .filter(Boolean)
    .join('，');
}

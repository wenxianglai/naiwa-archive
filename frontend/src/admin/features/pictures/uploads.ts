// 图片页的上传：每个文件一行，可先写草稿，再加入待审队列。关上弹窗后继续上传。
import { createStore } from '../../../data/store';
import { api, NoConnection } from '../../data/api';
import type { Draft } from '../../data/drafts';
import { readStoredDraft, replaceDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { archiveFormat, NO_FILES, sortFiles } from '../../data/files';
import { names } from '../../data/library';
import { notifyInboxChange } from '../../data/status';
import { count, someOf } from '../../format';
import { splitTags } from '../../labels';
import { afterMessage, attempt, dismiss, doEach, say, tell } from '../../messages';
import { stageManifest, submitFile, takeBack, type AddedPicture } from '../review/intake';

const CHECKED_TOGETHER = 4;

/** 一个文件 */
export interface UploadRow {
  readonly key: number;
  /** 重试时沿用同一次送审的标识和清单记录。 */
  readonly operationId: string;
  readonly staged?: ReturnType<typeof stageManifest>;
  readonly file: File;
  readonly preview?: Blob;
  readonly gif?: boolean;
  readonly manifest?: Draft;
  /** manifest.json 或者草稿里的名称、合集和标签 */
  readonly labels: Draft;
  /** 名称的输入框里写着的 */
  readonly name: string;
  /** 标签的输入框里写着的 */
  readonly tags: string;
  /** 选好的合集，'' 是没有合集 */
  readonly series: string;
  /** 正在写的新合集。没有在写就是 null */
  readonly newSeries: string | null;
  /** 只记在这里改过的字段。断线后才读到旧草稿时，也只替换这几项。 */
  readonly edits?: UploadEdit;
  /** 编辑保存失败时记住旧值，重试前核对其他窗口有没有改过。 */
  readonly unsaved?: string;
  /** 检查过才有 */
  readonly digest: string;
  /** locked 是怎么改也收不了 */
  readonly state: 'checking' | 'ready' | 'locked';
  /** 已经发出去了，等它完成以前不能移除 */
  readonly isSending: boolean;
  readonly problem: string;
  /** 馆里已经有的那一张 */
  readonly known: { readonly id: number; readonly deleted?: boolean } | null;
}

type UploadEdit = Partial<Pick<UploadRow, 'name' | 'tags' | 'series' | 'newSeries'>>;

interface UploadState {
  readonly rows: readonly UploadRow[];
  /** 可以选的合集，新写的排在后面 */
  readonly series: readonly string[];
  readonly isSending: boolean;
}

export type Upload = ReturnType<typeof createUpload>;

/** 打开着的上传弹窗。上一个还在上传时，可以再开一个 */
export const openUploads = createStore<readonly Upload[]>([]);

export const showUpload = (upload: Upload) => {
  if (!openUploads.get().includes(upload)) openUploads.set([...openUploads.get(), upload]);
};
export const hideUpload = (upload: Upload) => openUploads.set(openUploads.get().filter((other) => other !== upload));

/** 打开一个上传弹窗。selection 是拖进页面的文件 */
export function startUpload(selection: FileSelection = NO_FILES): void {
  const upload = createUpload();
  showUpload(upload);
  void attempt(() => upload.addFiles(selection));
}

const textOf = (tags: readonly string[]) => tags.join('，');

/** 一行里现在写着的名称、合集和标签。标签没有改过就用原来的，因为 manifest.json 里的标签自己可以有逗号 */
function labelsIn({ labels, edits, name, tags, series, newSeries }: UploadRow): Draft {
  return {
    name: edits?.name === undefined ? labels.name : name.trim() || null,
    tag: tags === textOf(labels.tag) ? labels.tag : splitTags(tags),
    series: (newSeries ?? series).trim() || null,
  };
}

const withLabels = (labels: Draft) => ({
  labels,
  name: labels.name ?? '',
  tags: textOf(labels.tag),
  series: labels.series ?? '',
});

let nextKey = 1;

const newRow = (file: File, manifest?: Draft): UploadRow => ({
  key: nextKey++,
  operationId: crypto.randomUUID(),
  file,
  manifest,
  ...withLabels(manifest ?? { tag: [], series: null }),
  newSeries: null,
  digest: '',
  state: 'checking',
  isSending: false,
  problem: '',
  known: null,
});

// 后台已校验完整文件后，只取本地 GIF 的第一帧。浏览器不支持时保留文件名和 GIF 标识。
async function firstFrame(file: File): Promise<Blob | undefined> {
  const image = await createImageBitmap(file);
  try {
    const canvas = document.createElement('canvas');
    const scale = Math.min(1, 112 / Math.max(image.width, image.height));
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    const context = canvas.getContext('2d');
    if (!context) return;
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return new Promise((resolve) => canvas.toBlob((blob) => resolve(blob ?? undefined)));
  } finally {
    image.close();
  }
}

function createUpload() {
  const state = createStore<UploadState>({
    rows: [],
    series: names.get().series.map(({ name }) => name),
    isSending: false,
  });
  const find = (key: number) => state.get().rows.find((row) => row.key === key);

  function addSeries(...added: string[]) {
    const { series } = state.get();
    state.set({ ...state.get(), series: [...new Set([...series, ...added.filter(Boolean)])] });
  }
  function change(key: number, next: Partial<UploadRow>) {
    const { rows } = state.get();
    state.set({ ...state.get(), rows: rows.map((row) => (row.key === key ? { ...row, ...next } : row)) });
  }
  function remove(key: number) {
    state.set({ ...state.get(), rows: state.get().rows.filter((row) => row.key !== key) });
  }

  function saveEdit(row: UploadRow, digest: string) {
    const saved = replaceDraft(digest, labelsIn(row));
    change(row.key, { unsaved: saved ? undefined : JSON.stringify(readStoredDraft(digest)) });
  }

  function applyEdit(key: number, next: UploadEdit) {
    change(key, { ...next, edits: { ...find(key)?.edits, ...next }, staged: undefined });
  }
  /** 用户在这一行里写了什么。每改一下就存成草稿，关掉窗口再选这个文件时还在 */
  function edit(key: number, next: UploadEdit) {
    applyEdit(key, next);
    const row = find(key);
    if (row?.digest) saveEdit(row, row.digest);
  }
  /** 新合集写完了。什么都没有写，就是没有合集 */
  function finishSeries(key: number) {
    const name = find(key)?.newSeries?.trim() ?? '';
    addSeries(name);
    applyEdit(key, { series: name, newSeries: null });
  }

  /** 问后台能不能收这个文件。连不上后台时，这一行什么也不改 */
  async function check({ key, file }: UploadRow): Promise<void> {
    try {
      const gif = (await archiveFormat(file)) === 'gif';
      change(key, { gif, preview: gif ? undefined : file });
      const { digest, existing } = await api.inspect(file);
      if (gif && find(key)) change(key, { preview: await firstFrame(file).catch(() => undefined) });
      if (existing) {
        change(key, { state: 'locked', known: existing });
        return;
      }
      const row = find(key);
      if (!row) return; // 已经移除了
      const draft = readStoredDraft(digest);
      // 旧草稿只有缺少名称字段时才采用清单名称，明确清空的 null 也要保留。
      const labels = draft ? { ...draft, name: draft.name === undefined ? row.manifest?.name : draft.name } : row.labels;
      const fields = { ...withLabels(labels), ...row.edits };
      if (row.edits) saveEdit({ ...row, ...fields }, digest);
      if (fields.series) addSeries(fields.series);
      change(key, { digest, state: 'ready', ...fields });
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      change(key, { state: 'locked', problem: (error as Error).message });
    }
  }

  async function checkAll(added: readonly UploadRow[]): Promise<void> {
    const left = [...added];
    const checkNext = async () => {
      for (let row = left.shift(); row; row = left.shift()) await check(row);
    };
    try {
      await Promise.all(Array.from({ length: CHECKED_TOGETHER }, checkNext));
    } finally {
      // 连不上后台时，还有没检查的。按“加入待审核”时再检查
      const keys = new Set(added.map(({ key }) => key));
      const { rows } = state.get();
      if (rows.some((row) => row.state === 'checking' && keys.has(row.key))) {
        state.set({
          ...state.get(),
          rows: rows.map((row) => (row.state === 'checking' && keys.has(row.key) ? { ...row, state: 'ready' } : row)),
        });
      }
    }
  }

  async function addFiles({ files, folders }: FileSelection): Promise<void> {
    if (files.length === 0 && folders === 0) return; // 在系统的窗口里按了取消
    dismiss();
    const { files: sorted, labels } = await sortFiles(files);
    const added = sorted.map((file) => newRow(file, labels.get(file.name)));
    addSeries(...added.map(({ series }) => series));
    state.set({ ...state.get(), rows: [...state.get().rows, ...added] });
    if (folders > 0) tell(`里面的 ${count(folders)} 个文件夹没有读`);
    void attempt(() => checkAll(added));
  }

  /** 仅在写过标注时保存草稿，空白上传仍能接收模型建议。 */
  async function sendRow(key: number) {
    if (!find(key)!.digest) await check(find(key)!);
    const row = find(key);
    if (!row || !row.digest || row.state === 'locked') return null;
    change(key, { isSending: true });
    try {
      if (row.unsaved !== undefined) {
        if (row.unsaved !== JSON.stringify(readStoredDraft(row.digest))) {
          throw new Error('草稿已在别处修改，请核对后重新编辑');
        }
        if (!replaceDraft(row.digest, labelsIn(row))) throw new Error('无法保存草稿，请检查浏览器存储空间后重试');
        change(key, { unsaved: undefined });
      }
      const staged = row.staged ?? (!row.edits && row.manifest ? stageManifest(row.digest, row.manifest) : undefined);
      if (staged) change(key, { staged });
      const picture = await submitFile(row.file, row.operationId, staged, row.digest);
      if (picture.state === 'accepted') {
        change(key, { state: 'locked', known: { id: picture.meme!, deleted: picture.deleted } });
        return null;
      }
      if (picture.state === 'rejected') {
        change(key, { state: 'locked', problem: '这张图片已退回，可在审核页重新审核' });
        return null;
      }
      remove(key);
      return picture;
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      change(key, { problem: (error as Error).message, staged: undefined });
      return null;
    } finally {
      change(key, { isSending: false });
    }
  }

  // 已成功的行会从表单中移除。断线时把它们的凭据和清单快照留到本批重试完成。
  let interrupted: readonly AddedPicture[] = [];

  /** 返回成功加入的图片、未完成的张数和网络错误。 */
  async function send() {
    const sending = state.get().rows.filter((row) => row.state === 'ready');
    const uploaded = [...interrupted];
    let lost: NoConnection | undefined;
    dismiss();
    state.set({ ...state.get(), isSending: true });
    try {
      await doEach(sending, '正在加入待审核', async ({ key }) => {
        if (!find(key)) return; // 还没有轮到它，就被移除了
        const picture = await sendRow(key);
        if (picture) uploaded.push(picture);
      });
    } catch (error) {
      if (!(error instanceof NoConnection)) throw error;
      lost = error;
    } finally {
      interrupted = lost ? uploaded : [];
      state.set({ ...state.get(), isSending: false });
    }
    const left = sending.filter(({ key }) => find(key)); // 已上传的行已经不见了
    return { uploaded, failed: left.length, lost };
  }

  return { key: nextKey++, state, edit, finishSeries, remove, addFiles, send };
}

async function undoUpload(pictures: AddedPicture[]): Promise<void> {
  const { removed, restored, retry } = await takeBack({ pictures }).finally(notifyInboxChange);
  const text = `已从待审核移除 ${count(removed)} 张，撤销 ${count(restored)} 条清单标注`;
  if (!retry.length) return say(text);

  // 同一张图片可能有多条清单记录。只重试暂时移除不了的图片和对应的清单。
  const blocked = new Set(retry);
  const remaining = pictures.filter(({ digest }) => blocked.has(digest));
  tell(`${text}，还有 ${count(blocked.size)} 张暂时无法移除，请检查文件占用和权限后重试`, {
    buttons: [{ label: '再试一次', action: () => undoUpload(remaining) }],
    isProblem: true,
  });
}

/** 即使弹窗已关闭，也要刷新待审列表并给出本批的撤销入口。 */
export function reportUpload({ uploaded, failed, lost }: Awaited<ReturnType<Upload['send']>>) {
  if (uploaded.length || lost) notifyInboxChange();
  const added = uploaded.filter((row) => row.added).length;
  const existing = uploaded.length - added;
  const result = `已加入待审核 ${count(added)} 张` + (existing ? `，另有 ${count(existing)} 张已在队列` : '');
  const warnings = someOf(uploaded.flatMap(({ warning }) => warning ? [warning] : []));
  afterMessage(() => {
    if (lost) {
      const text = `${result}，还有 ${count(failed)} 张未确认。${lost.message}。重试后可撤销整批上传`;
      tell(warnings ? `${text}。${warnings}` : text, { isProblem: true });
    } else if (!uploaded.length) {
      tell(`${count(failed)} 张图片未加入队列，原因写在图片下面`, { isProblem: true });
    } else {
      const rest = failed > 0 ? `，${count(failed)} 张没有成功` : '';
      const undo = uploaded.some((row) => row.added || row.draft) ? () => undoUpload(uploaded) : undefined;
      if (warnings) {
        tell(`${result}${rest}。${warnings}`, { isProblem: true, buttons: undo ? [{ label: '撤销', action: undo }] : [] });
      } else {
        say(result + rest, undo);
      }
    }
  });
}

// 图片页的上传：每个文件一行，写好名称、合集和标签，然后一起送审。画面在 UploadDialog.tsx。
// 送审几百张要好一会儿，关上弹窗、离开图片页以后也会接着做完，所以这些事不放在组件里。
import { createStore } from '../../../data/store';
import type { Labels } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import type { Draft } from '../../data/drafts';
import { editedAt, readDraft, readStoredDraft, replaceDraft, takeAwayDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { isPicture, NO_FILES, sortFiles } from '../../data/files';
import { names } from '../../data/library';
import { count } from '../../format';
import { splitTags } from '../../labels';
import { attempt, dismiss, doEach, tell } from '../../messages';

const CHECKED_TOGETHER = 4;

/** 一个文件 */
export interface UploadRow {
  readonly key: number;
  /** 回包丢失时，重试沿用同一次送审的标识 */
  readonly operationId: string;
  readonly file: File;
  readonly url: string;
  /** manifest.json 或者草稿里的名称、合集和标签 */
  readonly labels: Labels;
  /** 名称的输入框里写着的 */
  readonly name: string;
  /** 标签的输入框里写着的 */
  readonly tags: string;
  /** 选好的合集，'' 是没有合集 */
  readonly series: string;
  /** 正在写的新合集。没有在写就是 null */
  readonly newSeries: string | null;
  /** 在这里写过名称、合集或标签 */
  readonly isEdited: boolean;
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

interface UploadState {
  readonly rows: readonly UploadRow[];
  /** 可以选的合集，新写的排在后面 */
  readonly series: readonly string[];
  readonly isSending: boolean;
}

export type Upload = ReturnType<typeof createUpload>;

/** 打开着的上传弹窗。上一个还在送审时，可以再开一个 */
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
function labelsIn({ labels, name, tags, series, newSeries }: UploadRow): Labels {
  return {
    name: name.trim() || null,
    tag: tags === textOf(labels.tag) ? labels.tag : splitTags(tags),
    series: (newSeries ?? series).trim() || null,
  };
}

const withLabels = (labels: Labels) => ({
  labels,
  name: labels.name ?? '',
  tags: textOf(labels.tag),
  series: labels.series ?? '',
});

let nextKey = 1;

const newRow = (file: File, labels: Draft = { tag: [], series: null }): UploadRow => ({
  key: nextKey++,
  operationId: crypto.randomUUID(),
  file,
  url: URL.createObjectURL(file), // 它只指向磁盘上的文件，不占内存，所以不用 revoke
  ...withLabels({ ...labels, name: labels.name ?? null }),
  newSeries: null,
  isEdited: false,
  digest: '',
  state: 'checking',
  isSending: false,
  problem: '',
  known: null,
});

function createUpload() {
  const state = createStore<UploadState>({
    rows: [],
    series: names.get().series.map(({ name }) => name),
    isSending: false,
  });
  const find = (key: number) => state.get().rows.find((row) => row.key === key);
  // 断网重试时，仍要认得本行临时写入的草稿。编辑保存失败时，记住当时的旧值。
  const staged = new Map<number, number>();
  const unsaved = new Map<number, string>();

  function addSeries(...added: string[]) {
    const { series } = state.get();
    state.set({ ...state.get(), series: [...new Set([...series, ...added.filter(Boolean)])] });
  }
  function change(key: number, next: Partial<UploadRow>) {
    const { rows } = state.get();
    state.set({ ...state.get(), rows: rows.map((row) => (row.key === key ? { ...row, ...next } : row)) });
  }
  function remove(key: number) {
    staged.delete(key);
    unsaved.delete(key);
    state.set({ ...state.get(), rows: state.get().rows.filter((row) => row.key !== key) });
  }

  function saveEdit(row: UploadRow, digest: string) {
    staged.delete(row.key);
    if (replaceDraft(digest, labelsIn(row))) unsaved.delete(row.key);
    else unsaved.set(row.key, JSON.stringify(readStoredDraft(digest)));
  }

  /** 用户在这一行里写了什么。每改一下就存成草稿，关掉窗口再选这个文件时还在 */
  function edit(key: number, next: Partial<UploadRow>) {
    change(key, { ...next, isEdited: true });
    const row = find(key);
    if (row?.digest) saveEdit(row, row.digest);
  }
  /** 新合集写完了。什么都没有写，就是没有合集 */
  function finishSeries(key: number) {
    const name = find(key)?.newSeries?.trim() ?? '';
    addSeries(name);
    change(key, { series: name, newSeries: null });
  }

  /** 问后台能不能收这个文件。连不上后台时，这一行什么也不改 */
  async function check({ key, file }: UploadRow): Promise<void> {
    try {
      if (!(await isPicture(file))) throw new Error('只收 JPG 和 PNG');
      const { digest, existing } = await api.inspect(file);
      if (existing) {
        change(key, { state: 'locked', known: existing });
        return;
      }
      const row = find(key);
      if (!row) return; // 已经移除了
      const draft = readDraft(digest, row.labels.name); // 在这里或者审核页写过的，比 manifest.json 里的要紧
      if (row.isEdited) saveEdit(row, digest);
      else if (draft?.series) addSeries(draft.series);
      const saved = draft && !row.isEdited && withLabels(draft);
      change(key, { digest, state: 'ready', ...saved });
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
      // 连不上后台时，还有没检查的。让它们也能按“送审”，那时再检查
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

  /** 送审一行。成功时返回送审凭据，这一行就不见了。连不上后台时，这一行什么也不改 */
  async function sendRow(key: number) {
    if (!find(key)!.digest) await check(find(key)!);
    const row = find(key);
    if (!row || !row.digest || row.state === 'locked') return null;
    const labels = labelsIn(row);
    change(key, { isSending: true });
    try {
      const draft = readStoredDraft(row.digest);
      const previous = unsaved.get(key);
      if (previous !== undefined && previous !== JSON.stringify(draft)) {
        throw new Error('草稿已在别处修改，请核对后重新编辑');
      }
      if (previous !== undefined || draft?.name === undefined) {
        const next = draft && !row.isEdited ? { ...draft, name: labels.name } : labels;
        if (!replaceDraft(row.digest, next)) throw new Error('无法保存草稿，请检查浏览器存储空间后重试');
        unsaved.delete(key);
        if (!draft && !row.isEdited) staged.set(key, editedAt(row.digest));
      }
      const result = await api.addToInbox(row.file, row.operationId);
      if (result.digest !== row.digest) throw new Error('文件已改变，请到审核页核对图片');
      if (!result.added) {
        const stagedAt = staged.get(key);
        if (stagedAt !== undefined && stagedAt === editedAt(row.digest) &&
            JSON.stringify(labels) === JSON.stringify(readStoredDraft(row.digest))) {
          takeAwayDraft(row.digest);
        }
        if (result.meme != null) {
          change(key, { state: 'locked', known: { id: result.meme, deleted: result.deleted } });
        } else {
          change(key, { state: 'locked', problem: result.state === 'rejected' ? '已退回，请到审核页查看' : '已在待审核队列' });
        }
        return null;
      }
      remove(key);
      return result;
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      change(key, { problem: (error as Error).message });
      return null;
    } finally {
      change(key, { isSending: false });
    }
  }

  /** 一起送审。返回送审好的，还有几张没有，和做到一半连不上后台时的错误 */
  async function send() {
    const sending = state.get().rows.filter((row) => row.state === 'ready');
    const uploaded = new Map<string, string>();
    let lost: NoConnection | undefined;
    dismiss();
    state.set({ ...state.get(), isSending: true });
    try {
      await doEach(sending, '正在送审', async ({ key }) => {
        if (!find(key)) return; // 还没有轮到它，就被移除了
        const picture = await sendRow(key);
        if (picture?.undo_token) uploaded.set(picture.digest, picture.undo_token);
      });
    } catch (error) {
      if (!(error instanceof NoConnection)) throw error;
      lost = error;
    } finally {
      state.set({ ...state.get(), isSending: false });
    }
    const left = sending.filter(({ key }) => find(key)); // 送审好的那些行已经不见了
    return { uploaded, failed: left.length, lost };
  }

  return { key: nextKey++, state, edit, finishSeries, remove, addFiles, send };
}

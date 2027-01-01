// 从电脑里来的文件：用按钮选的、拖进页面的，和文件夹里写着名称、合集和标签的 manifest.json。
import { LONGEST_NAME } from '../labels';
import { attempt } from '../messages';
import { checkReadable } from './api';
import type { Draft } from './drafts';

const MANIFEST = 'manifest.json'; // 格式见 docs/IMPORT.md
const HIDDEN = /^(\..*|desktop\.ini|thumbs\.db)$/i; // 系统放在文件夹里的，用户看不见它们
const inOrder = new Intl.Collator('en', { numeric: true }); // 2.jpg 排在 10.jpg 前面

/** 选来的或者拖来的 */
export interface FileSelection {
  readonly files: readonly File[];
  /** 文件夹只读第一层，这是里面还有几个文件夹没有读 */
  readonly folders: number;
}

export const NO_FILES: FileSelection = { files: [], folders: 0 };

const input = document.createElement('input');
input.type = 'file';

/** 浏览器把里面的文件夹也一起读了，那里的文件路径长一些，例如 图片/旧的/1.jpg */
function firstLevelOf(all: readonly File[]): FileSelection {
  const pathOf = (file: File) => file.webkitRelativePath.split('/');
  const inner = all.filter((file) => pathOf(file).length > 2).map((file) => pathOf(file)[1]);
  return {
    files: all.filter((file) => pathOf(file).length <= 2),
    folders: new Set(inner.filter((name) => !HIDDEN.test(name))).size,
  };
}

/** 打开系统的窗口选文件：默认选几张图片，也可以只选一张，或者选整个文件夹。没有选时 files 是空的 */
export function chooseFiles({ folder = false, many = true, archive = false } = {}): Promise<FileSelection> {
  input.webkitdirectory = folder;
  input.multiple = many;
  input.accept = folder ? '' : 'image/jpeg,image/png,.img' + (archive ? ',image/gif,.gif' : '');
  input.value = '';
  return new Promise((resolve) => {
    input.onchange = () => resolve(firstLevelOf([...(input.files ?? [])]));
    input.oncancel = () => resolve(NO_FILES);
    input.click();
  });
}

/* ---------- 拖进来的文件 ---------- */

const fileOf = (entry: FileSystemFileEntry) => new Promise<File>((resolve, reject) => entry.file(resolve, reject));
const isFile = (entry: FileSystemEntry): entry is FileSystemFileEntry => entry.isFile;

async function entriesIn(folder: FileSystemDirectoryEntry): Promise<readonly FileSystemEntry[]> {
  const reader = folder.createReader();
  const entries: FileSystemEntry[] = [];
  for (;;) {
    const some = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject)); // 一次最多 100 个
    if (some.length === 0) return entries;
    entries.push(...some);
  }
}

async function readDropped(item: File | FileSystemEntry): Promise<FileSelection> {
  if (item instanceof File) return { files: [item], folders: 0 };
  if (isFile(item)) return { files: [await fileOf(item)], folders: 0 };
  const entries = await entriesIn(item as FileSystemDirectoryEntry);
  return {
    files: await Promise.all(entries.filter(isFile).map(fileOf)),
    folders: entries.filter(({ isDirectory, name }) => isDirectory && !HIDDEN.test(name)).length,
  };
}

async function droppedFiles({ items }: DataTransfer): Promise<FileSelection> {
  // 这个事件一过，items 就空了，所以要先把里面的东西都取出来
  const dropped = [...items]
    .filter(({ kind }) => kind === 'file')
    .map((item) => item.webkitGetAsEntry() ?? item.getAsFile())
    .filter((item) => item !== null);
  try {
    const found = await Promise.all(dropped.map(readDropped));
    return {
      files: found.flatMap(({ files }) => files),
      folders: found.reduce((sum, { folders }) => sum + folders, 0),
    };
  } catch {
    throw new Error('读不了拖进来的文件，请用按钮选');
  }
}

/** 在 area 上松开拖来的文件时，做 action。拖着经过的时候，area 有 data-over。返回的函数用来停止 */
export function onDrop(area: HTMLElement, action: (selection: FileSelection) => unknown): () => void {
  const listening = new AbortController();
  const { signal } = listening;
  // 里面的 area 接住了，外面的就不管。拖的是一段文字时，不要挡住它落进输入框
  const isMine = (event: DragEvent) => !event.defaultPrevented && event.dataTransfer?.types.includes('Files');

  area.addEventListener(
    'dragover',
    (event) => {
      if (!isMine(event)) return;
      event.preventDefault();
      area.dataset.over = '';
    },
    { signal },
  );
  area.addEventListener(
    'dragleave',
    (event) => {
      if (!area.contains(event.relatedTarget as Node | null)) delete area.dataset.over;
    },
    { signal },
  );
  area.addEventListener(
    'drop',
    (event) => {
      if (!isMine(event)) return;
      event.preventDefault();
      delete area.dataset.over;
      const selection = droppedFiles(event.dataTransfer!);
      void attempt(async () => action(await selection));
    },
    { signal },
  );
  return () => {
    listening.abort();
    delete area.dataset.over;
  };
}

/* ---------- 整理选来的文件 ---------- */

/** 只用文件头分流。完整性、扩展名和每一帧的限制都由后台检查。 */
async function imageFormat(file: File) {
  await checkReadable(file);
  const bytes = new Uint8Array(await file.slice(0, 6).arrayBuffer());
  const [first, second, third] = bytes;
  const isJpeg = first === 0xff && second === 0xd8 && third === 0xff;
  const isPng = first === 0x89 && second === 0x50 && third === 0x4e;
  if (isJpeg || isPng) return 'static';
  return /^GIF8[79]a$/.test(String.fromCharCode(...bytes)) ? 'gif' : null;
}

/** 头像仍只收 JPG 和 PNG。 */
export const isPicture = async (file: File) => (await imageFormat(file)) === 'static';

export async function archiveFormat(file: File) {
  const format = await imageFormat(file);
  if (!format) throw new Error('只收 JPG、PNG 和 GIF 图片');
  if (format === 'gif' && file.size > 10 * 1024 * 1024) throw new Error('GIF 不能超过 10 MiB');
  return format;
}

/** 以前的记事本会存成 GBK，当成 UTF-8 来读，里面的中文就成了乱码 */
async function textOf(file: File): Promise<string> {
  const bytes = await file.arrayBuffer();
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder('gb18030').decode(bytes);
  }
}

const isTable = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

function checkName(name: unknown): string {
  const trimmed = typeof name === 'string' ? name.trim() : '';
  if (!trimmed || [...trimmed].length > LONGEST_NAME) throw new Error(`名称、合集和标签要写 1 到 ${LONGEST_NAME} 个字`);
  return trimmed;
}

function checkLabels(value: unknown): Draft {
  if (!isTable(value) || Object.keys(value).some((key) => key !== 'name' && key !== 'tag' && key !== 'series')) {
    throw new Error('每张图片只能写 name、tag 和 series');
  }
  const { name, tag = [], series = null } = value;
  if (!Array.isArray(tag)) throw new Error('tag 要写成数组，例如 ["大笑"]');
  return {
    name: name == null ? name : checkName(name),
    tag: [...new Set(tag.map(checkName))],
    series: series === null ? null : checkName(series),
  };
}

/** 有一处不对就整个不收，不然有的图片会悄悄少了名称或标签 */
async function readManifest(manifest: File, files: readonly File[]): Promise<ReadonlyMap<string, Draft>> {
  const names = new Set(files.map(({ name }) => name));
  if (names.size < files.length) throw new Error(`有文件同名，分不清 ${MANIFEST} 说的是哪一个，请分开选`);
  let table: unknown;
  try {
    table = JSON.parse(await textOf(manifest));
  } catch {
    throw new Error(`${MANIFEST} 读不了，看看是不是少了引号或逗号`);
  }
  if (!isTable(table)) throw new Error(`${MANIFEST} 要写成文件名和标签的对应表`);
  const labels = new Map<string, Draft>();
  for (const [name, value] of Object.entries(table)) {
    if (!names.has(name)) throw new Error(`${MANIFEST} 里的 ${name} 不在选来的文件里`);
    try {
      const draft = checkLabels(value);
      // 空对象没有标注。明确给出的 tag: []、series: null 也要存成草稿。
      if (isTable(value) && Object.keys(value).length) labels.set(name, draft);
    } catch (error) {
      throw new Error(`${MANIFEST} 里的 ${name}：${(error as Error).message}`);
    }
  }
  return labels;
}

export interface SortedFiles {
  /** 按名字排好，隐藏的去掉了。里面可能还有不是图片的，用 isPicture 看 */
  readonly files: readonly File[];
  /** manifest.json 里写的，文件名 → 名称、合集和标签。没有写就是空的 */
  readonly labels: ReadonlyMap<string, Draft>;
}

export async function sortFiles(selected: readonly File[]): Promise<SortedFiles> {
  const wanted = selected.filter(({ name }) => !HIDDEN.test(name)).sort((a, b) => inOrder.compare(a.name, b.name));
  const files = wanted.filter(({ name }) => name !== MANIFEST);
  const manifests = wanted.filter(({ name }) => name === MANIFEST);
  if (files.length === 0) throw new Error('没有找到图片，请选直接放着图片的文件夹');
  if (manifests.length > 1) throw new Error(`一次只能有一个 ${MANIFEST}，请分开选`);
  return { files, labels: manifests[0] ? await readManifest(manifests[0], files) : new Map() };
}

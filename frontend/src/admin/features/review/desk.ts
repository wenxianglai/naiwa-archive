// 审核台：队列里有哪些图片，打开的是哪一张，通过、退回，和收新图片。画面在 pages/ReviewPage.tsx。
// 加一个文件夹要好一会儿，离开这个页面以后也会接着加完，所以这些事不放在组件里。
import { flushSync } from 'react-dom';
import { createStore } from '../../../data/store';
import type { Entry, EntryState } from '../../data/api';
import { api, imageOf, NoConnection, waitingImageOf } from '../../data/api';
import { dropDraft, keepDraft, onDraftElsewhere, readDraft } from '../../data/drafts';
import type { FileSelection } from '../../data/files';
import { names } from '../../data/library';
import { waiting } from '../../data/status';
import { codeOf, count, mention } from '../../format';
import type { LabelField, LabelForm } from '../../labels';
import { focusedField, formOf, labelsIn } from '../../labels';
import { afterMessage, dismiss, say, tell } from '../../messages';
import type { Batch } from './intake';
import { addToInbox, describeBatch, prepareBatch, takeBack } from './intake';

interface Desk {
  /** inbox/ 里的所有图片，三个标签页的都在里面 */
  readonly entries: readonly Entry[];
  readonly folder: string;
  readonly tab: EntryState;
  readonly query: string;
  /** 队列里的图片：打开的标签页里的，正在搜索时只有找到的 */
  readonly list: readonly Entry[];
  /** 画面上的图片。新的一张还没读好时，它是上一张。队列是空的就没有 */
  readonly shown?: Entry;
  /** 画面上图片的 <img>，后面是馆里很像的那张 */
  readonly images: readonly HTMLImageElement[];
  /** 画面上这张图片的名称、合集和标签 */
  readonly form: LabelForm;
  /** 换了图片，或者别的地方改了草稿，就加一。编辑控件看到它变了，就从头来过 */
  readonly formNumber: number;
  /** 换上来以前，正在写上一张的哪一格 */
  readonly wasWriting: LabelField | null;
  /** 正在选为什么退回 */
  readonly isAsking: boolean;
  readonly reason: string | null;
  readonly problem: string;
}

const NEW_DESK: Desk = {
  entries: [],
  folder: '',
  tab: 'waiting',
  query: '',
  list: [],
  images: [],
  form: formOf({ name: null, tag: [], series: null }),
  formNumber: 0,
  wasWriting: null,
  isAsking: false,
  reason: null,
  problem: '',
};

export const desk = createStore(NEW_DESK);

let wanted: string | undefined; // 要打开的图片的 digest
let lastOpen: Partial<Record<EntryState, string>> = {}; // 每个标签页离开时打开的图片，也是 digest
const images = new Map<string, HTMLImageElement>(); // 地址 → <img>

/** 改审核台，画面马上跟着变。所以改完以后，就可以找新的按钮给它焦点 */
function update(change: Partial<Desk>): void {
  flushSync(() => desk.set({ ...desk.get(), ...change }));
}

/** 打开页面时叫。digest 是地址里的图片，没有就打开最前面的一张 */
export async function openDesk(digest = ''): Promise<void> {
  wanted = undefined;
  lastOpen = {};
  images.clear();
  desk.set(NEW_DESK);
  await read();
  await goTo(digest);
}

export const entriesIn = (tab: EntryState) => desk.get().entries.filter(({ state }) => state === tab);

function listShown(): readonly Entry[] {
  const { tab, query } = desk.get();
  const words = query.trim().toLowerCase();
  return entriesIn(tab).filter((entry) => {
    const { name, tag = [], series } = readDraft(entry.digest) ?? {};
    const code = entry.meme && codeOf(entry.meme);
    // 没有的，join 会留空
    const texts = [entry.name, name, entry.title, code, entry.reason, entry.similar && '可能重复', series, ...tag];
    return texts.join(' ').toLowerCase().includes(words);
  });
}

/** 决定以后打开的图片：下一张，没有下一张就是上一张 */
function neighborOf({ digest }: Entry): Entry | undefined {
  const { list } = desk.get();
  const at = list.findIndex((entry) => entry.digest === digest);
  return list[at + 1] ?? list[at - 1];
}

async function read(): Promise<void> {
  const [inbox, allNames] = await Promise.all([api.inbox(), api.names()]);
  names.set(allNames); // 刚通过的图片可能带来了新的合集和标签
  desk.set({ ...desk.get(), entries: inbox.pictures, folder: inbox.folder });
  waiting.set(entriesIn('waiting').length); // 这里已经数过了，不用再问后台
}

/** 重新画队列，再打开 digests 里第一张在队列里的图片。都不在时，打开最前面的一张 */
async function draw(...digests: (string | undefined)[]): Promise<void> {
  const list = listShown();
  update({ list });
  const found = digests.map((digest) => list.find((entry) => entry.digest === digest));
  await openEntry(found.find(Boolean) ?? list[0]);
}

/** 打开一张图片，它在哪个标签页都可以。搜索可能会挡住它，所以先清空 */
async function goTo(digest: string): Promise<void> {
  const { entries, tab } = desk.get();
  update({ tab: entries.find((entry) => entry.digest === digest)?.state ?? tab, query: '' });
  await draw(digest);
}

const OPEN_ROW = '#queue [aria-pressed="true"]';

/** 打开的图片可能排在很后面，让队列滚动到它那一行。整行都看得见就不动，不然刚点的一行会跑掉 */
export function scrollToRow(): void {
  const row = document.querySelector<HTMLElement>(OPEN_ROW);
  const queue = row?.parentElement;
  if (!row || !queue) return;
  const left = row.offsetLeft - queue.offsetLeft;
  const top = row.offsetTop - queue.offsetTop;
  const isInWidth = left >= queue.scrollLeft && left + row.offsetWidth <= queue.scrollLeft + queue.clientWidth;
  const isInHeight = top >= queue.scrollTop && top + row.offsetHeight <= queue.scrollTop + queue.clientHeight;
  if (!isInWidth || !isInHeight) queue.scrollTo(left, top);
}

/* ---------- 打开一张图片 ---------- */

function imageAt(address: string, name: string): HTMLImageElement {
  const known = images.get(address);
  if (known) return known;
  const image = new Image();
  image.src = address;
  image.alt = name;
  images.set(address, image);
  return image;
}

/** 开始读大图，和馆里很像的那张。返回它们的 <img>，读过的不会再读一遍 */
function loadImages(entry: Entry): readonly HTMLImageElement[] {
  const own = imageAt(waitingImageOf(entry.digest), entry.name);
  return entry.similar ? [own, imageAt(imageOf(entry.similar, 640), codeOf(entry.similar))] : [own];
}

/** 打开一张图片。读好以后，队列、大图、表单和地址才一起换，所以它们说的总是同一张。队列是空的时候，没有 entry */
export async function openEntry(entry?: Entry): Promise<void> {
  const { shown } = desk.get();
  // 已经打开的不用再打开，不然写到一半的标签会不见
  if (entry && entry.digest === wanted && entry.state === shown?.state && entry.similar === shown.similar) return;
  wanted = entry?.digest;
  const loading = entry ? loadImages(entry) : [];
  // 坏了的图片也要打开，这样才能退回它
  await Promise.all(loading.map((image) => image.decode().catch(() => {})));
  if (wanted !== entry?.digest) return; // 读的时候又打开了别的

  update({
    shown: entry,
    images: loading,
    ...formFor(entry),
    isAsking: false,
    reason: usualReason(entry),
    problem: '',
  });
  if (!entry) return;
  scrollToRow();
  const next = neighborOf(entry);
  if (next) loadImages(next);
}

/** 按 ← 和 → 时，打开队列里的上一张或下一张 */
export function walk(step: 1 | -1): void {
  const { list } = desk.get();
  const target = list[list.findIndex((entry) => entry.digest === wanted) + step];
  if (target) void openEntry(target);
}

/* ---------- 名称、合集和标签 ---------- */

function formFor(entry?: Entry) {
  return {
    form: formOf((entry && readDraft(entry.digest)) ?? { name: null, tag: [], series: null }),
    formNumber: desk.get().formNumber + 1,
    wasWriting: focusedField(),
  };
}

/** 每改一下就存成草稿 */
export function changeForm(form: LabelForm): void {
  update({ form });
  keepDraft(desk.get().shown!.digest, labelsIn(form));
}

// 草稿变了，但不是在这个画面上写的：是别的窗口写的，或者 manifest.json 里的
onDraftElsewhere((digest) => {
  const { shown } = desk.get();
  if (shown?.digest === digest && shown.state === 'waiting') update(formFor(shown));
});

/* ---------- 标签页和搜索 ---------- */

export async function switchTab(tab: EntryState): Promise<void> {
  lastOpen[desk.get().tab] = wanted;
  update({ tab });
  await draw(lastOpen[tab]);
}

export async function searchFor(query: string): Promise<void> {
  update({ query });
  await draw(wanted);
}

export async function clearSearch(): Promise<void> {
  document.getElementById('search')?.focus(); // 刚按的按钮马上就不见了
  await searchFor('');
}

/* ---------- 通过、退回、重新审核 ---------- */

/** 打开了别的图片、它还没读好时，画面上还是上一张。这时按下去不算，不然会决定错的那一张 */
function readyEntry(): Entry | undefined {
  const { shown } = desk.get();
  return shown?.digest === wanted ? shown : undefined;
}

/** 对画面上的图片做 action，再打开下一张。没有成功也要重新读，因为可能是别的窗口先决定了 */
async function decide<Result>(entry: Entry, action: () => Promise<Result>): Promise<Result> {
  const next = neighborOf(entry);
  try {
    return await action();
  } finally {
    await read();
    await draw(wanted, next?.digest); // 这时用户已经打开了别的图片，就留在那一张
  }
}

/**
 * 按过的按钮不见了，就把键盘的焦点交给 selector 的按钮。没有图片了，就交给标题。
 * 焦点还在别的地方就不动它，不然正在写名称的人按一下空格，就会通过下一张
 */
function keepFocus(selector: string): void {
  const { activeElement } = document;
  if (activeElement !== document.body && activeElement?.checkVisibility()) return;
  document
    .querySelector<HTMLElement>(desk.get().shown ? selector : '#empty-title')
    ?.focus({ preventScroll: true });
}

export async function accept(): Promise<void> {
  const entry = readyEntry();
  if (!entry) return;
  const labels = labelsIn(desk.get().form);
  const { status, id } = await decide(entry, async () => {
    const result = await api.accept(entry, labels);
    dropDraft(entry.digest); // 图片已经在图库里了，草稿用不着了
    return result;
  });
  keepFocus('#accept');
  if (status === 'duplicate') say(`${codeOf(id)} 已经在图库里了`);
  else say(`${mention({ id, name: labels.name })}已通过`, () => undoAccept(id, labels.name));
}

/** 图库从来不删除图片，所以撤销通过就是下架 */
async function undoAccept(id: number, name: string | null): Promise<void> {
  const library = await api.pictures();
  await api.takeDown(library.filter((picture) => picture.id === id));
  await read(); // 画面上的图片可能只和这一张像
  await draw(wanted);
  say(`${mention({ id, name })}已下架，在图片页可以再上架`);
}

export const REASONS = ['不是奶蛙', '重复了', '太模糊', '带广告', '不合适'];
const usualReason = (entry?: Entry) => (entry?.similar ? '重复了' : null);

/** 把“退回”和“通过”换成“为什么退回” */
export function askReason(): void {
  update({ isAsking: true, reason: usualReason(desk.get().shown), problem: '' });
  const picked = document.querySelector<HTMLElement>('#reasons [aria-pressed="true"]');
  (picked ?? document.querySelector<HTMLElement>('#reasons button'))?.focus();
}

export function stopAsking(): void {
  update({ isAsking: false });
  document.getElementById('open-reject')?.focus();
}

export const pickReason = (reason: string) => update({ reason, problem: '' });

export async function reject(): Promise<void> {
  const entry = readyEntry();
  if (!entry) return;
  const { reason } = desk.get();
  if (!reason) {
    update({ problem: '请选一个原因' });
    return;
  }
  await decide(entry, () => api.reject(entry, reason));
  keepFocus('#open-reject');
  say(`${entry.name} 已退回`, () => reopen(entry));
}

async function reopen(entry: Entry): Promise<void> {
  await api.reopen(entry);
  await read();
  await goTo(entry.digest);
  keepFocus('#open-reject');
}

export async function reopenShown(): Promise<void> {
  const entry = readyEntry();
  if (entry) await reopen(entry);
}

/* ---------- 收新图片 ---------- */

let queued: Promise<unknown> = Promise.resolve(); // 一批一批地加，后面的等前面的做完，没有谁被漏掉

function enqueue(work: () => Promise<void>): Promise<void> {
  const job = queued.then(work);
  queued = job.catch(() => {}); // 这批不管成不成，下一批都要能接着加
  return job;
}

/** 选来的或者拖来的文件 */
export async function takeFiles(selection: FileSelection): Promise<void> {
  if (selection.files.length === 0 && selection.folders === 0) return; // 在系统的窗口里按了取消
  dismiss();
  await enqueue(async () => addBatch(await prepareBatch(selection)));
}

/** 加一批文件，再打开新来的第一张 */
async function addBatch(batch: Batch): Promise<void> {
  const before = wanted;
  try {
    await addToInbox(batch);
    await read();
  } catch (error) {
    if (!(error instanceof NoConnection)) throw error;
    const goOn = { label: '再试一次', action: () => enqueue(() => addBatch(batch)) };
    const text = `${describeBatch(batch)}。${error.message}`;
    afterMessage(() => tell(text, { buttons: [goOn], isProblem: true }));
    return;
  }

  // 一个文件夹要加好一会儿。这时去看了别的图片，或者正在搜索、写名称和标签、选退回的原因，就留在那里
  const isWriting = document.activeElement?.closest('#labels, .search') != null;
  const isBusy = wanted !== before || isWriting || desk.get().isAsking;
  const first = batch.pictures.find(({ added }) => added) ?? batch.pictures.find(({ state }) => state === 'waiting');
  if (first && !isBusy) await goTo(first.digest);
  else await draw(wanted);
  keepFocus(OPEN_ROW);

  const undo = { label: '撤销', action: () => undoBatch(batch, before) };
  const buttons = batch.pictures.some(({ added }) => added) ? [undo] : [];
  afterMessage(() => tell(describeBatch(batch), { buttons, isProblem: batch.refused.length > 0 }));
}

/** 从队列里拿走这批新加的图片，再打开加以前的那一张 */
async function undoBatch(batch: Batch, before?: string): Promise<void> {
  const number = await takeBack(batch);
  await read();
  await draw(wanted, before);
  keepFocus(OPEN_ROW);

  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const left = entriesIn('waiting').filter(({ digest }) => added.includes(digest)).length;
  const text = `从队列里拿走了 ${count(number)} 张`;
  if (left === 0) say(text);
  else {
    tell(`${text}，还有 ${count(left)} 张没有拿走。可以再试一次，或者从 inbox 文件夹里删除`, {
      buttons: [{ label: '再试一次', action: () => undoBatch(batch, before) }],
      isProblem: true,
    });
  }
}

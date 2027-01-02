// 审核台：队列里有哪些图片，打开的是哪一张，通过、退回，和收新图片。画面在 pages/ReviewPage.tsx。
// 加一个文件夹要好一会儿，离开这个页面以后也会接着加完，所以这些事不放在组件里。
import { flushSync } from 'react-dom';
import { createStore } from '../../../data/store';
import type { Analysis, DownloadItem, Entry, EntryState, ModelReview, RestoreIssue } from '../../data/api';
import { api, imageOf, NoConnection, restoredImageOf, waitingImageOf } from '../../data/api';
import { dropDraft, keepDraft, onDraftElsewhere, readDraft } from '../../data/drafts';
import type { InboxScan } from '../../data/api';
import type { FileSelection } from '../../data/files';
import { names } from '../../data/library';
import { loadInbox, showWaiting, useInboxRefresh } from '../../data/status';
import { codeOf, count, mention } from '../../format';
import type { LabelField, LabelForm } from '../../labels';
import { focusedField, formOf, labelsIn } from '../../labels';
import { afterMessage, dismiss, say, tell } from '../../messages';
import type { Batch, ChooseLarger, FileBatch } from './intake';
import { addToInbox, describeBatch, downloadPictures, prepareBatch, takeBack } from './intake';
import { filterEntries, reviewDefaults, type Filters } from './filters';
import type { Group } from './opinion';
import { doubtAbout, isIn, labelsFor, remarkOn, sameSuggestion, suggestionFor } from './opinion';
import type { Round } from './together';
import { acceptRound, describeRound } from './together';

export interface StageImages {
  readonly original: HTMLImageElement;
  readonly restored?: HTMLImageElement;
  readonly other?: HTMLImageElement;
}

export const PAGE_SIZE = 10;

interface Desk {
  /** 待审、退回和旧后台返回的已通过记录。图片只加载当前页。 */
  readonly entries: readonly Entry[];
  readonly acceptedTotal?: number;
  readonly history?: { offset: number; total: number };
  readonly loadingMore?: boolean;
  readonly moreProblem?: { message: string; retry: () => Promise<void> };
  readonly loadingPage?: boolean;
  readonly pageProblem?: { message: string; retry: () => Promise<void> };
  readonly folder: string;
  readonly analysis: 'off' | 'local' | 'light' | 'cloud';
  readonly inboxRevision?: string;
  readonly localVersion: number;
  readonly tab: EntryState;
  /** 待审核里只看哪一组 */
  readonly group: Group;
  readonly filters: Filters;
  readonly query: string;
  /** 队列里的图片：打开的标签页和组里的，正在搜索时只有找到的 */
  readonly list: readonly Entry[];
  /** 正在编辑的图片不再符合筛选条件时，切图前仍显示它，但不参与批量操作。 */
  readonly pinned?: string;
  /** 画面上的图片。新的一张还没读好时，它是上一张。队列是空的就没有 */
  readonly shown?: Entry;
  /** 画面上图片的 <img>，包含原图、修复后（若有）以及和它很像的那张 */
  readonly images?: StageImages;
  /** 画面上这张图片的名称、合集和标签 */
  readonly form: LabelForm;
  /** 手动清空过、浏览器没能保存草稿时，也不能再自动填写 */
  readonly edited: boolean;
  /** 换了图片，或者别的地方改了草稿，就加一。编辑控件看到它变了，就从头来过 */
  readonly formNumber: number;
  /** 换上来以前，正在写上一张的哪一格 */
  readonly wasWriting: LabelField | null;
  /** 正在选为什么退回 */
  readonly isAsking: boolean;
  readonly reason: string | null;
  readonly problem: string;
  /** 正在一起通过的图片的 digest。它们马上离开队列，不然会有人去改一张刚通过的 */
  readonly accepting: ReadonlySet<string>;
}

const NEW_DESK: Desk = {
  entries: [],
  folder: '',
  analysis: 'off',
  localVersion: 0,
  tab: 'waiting',
  group: 'all',
  filters: reviewDefaults,
  query: '',
  list: [],
  form: formOf({ name: null, tag: [], series: null }),
  edited: false,
  formNumber: 0,
  wasWriting: null,
  isAsking: false,
  reason: null,
  problem: '',
  accepting: new Set(),
};

export const desk = createStore(NEW_DESK);

let wanted: string | undefined; // 要打开的图片的 digest
let lastOpen: Partial<Record<EntryState, string>> = {}; // 每个标签页离开时打开的图片，也是 digest
const images = new Map<string, HTMLImageElement>(); // 地址 → <img>
let historyRequest: AbortController | undefined;
let searchTimer: number | undefined;

export function cancelHistory() {
  historyRequest?.abort();
  historyRequest = undefined;
  if (searchTimer !== undefined) window.clearTimeout(searchTimer);
  searchTimer = undefined;
}

/** 改审核台，画面马上跟着变。所以改完以后，就可以找新的按钮给它焦点 */
function update(change: Partial<Desk>): void {
  flushSync(() => desk.set({ ...desk.get(), ...change }));
}

/** 刷新或返回时按历史记录恢复筛选，页码仍由选中图决定。 */
export async function openDesk(digest = '', view?: Pick<Desk, 'tab' | 'group' | 'filters' | 'query'>): Promise<void> {
  cancelHistory();
  wanted = undefined;
  lastOpen = {};
  images.clear();
  desk.set({ ...NEW_DESK, accepting: desk.get().accepting });
  await readInbox(undefined, digest);
  if (view) {
    const { tab, group, filters, query } = view;
    update({ tab, group, filters, query });
    if (tab === 'accepted' && desk.get().acceptedTotal !== undefined) return loadAccepted(0, digest);
    const left = entriesIn('waiting');
    const current = left.find(entry => entry.digest === digest);
    const list = listShown();
    const selected = tab === 'waiting' ? current : list.find(entry => entry.digest === digest);
    update(withSelection(list, selected));
    await openEntry(selected ?? list[0]);
  } else {
    await goTo(digest);
  }
}

export function entriesIn(tab: EntryState, { entries, accepting } = desk.get()): readonly Entry[] {
  return entries.filter(({ digest, state }) => state === tab && (tab !== 'waiting' || !accepting.has(digest)));
}

export function tabCount(tab: EntryState): number {
  if (tab === 'accepted') return desk.get().acceptedTotal ?? entriesIn(tab).length;
  return entriesIn(tab).length;
}

export function batchEntries({ list, pinned } = desk.get()) {
  return pinned ? list.filter((entry) => entry.digest !== pinned) : list;
}

/** 按当前选中项计算所在页，供跨页导航使用。 */
export function queuePage() {
  const { list, shown, history, tab } = desk.get();
  if (history) return { rows: list, start: history.offset, total: history.total };
  const digest = shown?.state === tab ? shown.digest : lastOpen[tab];
  const index = list.findIndex((entry) => entry.digest === digest);
  const start = Math.floor(Math.max(0, index) / PAGE_SIZE) * PAGE_SIZE;
  return { rows: list.slice(start, start + PAGE_SIZE), start, total: list.length };
}

export const entryWith = (digest: string) => desk.get().entries.find((entry) => entry.digest === digest);

function listShown(state = desk.get()): readonly Entry[] {
  const { tab, group, query, filters } = state;
  const words = query.trim().toLowerCase();
  const matches = entriesIn(tab, state).filter((entry) => {
    if (!words) return tab !== 'waiting' || isIn(group, entry);
    const { name, tag, series } = labelsFor(entry);
    const texts = [entry.name, name, entry.title, remarkOn(entry), series, ...tag]; // 没有的，join 会留空
    return (tab !== 'waiting' || isIn(group, entry)) && texts.join(' ').toLowerCase().includes(words);
  });
  return tab === 'waiting' ? filterEntries(matches, filters) : matches;
}

export async function filterBy(filters: Filters): Promise<void> {
  update({ filters });
  await draw(wanted);
}

/** 快照只更新模型判断。读快照时可能已重载队列，或正在等另一张图解码。 */
export function applyScan(before: readonly Entry[], scan: InboxScan): void {
  const state = desk.get();
  const { entries, tab, shown, accepting } = state;
  if (tab !== 'waiting' || entries !== before || shown?.digest !== wanted) return;
  if (shown && (shown.state !== 'waiting' || accepting.has(shown.digest))) return;
  let changed = false;
  const next = entries.map((entry) => {
    if (entry.state !== 'waiting' || accepting.has(entry.digest)) return entry;
    const answer = scan.answers[entry.digest];
    if (entry.model?.answer === answer) return entry;
    changed = true;
    const model = answer ? { tag: [], series: null, ...entry.model, answer } : null;
    return { ...entry, model };
  });
  if (!changed) return;

  const current = shown && next.find((entry) => entry.digest === shown.digest);
  const list = listShown({ ...state, entries: next });
  update({ entries: next, shown: current, ...withSelection(list, current) });
  if (!current && list.length) void openEntry(list[0]);
}

/** 存疑优先时回到队首，其余顺序按相邻项继续。 */
function neighborOf({ digest }: Entry): Entry | undefined {
  const { list, tab, filters } = desk.get();
  if (tab === 'waiting' && filters.order === 'priority') return undefined;
  const at = list.findIndex((entry) => entry.digest === digest);
  return list[at + 1] ?? list[at - 1];
}

let requested = 0;
let applied = 0;

export async function readInbox(signal?: AbortSignal, focus = ''): Promise<void> {
  const request = ++requested;
  const [inbox, allNames] = await Promise.all([loadInbox(signal, focus), api.names()]);
  // 如果刷新和人工审核同时在读，以较新的成功响应为准。
  if (signal?.aborted || request < applied) return;
  applied = request;
  names.set(allNames); // 刚通过的图片可能带来了新的合集和标签
  // 只使用后台明确启用的通道。没有模型配置时，仍可直接人工审核。
  const analysis = inbox.inbox_revision !== undefined ? 'cloud' : inbox.light ? 'light'
    : inbox.allow_local_analysis === true ? 'local' : 'off';
  desk.set({
    ...desk.get(), entries: inbox.pictures, folder: inbox.folder, analysis,
    inboxRevision: inbox.inbox_revision, localVersion: inbox.localVersion, acceptedTotal: inbox.accepted_total,
    ...(focus && inbox.focus_accepted && { tab: 'accepted' as const }),
  });
  showWaiting(entriesIn('waiting').length);
}

async function loadAccepted(page: number, focus = '', last = false): Promise<void> {
  cancelHistory();
  const controller = new AbortController();
  historyRequest = controller;
  wanted = undefined;
  update({ loadingPage: true, pageProblem: undefined, loadingMore: false, moreProblem: undefined });
  try {
    const data = await api.acceptedPage(page, desk.get().query.trim(), focus, controller.signal);
    if (controller.signal.aborted) return;
    const list = data.pictures;
    update({ list, pinned: undefined, acceptedTotal: data.accepted_total, history: { offset: data.offset, total: data.total } });
    await openEntry(list.find((entry) => entry.digest === focus) ?? (last ? list.at(-1) : list[0]));
  } catch (error) {
    if (!controller.signal.aborted) {
      update({ pageProblem: { message: (error as Error).message, retry: () => loadAccepted(page, focus, last) } });
    }
  } finally {
    if (historyRequest === controller) {
      historyRequest = undefined;
      update({ loadingPage: false });
    }
  }
}

/** 接上已通过队列相邻的记录，不切换正在审核的图片。 */
export async function extendAccepted(step: 1 | -1): Promise<void> {
  const { tab, history, list, query, loadingPage, loadingMore, pageProblem } = desk.get();
  if (tab !== 'accepted' || !history || loadingPage || loadingMore || pageProblem) return;
  const offset = step < 0 ? history.offset - PAGE_SIZE : history.offset + list.length;
  if (offset < 0 || offset >= history.total) return;
  const controller = new AbortController();
  historyRequest = controller;
  update({ loadingMore: true, moreProblem: undefined });
  try {
    const data = await api.acceptedPage(Math.floor(offset / PAGE_SIZE), query.trim(), '', controller.signal);
    if (controller.signal.aborted) return;
    if (data.offset !== offset || !data.pictures.length) {
      await loadAccepted(0, wanted);
      return;
    }
    const incoming = step < 0 ? [...data.pictures, ...list] : [...list, ...data.pictures];
    const distinct = new Set(incoming.map((entry) => entry.digest));
    if (distinct.size !== incoming.length) {
      await loadAccepted(0, wanted);
      return;
    }
    const queue = document.querySelector<HTMLElement>('#queue');
    const first = queue?.querySelector('.q');
    const top = first?.getBoundingClientRect().top;
    update({
      list: incoming,
      acceptedTotal: data.accepted_total,
      history: { offset: Math.min(offset, history.offset), total: data.total },
    });
    if (step < 0 && queue && first && top !== undefined) {
      queue.scrollTop += first.getBoundingClientRect().top - top;
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      update({ moreProblem: { message: (error as Error).message, retry: () => extendAccepted(step) } });
    }
  } finally {
    if (historyRequest === controller) {
      historyRequest = undefined;
      update({ loadingMore: false });
    }
  }
}

/** 重新画队列，再打开 digests 里第一张在队列里的图片。都不在时，打开最前面的一张 */
export async function movePage(step: 1 | -1, last = false): Promise<void> {
  const { list, history, loadingPage } = desk.get();
  const { start, total } = queuePage();
  const next = start + step * PAGE_SIZE;
  if (loadingPage || next < 0 || next >= total) return;
  if (history) return loadAccepted(next / PAGE_SIZE, '', last);
  await openEntry(list[next + (last ? PAGE_SIZE - 1 : 0)]);
}

/** 后台刷新时保留搜索条件和当前输入。批量页自行筛选、排序，不用打开大图。 */
export function useReviewRefresh(active = true, view: 'single' | 'batch' = 'single') {
  const state = desk.use();
  const batch = view === 'batch';
  const refresh = useInboxRefresh(active, state.localVersion, async (signal) => {
    await readInbox(signal);
    if (!signal.aborted && !batch) await refreshSelection();
  });
  return { state, refresh, active, batch };
}

function withSelection(list: readonly Entry[], current?: Entry) {
  const pinned = current && !list.includes(current) ? current : undefined;
  return { list: pinned ? [pinned, ...list] : list, pinned: pinned?.digest };
}

async function refreshSelection() {
  const { shown, edited, isAsking, accepting, tab } = desk.get();
  if (tab === 'accepted' && desk.get().acceptedTotal !== undefined) {
    if (!desk.get().loadingPage) await loadAccepted(0, wanted);
    return;
  }
  const current = wanted && shown?.digest === wanted && !accepting.has(wanted) ? entryWith(wanted) : undefined;
  const keep = current?.state === tab && (edited || isAsking || focusedField()) ? current : undefined;
  const selection = withSelection(listShown(), keep);
  update(selection);
  await openEntry(selection.list.find((entry) => entry.digest === wanted) ?? selection.list[0]);
}

/** 重新画队列，再打开 digests 里第一张在队列里的图片。都不在时，打开最前面的一张 */
async function draw(...digests: (string | undefined)[]): Promise<void> {
  const { group, tab, acceptedTotal } = desk.get();
  const left = entriesIn('waiting');
  showWaiting(left.length); // 这里已经数过了，不用再问后台
  if (!left.some((entry) => isIn(group, entry))) update({ group: 'all' }); // 这一组都审核完了
  if (tab === 'accepted' && acceptedTotal !== undefined) return loadAccepted(0, digests[0]);
  cancelHistory();
  const list = listShown();
  update({ list, pinned: undefined, history: undefined, loadingPage: false, pageProblem: undefined, loadingMore: false, moreProblem: undefined });
  const found = digests.map((digest) => list.find((entry) => entry.digest === digest));
  await openEntry(found.find(Boolean) ?? list[0]);
}

/** 打开一张图片，它在哪个标签页都可以。搜索和别的组可能会挡住它，所以先清空 */
async function goTo(digest: string): Promise<void> {
  const { tab, group, filters } = desk.get();
  const entry = entryWith(digest);
  update({
    filters: { ...reviewDefaults, order: filters.order, seed: filters.seed },
    tab: entry?.state ?? tab, group: entry && isIn(group, entry) ? group : 'all', query: '',
  });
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
  if (known && (!known.complete || known.naturalWidth > 0)) return known;
  const image = new Image();
  image.src = address;
  image.alt = name;
  images.set(address, image);
  if (images.size > PAGE_SIZE) images.delete(images.keys().next().value!);
  return image;
}

/** 开始读大图、修复后预览（若有）和跟它很像的那张。返回它们的 <img>，读过的不会再读一遍 */
export function loadPreviewPair({ digest, name, state, restored }: Entry): StageImages {
  const original = imageAt(waitingImageOf(digest), name);
  const restoredImage =
    state === 'waiting' && restored ? imageAt(restoredImageOf(digest, restored), '修复后') : undefined;
  return { original, restored: restoredImage };
}

function loadImages(entry: Entry): StageImages {
  const { similar, twin } = entry;
  const other = similar
    ? imageAt(imageOf(similar, 640), codeOf(similar))
    : twin
      ? imageAt(waitingImageOf(twin), entryWith(twin)?.name ?? '另一张')
      : undefined;
  return { ...loadPreviewPair(entry), other };
}

/** 打开一张图片。读好以后，队列、大图、表单和地址才一起换，所以它们说的总是同一张。队列是空的时候，没有 entry */
export async function openEntry(entry?: Entry): Promise<void> {
  const { shown } = desk.get();
  // 已经打开的不用再打开，不然队列会滚动
  const isSame =
    entry?.state === shown?.state &&
    entry?.restored === shown?.restored &&
    entry?.similar === shown?.similar &&
    entry?.twin === shown?.twin;
  if (entry && entry.digest === wanted && shown?.digest === wanted && isSame) {
    if (entry !== shown) update({ shown: entry, ...suggestedForm(entry) });
    return;
  }
  wanted = entry?.digest;
  const loading = entry ? loadImages(entry) : undefined;
  const decoding = loading
    ? [loading.original, loading.restored, loading.other].filter((img): img is HTMLImageElement => Boolean(img))
    : [];
  // 坏了的图片也要打开，这样才能退回它
  await Promise.all(decoding.map((image) => image.decode().catch(() => {})));
  if (wanted !== entry?.digest) return; // 读的时候又打开了别的
  // 读大图的过程中，待审队列可能收到了这一张的新建议。
  if (entry?.state === 'waiting') {
    const latest = entryWith(entry.digest);
    if (latest?.state === 'waiting' && !sameSuggestion(entry.suggestion, latest.suggestion)) {
      entry = { ...entry, suggestion: latest.suggestion };
    }
  }

  // 还是这一张，只是和它很像的那张变了：正在写的和选好的原因都留着
  const { shown: before, pinned, edited } = desk.get();
  const isNew = entry?.digest !== before?.digest || entry?.state !== before?.state;
  const labels = formFor(entry);
  update({
    shown: entry,
    images: loading,
    ...(isNew && pinned && entry?.digest !== pinned && { pinned: undefined, list: batchEntries() }),
    ...((isNew || (!edited && !labels.wasWriting)) && labels),
    ...(isNew && { isAsking: false, reason: usualReason(entry), problem: '' }),
  });
  if (!entry) return;
  scrollToRow();
  const { rows } = queuePage();
  const index = rows.findIndex((row) => row.digest === entry.digest);
  if (index >= 0 && rows[index + 1]) loadImages(rows[index + 1]);
}

/** 按 ← 和 → 时，打开队列里的上一张或下一张 */
export async function walk(step: 1 | -1): Promise<void> {
  const { loadingPage, loadingMore, pageProblem, history } = desk.get();
  if (loadingPage || pageProblem) return;
  const from = wanted;
  const neighbor = () => {
    const { list } = desk.get();
    return list[list.findIndex((entry) => entry.digest === from) + step];
  };
  if (!neighbor() && history && !loadingMore) await extendAccepted(step);
  const target = neighbor();
  if (wanted === from && target) await openEntry(target);
}

/* ---------- 名称、合集和标签 ---------- */

function formFor(entry?: Entry) {
  return {
    form: entry ? formOf(labelsFor(entry)) : NEW_DESK.form,
    edited: false,
    formNumber: desk.get().formNumber + 1,
    wasWriting: focusedField(),
  };
}

/** 每改一下就存成草稿 */
export function changeForm(form: LabelForm): void {
  update({ form, edited: true });
  const shown = desk.get().shown!;
  keepDraft(shown.digest, labelsIn(form));
}

/** 只更新正在看的待审图。保留手写的内容、输入焦点和选好的退回原因。 */
export async function applyAnalysis(digest: string, result: Analysis, signal: AbortSignal): Promise<void> {
  // 逐张推理返回最近的图片。若它已在重复组里，沿用队列选出的对照图，避免两张互指。
  const match = result.twin ? entryWith(result.twin) : undefined;
  const representative = match?.state === 'waiting' ? match.twin ?? match.digest : null;
  const other = representative && entryWith(representative);
  if (!result.similar && other && other.state === 'waiting' && other.digest !== digest) {
    await imageAt(waitingImageOf(other.digest), other.name).decode().catch(() => {});
  }
  if (signal.aborted) return;
  const shown = readyEntry();
  const { entries, list, group, tab, edited, accepting, form } = desk.get();
  if (shown?.digest !== digest || shown.state !== 'waiting' || tab !== 'waiting' || accepting.has(digest)) return;
  const current = entryWith(digest);
  if (current?.state !== 'waiting') return;
  const similar = result.similar === undefined ? current.similar : result.similar ?? match?.similar ?? null;
  const twin = result.twin === undefined ? current.twin : representative;
  const checked: Entry = {
    ...current,
    model: result.model ?? current.model,
    indexing: result.indexing ?? current.indexing,
    similar,
    twin: !similar && twin && twin !== digest && entryWith(twin)?.state === 'waiting' ? twin : null,
  };
  const replace = (entry: Entry) => (entry.digest === digest ? checked : entry);
  const saved = readDraft(digest);
  if (edited && !saved && result.model) keepDraft(digest, labelsIn(form));
  // 新建议让这张图离开当前组时，仍在原图上继续审核。
  const regroup = !isIn(group, checked);
  update({
    entries: entries.map(replace),
    shown: checked,
    images: loadImages(checked),
    list: list.map(replace),
    ...(regroup && { group: 'all' }),
    ...(result.model && !edited && !saved && { form: formOf(suggestionFor(checked)) }),
  });
  if (regroup) update({ list: listShown() });
}

function suggestedForm(entry: Entry) {
  const { edited, shown } = desk.get();
  if (edited || entry.state !== 'waiting' || sameSuggestion(entry.suggestion, shown?.suggestion)) return {};
  return { form: formOf(labelsFor(entry)) };
}

/** 新的名称、合集或标签可能让图片加入或离开当前列表。 */
export async function applySuggestions({ results }: ModelReview, batch = false) {
  const { entries, accepting } = desk.get();
  let changed = false;
  const next = entries.map((entry) => {
    const suggestion = results[entry.digest];
    if (!suggestion || entry.state !== 'waiting' || accepting.has(entry.digest) ||
        sameSuggestion(suggestion, entry.suggestion)) return entry;
    changed = true;
    return { ...entry, suggestion };
  });
  if (!changed) return;
  update({ entries: next });
  if (!batch) await refreshSelection();
}

// 草稿变了，但不是在这个画面上写的：是别的窗口写的，或者 manifest.json 里的
onDraftElsewhere((digest) => {
  const { shown } = desk.get();
  if (shown?.digest === digest && shown.state === 'waiting') update(formFor(shown));
});

/* ---------- 标签页、组和搜索 ---------- */

export async function switchTab(tab: EntryState): Promise<void> {
  if (!desk.get().loadingPage) lastOpen[desk.get().tab] = wanted;
  update({ tab });
  await draw(lastOpen[tab]);
}

export async function switchGroup(group: Group): Promise<void> {
  update({ group });
  await draw(wanted);
}

export async function searchFor(query: string): Promise<void> {
  const { tab, acceptedTotal } = desk.get();
  if (tab === 'accepted' && acceptedTotal !== undefined) {
    cancelHistory();
    update({ query, loadingPage: true, pageProblem: undefined, loadingMore: false, moreProblem: undefined });
    searchTimer = window.setTimeout(() => void loadAccepted(0), 180);
    return;
  }
  update({ query });
  await draw(wanted);
}

export async function clearSearch(): Promise<void> {
  document.getElementById('search')?.focus(); // 刚按的按钮马上就不见了
  update({ filters: reviewDefaults, group: 'all' });
  await searchFor('');
}

/* ---------- 通过、退回、重新审核 ---------- */

/** 打开了别的图片、它还没读好时，画面上还是上一张。这时按下去不算，不然会决定错的那一张 */
function readyEntry(): Entry | undefined {
  const { shown } = desk.get();
  return shown?.digest === wanted ? shown : undefined;
}

/** 同一个按钮可能已经换图。核对按下时看到的图片、实际要提交的标注和退回对象。 */
export function reviewGuard(entry: Entry, { form, reason, twin, restored }: {
  form?: LabelForm; reason?: string | null; twin?: string; restored?: string;
} = {}) {
  const labels = form && labelsIn(form);
  return () => {
    const state = desk.get();
    const shown = readyEntry();
    const current = entry.state === 'accepted'
      ? state.list.find((row) => row.digest === entry.digest)
      : entryWith(entry.digest);
    if (shown?.digest !== entry.digest || shown.state !== entry.state || state.tab !== entry.state ||
        current?.state !== entry.state || state.accepting.has(entry.digest)) return false;
    if (entry.state === 'accepted') {
      if (state.loadingPage || state.pageProblem || current.meme !== entry.meme) return false;
      return reason === undefined ? !state.isAsking : state.isAsking && state.reason === reason;
    }
    if (entry.state === 'rejected') return current.reason === entry.reason;
    if (entry.state !== 'waiting') return false;
    if (twin) return shown.twin === twin && current.twin === twin &&
      !state.accepting.has(twin) && entryWith(twin)?.state === 'waiting';
    if (reason !== undefined) return state.isAsking && state.reason === reason;
    if (state.isAsking || (restored && (shown.restored !== restored || current.restored !== restored))) return false;
    if (!labels) return true;
    const next = labelsIn(state.form);
    return labels.name === next.name && labels.series === next.series &&
      labels.tag.length === next.tag.length && labels.tag.every((tag, i) => tag === next.tag[i]);
  };
}

/** 对画面上的图片做 action，再打开下一张。没有成功也要重新读，因为可能是别的窗口先决定了 */
async function decide<Result>(entry: Entry, action: () => Promise<Result>): Promise<Result> {
  const next = neighborOf(entry);
  try {
    return await action();
  } finally {
    await readInbox();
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

export async function refreshAfterRestore() {
  const { pictures } = await api.inbox();
  if (desk.get().tab !== 'waiting') return;
  const reports = new Map(pictures.map((entry) => [entry.digest, entry]));
  const entries = desk.get().entries.map((entry) => {
    const fresh = reports.get(entry.digest);
    return fresh && entry.state === 'waiting'
      ? { ...entry, restore_issues: fresh.restore_issues, restored: fresh.restored }
      : entry;
  });
  update({ entries });
  await draw(wanted);
}

export function markRestore(digest: string, issues: readonly RestoreIssue[], restored: string | null) {
  const { entries, group, shown } = desk.get();
  if (shown?.digest !== digest || shown.state !== 'waiting') return;
  const checked: Entry = { ...shown, restore_issues: issues, restored: restored ?? undefined };
  update({
    entries: entries.map((entry) => (entry.digest === digest ? checked : entry)),
    group: isIn(group, checked) ? group : 'all',
  });
  update(withSelection(listShown(), checked));
  if (checked.restored !== shown.restored) void openEntry(checked);
  else update({ shown: checked });
}

export async function accept(restored?: string): Promise<void> {
  const entry = readyEntry();
  if (!entry) return;
  const labels = labelsIn(desk.get().form);
  const { status, id } = await decide(entry, async () => {
    const result = await api.accept(entry, labels, { restored });
    dropDraft(entry.digest); // 图片已经在图库里了，草稿用不着了
    return result;
  });
  keepFocus('#accept');
  const picture = mention({ id, name: labels.name });
  if (status === 'duplicate') say(`${codeOf(id)} 已经在图库里了`);
  else say(`${picture}已通过`, () => undoAccept([id], `${picture}已下架`));
}

/** 图库从来不删除图片，所以撤销通过就是下架 */
async function undoAccept(ids: readonly number[], text: string): Promise<void> {
  const library = await api.pictures();
  const left = library.filter(({ id, deleted }) => ids.includes(id) && !deleted); // 有的可能已经在图片页下架了
  if (left.length > 0) await api.takeDown(left);
  await readInbox(); // 画面上的图片可能只和这几张像
  await draw(wanted);
  say(`${text}，在图片页可以再上架`);
}

export const REASONS = ['不是奶蛙', '重复了', '太模糊', '带广告', '不合适'];
const usualReason = (entry?: Entry) => (entry && doubtAbout(entry)?.reason) ?? null;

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
  await decide(entry, () => (entry.state === 'accepted' ? api.rejectAccepted(entry, reason) : api.reject(entry, reason)));
  keepFocus('#open-reject');
  say(`${entry.name} 已退回`, entry.state === 'accepted' ? undefined : () => reopen(entry));
}

/** 队列里有两张很像的，留下打开的这张，退回另一张 */
export async function rejectTwin(): Promise<void> {
  const entry = readyEntry();
  const twin = entry?.twin && entryWith(entry.twin);
  if (!entry || !twin) return;
  await decide(entry, () => api.reject(twin, '重复了'));
  keepFocus('#open-reject');
  say(`${twin.name} 已退回`, () => reopen(twin, entry));
}

/** 重新审核 entry，再打开 next */
async function reopen(entry: Entry, next = entry): Promise<void> {
  await api.reopen(entry);
  await readInbox();
  await goTo(next.digest);
  keepFocus('#open-reject');
}

export async function reopenShown(): Promise<void> {
  const entry = readyEntry();
  if (entry) await reopen(entry);
}

/* ---------- 一起通过，和收新图片 ---------- */

let queued: Promise<unknown> = Promise.resolve(); // 一批一批地做，后面的等前面的做完，没有谁被漏掉

function enqueue(work: () => Promise<void>): Promise<void> {
  const job = queued.then(work);
  queued = job.catch(() => {}); // 这批不管成不成，下一批都要能接着加
  return job;
}

export const acceptTogether = (entries: readonly Entry[]) =>
  enqueue(() => finishRound({ left: [...entries], accepted: [], refused: [] }));

/** 通过剩下的。这时可以接着审核别的图片 */
async function finishRound(round: Round): Promise<void> {
  update({ accepting: new Set(round.left.map(({ digest }) => digest)) });
  await draw(wanted);
  keepFocus(OPEN_ROW);
  try {
    await readInbox(); // 别的窗口可能刚退回了几张
    // 刚回到这个页面时，还没有读到有哪些图片
    await acceptRound(round, ({ digest }) => {
      const current = entryWith(digest);
      return !current || (current.state === 'waiting' && isIn('clear', current));
    });
    await readInbox();
  } catch (error) {
    if (!(error instanceof NoConnection)) throw error;
    const goOn = { label: '再试一次', action: () => enqueue(() => finishRound(round)) };
    const text = `${describeRound(round)}。${error.message}`;
    afterMessage(() => tell(text, { buttons: [goOn], isProblem: true }));
    return;
  } finally {
    update({ accepting: NEW_DESK.accepting });
    await draw(wanted); // 没有通过的又回到队列里
  }

  const { accepted, refused } = round;
  const undo = { label: '撤销', action: () => undoAccept(accepted, `${count(accepted.length)} 张已下架`) };
  const buttons = accepted.length > 0 ? [undo] : [];
  afterMessage(() => tell(describeRound(round), { buttons, isProblem: refused.length > 0 }));
}

/** 选来的或者拖来的文件 */
export async function takeFiles(selection: FileSelection): Promise<void> {
  if (selection.files.length === 0 && selection.folders === 0) return; // 在系统的窗口里按了取消
  dismiss();
  await enqueue(async () => addBatch(await prepareBatch(selection)));
}

export function takeDownloads(items: readonly DownloadItem[], choose: ChooseLarger): Promise<void> {
  dismiss();
  return enqueue(async () => {
    const before = wanted;
    const batch = await downloadPictures(items, choose);
    await showBatch(batch, before);
  });
}

async function addBatch(batch: FileBatch): Promise<void> {
  const before = wanted;
  try {
    await addToInbox(batch);
  } catch (error) {
    if (!(error instanceof NoConnection)) throw error;
    const goOn = { label: '再试一次', action: () => enqueue(() => addBatch(batch)) };
    const text = `${describeBatch(batch)}。${error.message}`;
    afterMessage(() => tell(text, { buttons: [goOn], isProblem: true }));
    return;
  }
  await showBatch(batch, before);
}

async function showBatch(batch: Batch, before?: string): Promise<void> {
  try {
    await readInbox();
  } catch (error) {
    const retry = { label: '刷新队列', action: () => enqueue(() => showBatch(batch, before)) };
    const text = `${describeBatch(batch)}。队列还没刷新。${(error as Error).message}`;
    afterMessage(() => tell(text, { buttons: [retry], isProblem: true }));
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
  const buttons = batch.pictures.some(({ added, draft }) => added || draft) ? [undo] : [];
  const isProblem = batch.refused.length > 0 || batch.pictures.some((row) => row.warning);
  afterMessage(() => tell(describeBatch(batch), { buttons, isProblem }));
}

/** 从队列里拿走这批新加的图片，再打开加以前的那一张 */
async function undoBatch(batch: Batch, before?: string): Promise<void> {
  const { removed, restored, retry } = await takeBack(batch);
  await readInbox();
  await draw(wanted, before);
  keepFocus(OPEN_ROW);

  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const left = entriesIn('waiting').filter(({ digest }) => added.includes(digest));
  const blocked = left.filter(({ digest }) => retry.includes(digest)).length;
  const kept = left.length - blocked;
  const text = [
    added.length && `从队列里拿走了 ${count(removed)} 张`,
    restored && `已撤销 ${count(restored)} 条清单标注`,
    kept && `已保留 ${count(kept)} 张无法确认属于本批的图片`,
  ].filter(Boolean).join('，') || '标注已更改，保留了当前内容';
  if (!blocked) say(text);
  else {
    tell(`${text}，还有 ${count(blocked)} 张暂时无法移除，请检查文件占用和权限后重试`, {
      buttons: [{ label: '再试一次', action: () => undoBatch(batch, before) }],
      isProblem: true,
    });
  }
}

/** 导入后沿用当前搜索和筛选条件，草稿可能让图片加入或离开列表。 */
export async function refreshAfterDrafts(entries: readonly Entry[]) {
  update({ entries });
  await draw(wanted);
}

// 图片：所有图片的表格，筛选、排序、选中很多张一起改，和上传。
import { api, imageOf } from './api.js';
import { exportLabels, openBatchDialog } from './batch.js';
import { copy, replaceRows } from './dom.js';
import { onDrop } from './files.js';
import { codeOf, count, dateOf } from './format.js';
import { onPress, say, start } from './shell.js';
import { openPictureDialog } from './picture-dialog.js';
import { openUploadDialog } from './upload.js';

const chips = document.getElementById('chips');
const search = document.getElementById('search');
const statusFilter = document.getElementById('status');
const activeTag = document.getElementById('active-tag');
const activeTagName = document.getElementById('active-tag-name');
const clearTagButton = document.getElementById('clear-tag');
const found = document.getElementById('found');
const pickAll = document.getElementById('pick-all');
const thLikes = document.getElementById('th-likes');
const thDate = document.getElementById('th-date');
const rows = document.getElementById('rows');
const moreWrap = document.getElementById('more-wrap');
const moreButton = document.getElementById('more');
const libraryEmpty = document.getElementById('library-empty');
const noResults = document.getElementById('no-results');
const clearFilters = document.getElementById('clear-filters');
const batchBar = document.getElementById('batch-bar');
const batchCount = document.getElementById('batch-count');
const batchAll = document.getElementById('batch-all');
const batchEdit = document.getElementById('batch-edit');
const batchExport = document.getElementById('batch-export');
const batchOff = document.getElementById('batch-off');
const batchOn = document.getElementById('batch-on');
const batchClear = document.getElementById('batch-clear');

const state = {
  pictures: [],
  names: { tag: [], series: [] },
  series: '', // '' 全部，null 没有合集，否则是合集的名字
  tag: '',
  q: '',
  status: '', // '' 全部，否则是 hasStatus 里的一个
  sortKey: 'date', // 'date' 或 'likes'
  sortDir: -1, // -1 新的或多的在前，1 反过来
  shown: 30,
  selected: new Set(),
};

const hasStatus = {
  shown: (p) => !p.deleted,
  down: (p) => p.deleted,
  untagged: (p) => !p.deleted && p.tag.length === 0,
};

function readUrl() {
  const params = new URLSearchParams(location.search);
  state.q = params.get('q') || '';
  search.value = state.q;
  state.tag = params.get('tag') || '';
  state.series = !params.has('series') ? '' : params.get('series') || null;
  state.status = Object.hasOwn(hasStatus, params.get('state')) ? params.get('state') : '';
  statusFilter.value = state.status;
}

function writeUrl() {
  const params = new URLSearchParams();
  if (state.q) params.set('q', state.q);
  if (state.tag) params.set('tag', state.tag);
  if (state.series !== '') params.set('series', state.series === null ? '' : state.series);
  if (state.status) params.set('state', state.status);
  const query = params.toString();
  history.replaceState(null, '', location.pathname + (query ? `?${query}` : '') + location.hash);
}

/** 筛不中的图片不能还选着，不然会跟着一起下架 */
function dropHidden() {
  for (const p of state.pictures) if (!visible(p)) state.selected.delete(p.id);
}

/** 筛选变了以后，从头翻页 */
function refilter() {
  state.shown = 30;
  dropHidden();
}

function visible(p) {
  if (state.series !== '' && p.series !== state.series) return false;
  if (state.tag && !p.tag.includes(state.tag)) return false;
  if (state.status && !hasStatus[state.status](p)) return false;
  if (state.q) {
    const words = state.q.toLowerCase();
    const haystack = `${codeOf(p.id)} ${p.tag.join(' ')} ${p.series ?? ''}`.toLowerCase();
    if (!haystack.includes(words)) return false;
  }
  return true;
}

function filtered() {
  const field = state.sortKey === 'likes' ? (p) => p.likes : (p) => new Date(p.created_at).getTime();
  return state.pictures.filter(visible).sort((a, b) => (field(a) - field(b) || a.id - b.id) * state.sortDir);
}

/** 一个合集或“没有合集”里，点赞最多的那张图片，当筛选图标用。没有图片时是 null */
function coverOf(predicate) {
  const matches = state.pictures.filter(predicate);
  return matches.length === 0 ? null : matches.reduce((best, p) => (p.likes > best.likes ? p : best));
}

function selectSeries(value) {
  state.series = value;
  refilter();
  writeUrl();
  draw();
}

/* ---------- 画面 ---------- */

function buildChip({ value, name, src, total }) {
  const parts = copy('chip');
  parts.root.dataset.id = JSON.stringify(value);
  parts.root.setAttribute('aria-pressed', String(state.series === value));
  parts.image.hidden = src === null;
  if (src) parts.image.src = src;
  parts.name.textContent = name;
  parts.count.textContent = count(total);
  parts.root.addEventListener('click', () => selectSeries(value));
  return parts.root;
}

function drawChips() {
  const list = [{ value: '', name: '全部图片', src: 'images/logo.svg', total: state.pictures.length }];
  for (const { name, count: total } of state.names.series) {
    const cover = coverOf((p) => p.series === name);
    list.push({ value: name, name, src: cover ? imageOf(cover.id, 320, cover.digest) : null, total });
  }
  const withoutSeries = state.pictures.filter((p) => p.series === null).length;
  if (withoutSeries > 0) {
    const cover = coverOf((p) => p.series === null);
    list.push({ value: null, name: '没有合集', src: cover ? imageOf(cover.id, 320, cover.digest) : null, total: withoutSeries });
  }
  replaceRows(chips, list.map(buildChip));
}

function buildRow(p) {
  const parts = copy('picture-row');
  parts.root.dataset.id = p.id;
  parts.root.dataset.deleted = String(p.deleted);
  parts.image.src = imageOf(p.id, 320, p.digest);
  parts.code.textContent = codeOf(p.id);
  parts.tags.textContent = p.tag.join('、');
  parts.tags.hidden = p.tag.length === 0;
  parts.series.textContent = p.series ?? '没有合集';
  parts.series.classList.toggle('muted', p.series === null);
  parts.likes.textContent = count(p.likes);
  parts.date.textContent = dateOf(p.created_at);
  parts.state.textContent = p.deleted ? '已下架' : '展示中';
  parts.state.classList.toggle('muted', p.deleted);
  parts.pick.setAttribute('aria-label', `选择 ${codeOf(p.id)}`);
  parts.pick.addEventListener('click', (event) => pick(p.id, parts.pick.checked, event.shiftKey));
  parts.open.addEventListener('click', () => openPicture(p.id));
  return parts.root;
}

function drawTable() {
  const all = filtered();
  const shown = all.slice(0, state.shown);
  replaceRows(rows, shown.map(buildRow));

  found.hidden = all.length === 0;
  libraryEmpty.hidden = state.pictures.length > 0;
  noResults.hidden = state.pictures.length === 0 || all.length > 0;
  moreWrap.hidden = all.length <= shown.length;

  thLikes.setAttribute('aria-sort', state.sortKey === 'likes' ? (state.sortDir === 1 ? 'ascending' : 'descending') : 'none');
  thDate.setAttribute('aria-sort', state.sortKey === 'date' ? (state.sortDir === 1 ? 'ascending' : 'descending') : 'none');
}

function selectedPictures() {
  return state.pictures.filter((p) => state.selected.has(p.id));
}

/** 勾选框和操作条都跟着 state.selected 走。表头的框只看画面上的这几行 */
function drawSelection() {
  const boxes = [...rows.querySelectorAll('input')];
  for (const box of boxes) box.checked = state.selected.has(Number(box.closest('tr').dataset.id));
  const checked = boxes.filter((box) => box.checked).length;
  pickAll.checked = boxes.length > 0 && checked === boxes.length;
  pickAll.indeterminate = checked > 0 && checked < boxes.length;

  const picked = selectedPictures();
  const total = state.pictures.filter(visible).length;
  batchBar.hidden = picked.length === 0;
  batchCount.textContent = `已选 ${count(picked.length)} 张`;
  batchAll.textContent = `选全部 ${count(total)} 张`;
  batchAll.hidden = picked.length === total;
  batchEdit.disabled = !picked.some((p) => !p.deleted);
  batchOff.disabled = !picked.some((p) => !p.deleted);
  batchOn.disabled = !picked.some((p) => p.deleted);
}

function draw() {
  drawChips();
  drawTable();
  drawSelection();
  activeTag.hidden = !state.tag;
  activeTagName.textContent = state.tag;
}

async function reload() {
  [state.pictures, state.names] = await Promise.all([api.pictures(), api.names()]);
  dropHidden(); // 改了合集或标签的图片，可能不在这个筛选里了
  draw();
}

/* ---------- 事件 ---------- */

search.addEventListener('input', () => {
  state.q = search.value.trim();
  refilter();
  writeUrl();
  draw();
});

statusFilter.addEventListener('change', () => {
  state.status = statusFilter.value;
  refilter();
  writeUrl();
  draw();
});

// 按下以后就不见了的按钮，会把键盘的焦点一起带走，所以要把焦点交给别的地方
clearTagButton.addEventListener('click', () => {
  state.tag = '';
  refilter();
  writeUrl();
  draw();
  chips.firstElementChild.focus();
});

clearFilters.addEventListener('click', () => {
  state.q = '';
  state.tag = '';
  state.series = '';
  state.status = '';
  search.value = '';
  statusFilter.value = '';
  refilter();
  writeUrl();
  draw();
  chips.firstElementChild.focus();
});

function selectSort(key) {
  state.sortDir = state.sortKey === key ? -state.sortDir : -1;
  state.sortKey = key;
  draw();
}
document.getElementById('sort-likes').addEventListener('click', () => selectSort('likes'));
document.getElementById('sort-date').addEventListener('click', () => selectSort('date'));

moreButton.addEventListener('click', () => {
  state.shown += 30;
  draw();
});

/* ---------- 选中很多张 ---------- */

const idsOnScreen = () => [...rows.children].map((row) => Number(row.dataset.id));

function select(ids, isSelected) {
  for (const id of ids) {
    if (isSelected) state.selected.add(id);
    else state.selected.delete(id);
  }
  drawSelection();
}

let lastPicked; // 上一次勾的图片。按住 Shift 再勾一张，它们中间的也一起勾

function pick(id, isPicked, withRange) {
  const ids = idsOnScreen();
  const ends = [ids.indexOf(lastPicked), ids.indexOf(id)].sort((a, b) => a - b);
  select(withRange && ends[0] !== -1 ? ids.slice(ends[0], ends[1] + 1) : [id], isPicked);
  lastPicked = id;
}

pickAll.addEventListener('change', () => select(idsOnScreen(), pickAll.checked));

batchAll.addEventListener('click', () => {
  select(state.pictures.filter(visible).map((p) => p.id), true);
  (batchEdit.disabled ? batchExport : batchEdit).focus(); // 都选上以后，这个按钮就不见了
});

/** 清空选择，操作条就收起来了。焦点交还给最后选的那一行，页面不要跟着跳 */
async function closeBatchBar(refresh) {
  const last = [...state.selected].at(-1);
  const ids = filtered().map((p) => p.id);
  state.selected.clear();
  await refresh();
  const row = rows.querySelector(`[data-id="${nearest(last, ids)}"]`);
  (row?.querySelector('input') ?? clearFilters).focus({ preventScroll: true });
}

/** id 已经不在筛选里了，就用它后面的一张代替，没有就用前面的。ids 是原来的顺序 */
function nearest(id, ids) {
  const found = new Set(filtered().map((p) => p.id));
  const at = Math.max(ids.indexOf(id), 0); // 从地址打开的，可能本来就不在里面
  return [...ids.slice(at), ...ids.slice(0, at).reverse()].find((other) => found.has(other));
}

batchClear.addEventListener('click', () => closeBatchBar(draw));
batchExport.addEventListener('click', () => exportLabels(selectedPictures()));
batchEdit.addEventListener('click', () => {
  openBatchDialog(selectedPictures(), { state, reload, finish: () => closeBatchBar(reload) });
});

onPress(batchOff, async () => {
  const targets = selectedPictures().filter((p) => !p.deleted);
  await api.takeDown(targets);
  await closeBatchBar(reload);
  say(`${count(targets.length)} 张图片已下架`, () => api.putUp(targets).then(reload));
});

onPress(batchOn, async () => {
  const targets = selectedPictures().filter((p) => p.deleted);
  await api.putUp(targets);
  await closeBatchBar(reload);
  say(`${count(targets.length)} 张图片已上架`, () => api.takeDown(targets).then(reload));
});

/* ---------- 弹窗 ---------- */

/** 回到这张图片的那一行。用 ‹ 和 › 走得很远时，它可能还没有显示出来 */
function goToRow(id) {
  const at = filtered().findIndex((p) => p.id === id);
  if (at >= state.shown) {
    state.shown = at + 1;
    draw();
  }
  (rows.querySelector(`[data-id="${id}"] .row-button`) ?? clearFilters).focus();
}

function openPicture(id) {
  const ids = filtered().map((p) => p.id);
  openPictureDialog(id, { ids, state, reload, leave: (last) => goToRow(nearest(last, ids)) });
}

/** 打开地址里 # 后面的图片，例如 #NW-000042 */
function openFromAddress() {
  const id = Number(/^#NW-0*(\d+)$/.exec(location.hash)?.[1]);
  if (state.pictures.some((p) => p.id === id)) openPicture(id);
}
// 已经在这个页面时，改地址里的编号不会重新打开页面
window.addEventListener('hashchange', openFromAddress);

const openUpload = (selection) => openUploadDialog(selection, { names: state.names, reload });
document.getElementById('open-upload').addEventListener('click', () => openUpload({ files: [], folders: 0 }));
document.getElementById('empty-upload').addEventListener('click', () => openUpload({ files: [], folders: 0 }));
onDrop(document.documentElement, (selection) => {
  if (!document.querySelector('dialog[open]')) openUpload(selection); // 拖到了别的弹窗上，就不算
});

start(async () => {
  readUrl();
  await reload();
  openFromAddress();
});

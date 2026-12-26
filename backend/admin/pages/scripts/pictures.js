// 图片：所有图片的表格，筛选、排序、批量上下架和上传。
import { api, imageOf } from './api.js';
import { copy, replaceRows } from './dom.js';
import { codeOf, count, dateOf } from './format.js';
import { onPress, say, start } from './shell.js';
import { openFromHash, openPictureDialog } from './picture-dialog.js';
import { openUploadDialog } from './upload.js';

const chips = document.getElementById('chips');
const search = document.getElementById('search');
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
const batchBar = document.getElementById('batch-bar');
const batchCount = document.getElementById('batch-count');
const batchOff = document.getElementById('batch-off');
const batchOn = document.getElementById('batch-on');
const batchClear = document.getElementById('batch-clear');

const state = {
  pictures: [],
  names: { tag: [], series: [] },
  series: '', // '' 全部，null 没有合集，否则是合集的名字
  tag: '',
  q: '',
  sortKey: 'date', // 'date' 或 'likes'
  sortDir: -1, // -1 新的或多的在前，1 反过来
  shown: 30,
  selected: new Set(),
};

function readUrl() {
  const params = new URLSearchParams(location.search);
  state.q = params.get('q') || '';
  search.value = state.q;
  state.tag = params.get('tag') || '';
  state.series = !params.has('series') ? '' : params.get('series') || null;
}

function writeUrl() {
  const params = new URLSearchParams();
  if (state.q) params.set('q', state.q);
  if (state.tag) params.set('tag', state.tag);
  if (state.series !== '') params.set('series', state.series === null ? '' : state.series);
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
    list.push({ value: name, name, src: cover ? imageOf(cover.id, 320) : null, total });
  }
  const withoutSeries = state.pictures.filter((p) => p.series === null).length;
  if (withoutSeries > 0) {
    const cover = coverOf((p) => p.series === null);
    list.push({ value: null, name: '没有合集', src: cover ? imageOf(cover.id, 320) : null, total: withoutSeries });
  }
  replaceRows(chips, list.map(buildChip));
}

function buildRow(p) {
  const parts = copy('picture-row');
  parts.root.dataset.id = p.id;
  parts.root.dataset.deleted = String(p.deleted);
  parts.image.src = imageOf(p.id, 320);
  parts.code.textContent = codeOf(p.id);
  parts.tags.textContent = p.tag.join('、');
  parts.tags.hidden = p.tag.length === 0;
  parts.series.textContent = p.series ?? '没有合集';
  parts.series.classList.toggle('muted', p.series === null);
  parts.likes.textContent = count(p.likes);
  parts.date.textContent = dateOf(p.created_at);
  parts.state.textContent = p.deleted ? '已下架' : '展示中';
  parts.state.classList.toggle('muted', p.deleted);
  parts.pick.checked = state.selected.has(p.id);
  parts.pick.setAttribute('aria-label', `选择 ${codeOf(p.id)}`);
  parts.pick.addEventListener('change', () => {
    if (parts.pick.checked) state.selected.add(p.id);
    else state.selected.delete(p.id);
    drawBatchBar();
  });
  parts.open.addEventListener('click', () => openPictureDialog(p, { names: state.names, reload }));
  return parts.root;
}

/** 表头那个全选框：看现在显示的几行，选了几行 */
function syncPickAll() {
  const ids = [...rows.children].map((row) => Number(row.dataset.id));
  const checked = ids.filter((id) => state.selected.has(id));
  pickAll.checked = ids.length > 0 && checked.length === ids.length;
  pickAll.indeterminate = checked.length > 0 && checked.length < ids.length;
}

function drawTable() {
  const all = filtered();
  const shown = all.slice(0, state.shown);
  replaceRows(rows, shown.map(buildRow));

  found.hidden = all.length === 0;
  libraryEmpty.hidden = state.pictures.length > 0;
  noResults.hidden = state.pictures.length === 0 || all.length > 0;
  moreWrap.hidden = all.length <= shown.length;

  syncPickAll();
  thLikes.setAttribute('aria-sort', state.sortKey === 'likes' ? (state.sortDir === 1 ? 'ascending' : 'descending') : 'none');
  thDate.setAttribute('aria-sort', state.sortKey === 'date' ? (state.sortDir === 1 ? 'ascending' : 'descending') : 'none');
}

function selectedPictures() {
  return state.pictures.filter((p) => state.selected.has(p.id));
}

function drawBatchBar() {
  const picked = selectedPictures();
  batchBar.hidden = picked.length === 0;
  batchCount.textContent = `已选 ${count(picked.length)} 张`;
  batchOff.disabled = !picked.some((p) => !p.deleted);
  batchOn.disabled = !picked.some((p) => p.deleted);
  syncPickAll();
}

function draw() {
  drawChips();
  drawTable();
  drawBatchBar();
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

// 按下以后就不见了的按钮，会把键盘的焦点一起带走，所以要把焦点交给别的地方
clearTagButton.addEventListener('click', () => {
  state.tag = '';
  refilter();
  writeUrl();
  draw();
  chips.firstElementChild.focus();
});

document.getElementById('clear-filters').addEventListener('click', () => {
  state.q = '';
  state.tag = '';
  state.series = '';
  search.value = '';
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

pickAll.addEventListener('change', () => {
  for (const p of filtered().slice(0, state.shown)) {
    if (pickAll.checked) state.selected.add(p.id);
    else state.selected.delete(p.id);
  }
  draw();
});

/** 清空选择，操作条就收起来了。焦点交还给最后选的那一行，页面不要跟着跳 */
async function closeBatchBar(refresh) {
  const last = [...state.selected].at(-1);
  state.selected.clear();
  await refresh();
  rows.querySelector(`[data-id="${last}"] input`)?.focus({ preventScroll: true });
}

batchClear.addEventListener('click', () => closeBatchBar(draw));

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

function openUpload() {
  openUploadDialog({ names: state.names, reload });
}
document.getElementById('open-upload').addEventListener('click', openUpload);
document.getElementById('empty-upload').addEventListener('click', openUpload);

// 地址栏里的 #NW-000042 变了（上一张关掉以后又手动改成另一张），不用整页刷新也要打开
window.addEventListener('hashchange', () => openFromHash(state.pictures, { names: state.names, reload }));

start(async () => {
  readUrl();
  await reload();
  openFromHash(state.pictures, { names: state.names, reload });
});

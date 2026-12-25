// 分类：合集和标签共用一个表单，一次只能改一个名字。
import { api, imageOf } from './api.js';
import { copy } from './dom.js';
import { count } from './format.js';
import { onPress, say, start } from './shell.js';

const LABEL = { series: '合集', tag: '标签' };

let pictures = []; // api.pictures() 的结果
let vocab = { series: [], tag: [] }; // api.names() 的结果
let entries = { series: [], tag: [] }; // 算好封面和张数，只有 refreshData 才重算
let open = null; // { kind, name } | null，name 为 null 表示正在新建，还没有保存过

const nameInput = document.getElementById('name');
const nameProblem = document.getElementById('name-problem');
const editor = document.getElementById('editor');
const editorEmpty = document.getElementById('editor-empty');
const viewLink = document.getElementById('view-link');
const deleteButton = document.getElementById('delete');
const revertButton = document.getElementById('revert');
const saveButton = document.getElementById('save');

/* ---------- 从图库算出每个名字的封面和张数 ---------- */

function inKind(kind, picture, name) {
  return kind === 'series' ? picture.series === name : picture.tag.includes(name);
}

/** 加上封面（点赞最多的在前面）、展示中的张数，删除要用的是不是完全没有图片引用 */
function decorate(kind, vocabEntries) {
  return vocabEntries.map(({ name, count: total }) => {
    const matches = pictures.filter((picture) => inKind(kind, picture, name));
    const shown = matches.filter((picture) => !picture.deleted);
    const covers = [...shown].sort((a, b) => b.likes - a.likes);
    return { kind, name, total, shownCount: shown.length, covers };
  });
}

function findEntry(kind, name) {
  return entries[kind].find((entry) => entry.name === name);
}

/** 封面格子：有图片的放缩略图，没有的放一个占位。slots 决定一共画几格 */
function fillCovers(container, covers, slots) {
  container.replaceChildren(...Array.from({ length: slots }, (unused, i) => {
    const picture = covers[i];
    if (!picture) return document.createElement('span');
    const img = new Image();
    img.src = imageOf(picture.id);
    img.alt = '';
    img.loading = 'lazy';
    return img;
  }));
}

/* ---------- 地址栏：?series= 或 ?tag= ---------- */

function setAddress(kind, name) {
  history.replaceState(null, '', `?${kind}=${encodeURIComponent(name)}`);
}

function pickDefaultOpen() {
  if (vocab.series.length > 0) return { kind: 'series', name: vocab.series[0].name };
  if (vocab.tag.length > 0) return { kind: 'tag', name: vocab.tag[0].name };
  return null;
}

function openFromAddress() {
  const params = new URLSearchParams(location.search);
  for (const kind of ['series', 'tag']) {
    const name = params.get(kind);
    if (name && vocab[kind].some((entry) => entry.name === name)) return { kind, name };
  }
  return pickDefaultOpen();
}

/* ---------- 打开哪一个 ---------- */

function isOpen(kind, name) {
  return open !== null && open.kind === kind && open.name === name;
}

function setOpen(next, { focus = true } = {}) {
  open = next;
  nameInput.value = next?.name ?? '';
  nameProblem.hidden = true;
  nameInput.removeAttribute('aria-invalid');
  if (next?.name) setAddress(next.kind, next.name);
  updatePressed();
  renderForm();
  if (focus && next) nameInput.focus();
}

function openEntry(kind, name) {
  if (isOpen(kind, name)) return; // 已经打开了，不要打断正在打的字
  setOpen({ kind, name }, { focus: false }); // 不抢输入框的焦点：手机上会弹出键盘，列表的位置就丢了
  editor.scrollIntoView({ block: 'nearest' }); // 窄屏幕表单在列表上面，按一下要能看见它
}

function startCreating(kind) {
  if (open?.kind === kind && open?.name === null) return;
  setOpen({ kind, name: null });
}

document.getElementById('new-series').addEventListener('click', () => startCreating('series'));
document.getElementById('new-tag').addEventListener('click', () => startCreating('tag'));

/* ---------- 画合集和趋势的列表 ---------- */

function buildSeriesRow(entry) {
  const parts = copy('series-row');
  fillCovers(parts.trio, entry.covers, Math.min(3, entry.covers.length));
  parts.name.textContent = entry.name;
  parts.count.textContent = `${count(entry.shownCount)} 项`;
  parts.button.dataset.name = entry.name;
  parts.button.setAttribute('aria-pressed', String(isOpen(entry.kind, entry.name)));
  parts.button.addEventListener('click', () => openEntry(entry.kind, entry.name));
  return parts.root;
}

function buildTagChip(entry) {
  const parts = copy('tag-chip');
  const cover = entry.covers[0];
  parts.cover.hidden = !cover;
  if (cover) parts.cover.src = imageOf(cover.id);
  parts.name.textContent = entry.name;
  parts.root.dataset.name = entry.name;
  parts.root.setAttribute('aria-pressed', String(isOpen(entry.kind, entry.name)));
  parts.root.addEventListener('click', () => openEntry(entry.kind, entry.name));
  return parts.root;
}

function renderList(kind) {
  const list = document.getElementById(`${kind}-list`);
  const emptyLine = document.getElementById(`${kind}-empty`);
  const kindEntries = entries[kind];
  emptyLine.hidden = kindEntries.length > 0;
  list.hidden = kindEntries.length === 0;
  const build = kind === 'series' ? buildSeriesRow : buildTagChip;
  list.replaceChildren(...kindEntries.map(build));
}

/** 换了打开哪一个之后，只改 aria-pressed，不重新建列表，键盘焦点才不会丢 */
function updatePressed() {
  for (const kind of ['series', 'tag']) {
    const list = document.getElementById(`${kind}-list`);
    for (const element of list.querySelectorAll('[data-name]')) {
      element.setAttribute('aria-pressed', String(isOpen(kind, element.dataset.name)));
    }
  }
}

/* ---------- 画右边的表单 ---------- */

function syncButtons() {
  const dirty = open !== null && nameInput.value.trim() !== (open.name ?? '');
  revertButton.disabled = !dirty;
  saveButton.disabled = !dirty;
}

function renderForm() {
  editor.hidden = open === null;
  editorEmpty.hidden = open !== null;
  if (open === null) return;

  const creating = open.name === null;
  const label = LABEL[open.kind];
  editor.setAttribute('aria-label', creating ? `新建${label}` : `编辑${label}`);

  const entry = creating ? { covers: [], total: 0 } : (findEntry(open.kind, open.name) ?? { covers: [], total: 0 });
  fillCovers(document.getElementById('covers'), entry.covers, 3);

  viewLink.hidden = creating;
  if (!creating) {
    viewLink.href = `pictures.html?${open.kind}=${encodeURIComponent(open.name)}`;
    viewLink.textContent = `查看这个${label}的图片`;
  }

  deleteButton.hidden = creating || entry.total !== 0;
  syncButtons();
}

/* ---------- 改名称输入框 ---------- */

nameInput.addEventListener('input', () => {
  nameProblem.hidden = true;
  nameInput.removeAttribute('aria-invalid');
  syncButtons();
});

function showProblem(message) {
  nameProblem.textContent = message;
  nameProblem.hidden = false;
  nameInput.setAttribute('aria-invalid', 'true');
}

revertButton.addEventListener('click', () => {
  nameInput.value = open?.name ?? '';
  nameProblem.hidden = true;
  nameInput.removeAttribute('aria-invalid');
  syncButtons();
});

/* ---------- 还原、保存、删除 ---------- */

async function refreshData() {
  const [names, items] = await Promise.all([api.names(), api.pictures()]);
  vocab = names;
  pictures = items;
  entries = { series: decorate('series', vocab.series), tag: decorate('tag', vocab.tag) };
  renderList('series');
  renderList('tag');
}

/** 服务器那次操作成功以后：重新读数据、打开 nextOpen（没有就打开最前面的）、用 say() 提示 */
async function afterChange(nextOpen, message, undo) {
  await refreshData();
  setOpen(nextOpen ?? pickDefaultOpen(), { focus: false });
  say(message, undo);
}

async function handleSave() {
  const trimmed = nameInput.value.trim();
  if (!trimmed) return showProblem('请输入名称');
  if ([...trimmed].length > 40) return showProblem('最多 40 个字符');

  const { kind } = open;
  try {
    if (open.name === null) {
      await api.createName(kind, trimmed);
      await afterChange({ kind, name: trimmed }, `「${trimmed}」已保存`);
    } else {
      const oldName = open.name;
      await api.rename(kind, oldName, trimmed);
      await afterChange({ kind, name: trimmed }, `「${trimmed}」已保存`, async () => {
        await api.rename(kind, trimmed, oldName);
        await afterChange({ kind, name: oldName }, `「${oldName}」已还原`);
      });
    }
  } catch (error) {
    showProblem(error.message);
  }
}

async function handleDelete() {
  const { kind, name } = open;
  try {
    await api.deleteName(kind, name);
    await afterChange(null, `「${name}」已删除`, async () => {
      await api.createName(kind, name);
      await afterChange({ kind, name }, `「${name}」已还原`);
    });
  } catch (error) {
    showProblem(error.message);
  }
}

// 在名称里按回车，浏览器会按“保存”。不要真的提交表单，那会重新打开这个页面
editor.addEventListener('submit', (event) => event.preventDefault());

onPress(saveButton, handleSave);
onPress(deleteButton, handleDelete);

start(async () => {
  await refreshData();
  setOpen(openFromAddress(), { focus: false });
});

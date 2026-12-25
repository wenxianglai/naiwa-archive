// 审核：一张一张地看 inbox/ 里的图片，写好合集和标签后通过，或者退回。
import { api, imageOf, waitingImageOf } from './api.js';
import { copy, replaceRows } from './dom.js';
import { codeOf, count, weightOf } from './format.js';
import { onPress, say, showWaiting, start } from './shell.js';
import { createLabelEditor } from './labels.js';

const tabs = [...document.querySelectorAll('.tabs button')];
const desk = document.getElementById('desk');
const queue = document.getElementById('queue');
const picture = document.getElementById('picture');
const similar = document.getElementById('similar');
const forms = [...document.querySelectorAll('.form')];
const decideButtons = document.getElementById('decide');
const rejectButton = document.getElementById('open-reject');
const acceptButton = document.getElementById('accept');
const rejectPanel = document.getElementById('reject');
const reasonButtons = [...document.querySelectorAll('#reasons button')];
const reasonProblem = document.getElementById('reason-problem');
const empty = document.getElementById('empty');
const emptyTitle = document.getElementById('empty-title');

let entries = []; // inbox/ 里的所有图片，三个标签页的都在里面
let folder = '';
let names = { tag: [], series: [] };

let tab = 'waiting'; // 打开的标签页，和里面图片的 state 一样
let wanted; // 要打开的图片的 digest
const lastOpen = {}; // 每个标签页离开时打开的图片，也是 digest
let shown; // 画面上的图片。新的一张还没读好时，它是上一张
let editor; // 画面上这张图片的合集和标签

const listOf = (state) => entries.filter((entry) => entry.state === state);

/** 决定以后打开的图片：下一张，没有下一张就是上一张 */
function neighborOf({ digest }) {
  const list = listOf(tab);
  const at = list.findIndex((entry) => entry.digest === digest);
  return list[at + 1] ?? list[at - 1];
}

async function read() {
  const [inbox, allNames] = await Promise.all([api.inbox(), api.names()]);
  entries = inbox.pictures;
  folder = inbox.folder;
  names = allNames; // 刚通过的图片可能带来了新的合集和标签
  showWaiting(listOf('waiting').length);
}

/* ---------- 标签页和队列 ---------- */

function noteOf(entry) {
  if (entry.state === 'accepted') return codeOf(entry.meme);
  if (entry.state === 'rejected') return entry.reason;
  return entry.similar ? '可能重复' : weightOf(entry.bytes);
}

function buildRow(entry) {
  const parts = copy('queue-row');
  parts.root.dataset.id = entry.digest;
  parts.root.setAttribute('aria-pressed', entry.digest === shown?.digest);
  parts.image.src = waitingImageOf(entry.digest);
  parts.name.textContent = entry.name;
  parts.note.textContent = noteOf(entry);
  parts.root.addEventListener('click', () => openEntry(entry));
  return parts.root;
}

function showEmpty() {
  const [title, text] = {
    waiting: ['都审核完了', `新图片放进 ${folder} 文件夹，就会出现在这里。`],
    accepted: ['还没有通过的图片', '通过的图片会马上在网站上展示。'],
    rejected: ['还没有退回的图片', '退回的图片不会删除，可以重新审核。'],
  }[tab];
  emptyTitle.textContent = title;
  document.getElementById('empty-text').textContent = text;
}

/** 画标签页和队列，再打开 digests 里第一张在这个标签页的图片。都不在时，打开最前面的一张 */
async function draw(...digests) {
  for (const button of tabs) {
    button.setAttribute('aria-selected', button.dataset.tab === tab);
    button.querySelector('.badge').textContent = count(listOf(button.dataset.tab).length);
  }
  const list = listOf(tab);
  desk.hidden = list.length === 0;
  empty.hidden = list.length > 0;
  if (list.length === 0) showEmpty();
  replaceRows(queue, list.map(buildRow));

  const found = digests.map((digest) => list.find((entry) => entry.digest === digest));
  await openEntry(found.find(Boolean) ?? list[0]);
}

/** 打开的图片可能排在很后面，让队列滚动到它那一行 */
function scrollToRow() {
  const row = queue.querySelector('[aria-pressed="true"]');
  if (row) queue.scrollTo(row.offsetLeft - queue.offsetLeft, row.offsetTop - queue.offsetTop);
}

/* ---------- 打开一张图片 ---------- */

const images = new Map(); // 地址 → <img>

function imageAt(address, name) {
  if (!images.has(address)) {
    const image = new Image();
    image.src = address;
    image.alt = name;
    images.set(address, image);
  }
  return images.get(address);
}

/** 开始读大图，和馆里很像的那张。返回它们的 <img>，读过的不会再读一遍 */
function loadImages(entry) {
  const loading = [imageAt(waitingImageOf(entry.digest), entry.name)];
  if (entry.similar) loading.push(imageAt(imageOf(entry.similar, 640), codeOf(entry.similar)));
  return loading;
}

/**
 * 打开一张图片。读好以后，队列、大图、表单和地址才一起换，所以它们说的总是同一张。
 * 标签页是空的时候，没有 entry。
 */
async function openEntry(entry) {
  // 已经打开的不用再打开，不然写到一半的标签会不见
  if (entry && entry.digest === wanted && entry.state === shown?.state && entry.similar === shown.similar) return;
  wanted = entry?.digest;
  const loading = entry ? loadImages(entry) : [];
  // 坏了的图片也要打开，这样才能退回它
  await Promise.all(loading.map((image) => image.decode().catch(() => {})));
  if (wanted !== entry?.digest) return; // 读的时候又打开了别的

  shown = entry;
  history.replaceState(null, '', entry ? `#${entry.digest}` : location.pathname);
  if (!entry) return;
  for (const row of queue.children) row.setAttribute('aria-pressed', row.dataset.id === entry.digest);
  showImages(...loading);
  showForm(entry);
  const next = neighborOf(entry);
  if (next) loadImages(next);
}

function showImages(image, similarImage) {
  picture.querySelector('img').replaceWith(image);
  picture.querySelector('figcaption').hidden = !similarImage;
  picture.querySelector('span').textContent = image.alt;
  similar.hidden = !similarImage;
  if (similarImage) {
    similar.querySelector('img').replaceWith(similarImage);
    similar.querySelector('b').textContent = similarImage.alt;
  }
}

function showForm(entry) {
  for (const form of forms) form.hidden = form.dataset.state !== entry.state;
  if (entry.state === 'accepted') {
    const code = codeOf(entry.meme);
    document.getElementById('accepted-code').textContent = code;
    document.getElementById('accepted-link').href = `pictures.html#${code}`;
  } else if (entry.state === 'rejected') {
    document.getElementById('rejected-reason').textContent = entry.reason;
  } else {
    const { naturalWidth, naturalHeight } = picture.querySelector('img');
    document.getElementById('warning').hidden = !entry.similar;
    editor = createLabelEditor(names, { tag: [], series: null });
    document.getElementById('labels').replaceChildren(editor.element);
    document.getElementById('fact-name').textContent = entry.name;
    document.getElementById('fact-size').textContent = naturalWidth ? `${naturalWidth}×${naturalHeight}` : '打不开';
    document.getElementById('fact-bytes').textContent = weightOf(entry.bytes);
    askReason(false);
  }
}

/* ---------- 通过、退回、重新审核 ---------- */

/** 打开了别的图片、它还没读好时，画面上还是上一张。这时按下去不算，不然会决定错的那一张 */
const isReady = () => shown?.digest === wanted;

/** 对画面上的图片做 action，再打开下一张。没有成功也要重新读，因为可能是别的窗口先决定了 */
async function decide(action) {
  const next = neighborOf(shown);
  try {
    return await action();
  } finally {
    await read();
    await draw(wanted, next?.digest);
  }
}

/** 按过的按钮会和上一张图片一起不见，所以把键盘的焦点交给 button。都审核完了，就交给标题 */
function moveFocus(button) {
  (shown ? button : emptyTitle).focus({ preventScroll: true });
}

onPress(acceptButton, async () => {
  if (!isReady()) return;
  const { status, id } = await decide(() => api.accept(shown, editor.read()));
  moveFocus(acceptButton);
  if (status === 'duplicate') say(`${codeOf(id)} 已经在图库里了`);
  else say(`${codeOf(id)} 已通过`, () => undoAccept(id));
});

/** 图库从来不删除图片，所以撤销通过就是下架 */
async function undoAccept(id) {
  const library = await api.pictures();
  await api.takeDown(library.filter((row) => row.id === id));
  await read(); // 画面上的图片可能只和这一张像
  await draw(wanted);
  say(`${codeOf(id)} 已下架，在图片页可以再上架`);
}

/** 换成“为什么退回”，或者换回“退回”和“通过” */
function askReason(isAsking) {
  decideButtons.hidden = isAsking;
  rejectPanel.hidden = !isAsking;
  pickReason(shown.similar ? '重复了' : null);
}

function pickReason(reason) {
  for (const button of reasonButtons) button.setAttribute('aria-pressed', button.textContent === reason);
  reasonProblem.textContent = '';
}

const pickedReason = () => reasonButtons.find((button) => button.ariaPressed === 'true');

rejectButton.addEventListener('click', () => {
  askReason(true);
  (pickedReason() ?? reasonButtons[0]).focus();
});
document.getElementById('cancel-reject').addEventListener('click', () => {
  askReason(false);
  rejectButton.focus();
});
for (const button of reasonButtons) button.addEventListener('click', () => pickReason(button.textContent));

onPress(document.getElementById('confirm-reject'), async () => {
  if (!isReady()) return;
  const reason = pickedReason()?.textContent;
  if (!reason) {
    reasonProblem.textContent = '请选一个原因';
    return;
  }
  const entry = shown;
  await decide(() => api.reject(entry, reason));
  moveFocus(rejectButton);
  say(`${entry.name} 已退回`, () => reopen(entry));
});

async function reopen(entry) {
  await api.reopen(entry);
  await read();
  tab = 'waiting';
  await draw(entry.digest);
  moveFocus(rejectButton);
}
onPress(document.getElementById('reopen'), async () => {
  if (isReady()) await reopen(shown);
});

/* ---------- 打开页面 ---------- */

for (const button of tabs) {
  button.addEventListener('click', async () => {
    lastOpen[tab] = wanted;
    tab = button.dataset.tab;
    await draw(lastOpen[tab]);
    scrollToRow();
  });
}

/** 打开地址里 # 后面的图片，它在哪个标签页都可以 */
async function openFromAddress() {
  const digest = location.hash.slice(1);
  tab = entries.find((entry) => entry.digest === digest)?.state ?? tab;
  await draw(digest);
}
window.addEventListener('hashchange', () => openFromAddress().then(scrollToRow));

await start(async () => {
  await read();
  await openFromAddress();
});
scrollToRow();

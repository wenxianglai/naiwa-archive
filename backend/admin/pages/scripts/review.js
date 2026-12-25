// 审核：一张一张地看 inbox/ 里的图片，写好合集和标签后通过，或者退回。也在这里收新图片。
import { api, imageOf, NoConnection, waitingImageOf } from './api.js';
import { copy, replaceRows } from './dom.js';
import { codeOf, count, weightOf } from './format.js';
import { afterMessage, dismiss, onPress, onArrowKeys, say, showWaiting, start, tell } from './shell.js';
import { showLabelEditor } from './labels.js';
import { readDraft, keepDraft, dropDraft, onOtherWindow } from './drafts.js';
import { chooseFiles, onDrop } from './files.js';
import { addToInbox, describeBatch, prepareBatch, takeBack } from './intake.js';

const tabs = [...document.querySelectorAll('.tabs button')];
const search = document.getElementById('search');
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
const clearSearch = document.getElementById('clear-search');
const labelsBox = document.getElementById('labels');

let entries = []; // inbox/ 里的所有图片，三个标签页的都在里面
let folder = '';
let names = { tag: [], series: [] };

let tab = 'waiting'; // 打开的标签页，和里面图片的 state 一样
let wanted; // 要打开的图片的 digest
const lastOpen = {}; // 每个标签页离开时打开的图片，也是 digest
let shown; // 画面上的图片。新的一张还没读好时，它是上一张
let editor; // 画面上这张图片的合集和标签

const listOf = (state) => entries.filter((entry) => entry.state === state);

/** 队列里的图片：打开的标签页里的，正在搜索时只有找到的 */
function listShown() {
  const words = search.value.trim().toLowerCase();
  return listOf(tab).filter((entry) => {
    const { tag = [], series } = readDraft(entry.digest) ?? {};
    const code = entry.meme && codeOf(entry.meme);
    const texts = [entry.name, code, entry.reason, entry.similar && '可能重复', series, ...tag]; // 没有的，join 会留空
    return texts.join(' ').toLowerCase().includes(words);
  });
}

/** 决定以后打开的图片：下一张，没有下一张就是上一张 */
function neighborOf({ digest }) {
  const list = listShown();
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
  if (entry.similar) return '可能重复'; // 比草稿要紧
  const draft = readDraft(entry.digest); // 草稿里的合集和标签连成一行，代替还没确定的大小
  const parts = draft && [draft.series, draft.tag.join('、')].filter(Boolean);
  return parts?.length ? parts.join(' · ') : weightOf(entry.bytes);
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

/** 别的地方改了草稿以后，更新队列里这张图片的说明 */
function drawNote(entry) {
  const note = queue.querySelector(`[data-id="${entry.digest}"] [data-part="note"]`);
  if (note) note.textContent = noteOf(entry);
}

function showEmpty() {
  const isSearching = listOf(tab).length > 0; // 有图片，只是没有找到
  const [title, text] = isSearching
    ? ['没有找到图片', '换一个词再试。']
    : {
        waiting: ['都审核完了', `选几张图片或一个文件夹，也可以直接拖进来。放进 ${folder} 的图片也会出现在这里。`],
        accepted: ['还没有通过的图片', '通过的图片会马上在网站上展示。'],
        rejected: ['还没有退回的图片', '退回的图片不会删除，可以重新审核。'],
      }[tab];
  emptyTitle.textContent = title;
  document.getElementById('empty-text').textContent = text;
  document.getElementById('empty-intake').hidden = isSearching || tab !== 'waiting';
  clearSearch.hidden = !isSearching;
}

/** 画标签页和队列，再打开 digests 里第一张在队列里的图片。都不在时，打开最前面的一张 */
async function draw(...digests) {
  for (const button of tabs) {
    button.setAttribute('aria-selected', button.dataset.tab === tab);
    button.querySelector('.badge').textContent = count(listOf(button.dataset.tab).length);
  }
  const list = listShown();
  desk.hidden = list.length === 0;
  empty.hidden = list.length > 0;
  if (list.length === 0) showEmpty();
  replaceRows(queue, list.map(buildRow));

  const found = digests.map((digest) => list.find((entry) => entry.digest === digest));
  await openEntry(found.find(Boolean) ?? list[0]);
}

/** 打开一张图片，它在哪个标签页都可以。搜索可能会挡住它，所以先清空 */
async function goTo(digest) {
  tab = entries.find((entry) => entry.digest === digest)?.state ?? tab;
  search.value = '';
  await draw(digest);
}

const openRow = () => queue.querySelector('[aria-pressed="true"]');

/** 打开的图片可能排在很后面，让队列滚动到它那一行。整行都看得见就不动，不然刚点的一行会跑掉 */
function scrollToRow() {
  const row = openRow();
  if (!row) return;
  const left = row.offsetLeft - queue.offsetLeft;
  const top = row.offsetTop - queue.offsetTop;
  const isInWidth = left >= queue.scrollLeft && left + row.offsetWidth <= queue.scrollLeft + queue.clientWidth;
  const isInHeight = top >= queue.scrollTop && top + row.offsetHeight <= queue.scrollTop + queue.clientHeight;
  if (!isInWidth || !isInHeight) queue.scrollTo(left, top);
}

/* ---------- 合集和标签 ---------- */

/** 换上画面上这张图片的合集和标签。每改一下就存成草稿 */
function showLabels() {
  const entry = shown;
  editor = showLabelEditor(labelsBox, names, readDraft(entry.digest) ?? { tag: [], series: null }, (labels) => {
    keepDraft(entry.digest, labels);
    drawNote(entry);
  });
}

/** 草稿变了，但不是在这个画面上写的：是别的窗口写的，或者 manifest.json 里的 */
function showDraft(digest) {
  const entry = entries.find((other) => other.digest === digest);
  if (entry) drawNote(entry);
  if (shown?.digest === digest && shown.state === 'waiting') showLabels();
}
onOtherWindow(showDraft);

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
  scrollToRow();
  showImages(entry, ...loading);
  showForm(entry);
  const next = neighborOf(entry);
  if (next) loadImages(next);
}

function showImage(figure, image, original) {
  figure.querySelector('img').replaceWith(image);
  figure.querySelector('a').href = original;
}

function showImages(entry, image, similarImage) {
  showImage(picture, image, waitingImageOf(entry.digest));
  picture.querySelector('figcaption').hidden = !similarImage;
  picture.querySelector('span').textContent = image.alt;
  similar.hidden = !similarImage;
  if (similarImage) {
    showImage(similar, similarImage, imageOf(entry.similar, 'original'));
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
    showLabels();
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

/**
 * 按过的按钮不见了，就把键盘的焦点交给 button。没有图片了，就交给标题。
 * 焦点还在别的地方就不动它，不然正在写标签的人按一下空格，就会通过下一张
 */
function keepFocus(button) {
  const { activeElement } = document;
  if (activeElement !== document.body && activeElement.checkVisibility()) return;
  ((shown && button) || emptyTitle).focus({ preventScroll: true });
}

onPress(acceptButton, async () => {
  if (!isReady()) return;
  const entry = shown;
  const { status, id } = await decide(async () => {
    const result = await api.accept(entry, editor.read());
    dropDraft(entry.digest); // 合集和标签已经在图库里了
    return result;
  });
  keepFocus(acceptButton);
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
  keepFocus(rejectButton);
  say(`${entry.name} 已退回`, () => reopen(entry));
});

async function reopen(entry) {
  await api.reopen(entry);
  await read();
  await goTo(entry.digest);
  keepFocus(rejectButton);
}
onPress(document.getElementById('reopen'), async () => {
  if (isReady()) await reopen(shown);
});

/* ---------- 收新图片 ---------- */

let queued = Promise.resolve(); // 一批一批地加，后面的等前面的做完，没有谁被漏掉

function enqueue(work) {
  const job = queued.then(work);
  queued = job.catch(() => {}); // 这批不管成不成，下一批都要能接着加
  return job;
}

async function pickFiles(selection) {
  if (selection.files.length === 0 && selection.folders === 0) return; // 在系统的窗口里按了取消
  dismiss();
  await enqueue(async () => addBatch(await prepareBatch(selection)));
}

/** 加一批文件，再打开新来的第一张 */
async function addBatch(batch) {
  const before = wanted;
  try {
    await addToInbox(batch, showDraft);
    await read();
  } catch (error) {
    if (!(error instanceof NoConnection)) throw error;
    const goOn = () => enqueue(() => addBatch(batch));
    const text = `${describeBatch(batch)}。${error.message}`;
    afterMessage(() => tell(text, { buttons: [['再试一次', goOn]], isProblem: true }));
    return;
  }

  // 一个文件夹要加好一会儿。这时去看了别的图片，或者正在搜索、写标签、选退回的原因，就留在那里
  const isWriting = document.activeElement.closest('#labels, .search') !== null;
  const isBusy = wanted !== before || isWriting || rejectPanel.checkVisibility();
  const first = batch.pictures.find(({ added }) => added) ?? batch.pictures.find(({ state }) => state === 'waiting');
  if (first && !isBusy) await goTo(first.digest);
  else await draw(wanted);
  keepFocus(openRow());

  const undo = ['撤销', () => undoBatch(batch, before)];
  const buttons = batch.pictures.some(({ added }) => added) ? [undo] : [];
  afterMessage(() => tell(describeBatch(batch), { buttons, isProblem: batch.refused.length > 0 }));
}

/** 从队列里拿走这批新加的图片，再打开加以前的那一张 */
async function undoBatch(batch, before) {
  const number = await takeBack(batch, showDraft);
  await read();
  await draw(wanted, before);
  keepFocus(openRow());

  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const left = listOf('waiting').filter(({ digest }) => added.includes(digest)).length;
  const text = `从队列里拿走了 ${count(number)} 张`;
  if (left === 0) say(text);
  else {
    tell(`${text}，还有 ${count(left)} 张没有拿走。可以再试一次，或者从 inbox 文件夹里删除`, {
      buttons: [['再试一次', () => undoBatch(batch, before)]],
      isProblem: true,
    });
  }
}

for (const button of document.querySelectorAll('[data-pick="files"]')) {
  onPress(button, async () => pickFiles(await chooseFiles({ folder: false })));
}
for (const button of document.querySelectorAll('[data-pick="folder"]')) {
  onPress(button, async () => pickFiles(await chooseFiles({ folder: true })));
}
onDrop(document.documentElement, pickFiles);

/* ---------- 标签页、搜索、键盘和打开页面 ---------- */

for (const button of tabs) {
  button.addEventListener('click', async () => {
    lastOpen[tab] = wanted;
    tab = button.dataset.tab;
    await draw(lastOpen[tab]);
  });
}

search.addEventListener('input', () => draw(wanted));
clearSearch.addEventListener('click', async () => {
  search.value = '';
  search.focus(); // 这个按钮马上就不见了
  await draw(wanted);
});

onArrowKeys((step) => {
  const list = listShown();
  const target = list[list.findIndex((entry) => entry.digest === wanted) + step];
  if (target) void openEntry(target);
});

/** 打开地址里 # 后面的图片 */
const openFromAddress = () => goTo(location.hash.slice(1));
window.addEventListener('hashchange', openFromAddress);

await start(async () => {
  await read();
  await openFromAddress();
});
scrollToRow(); // start() 打开 <main> 以前，滚动是白做的：这里再做一次

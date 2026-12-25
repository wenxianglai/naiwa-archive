// 每个页面都有的部分：顶栏、屏幕下方的提示和弹窗。
import { api, NoConnection } from './api.js';
import { count } from './format.js';

const SITE = 'http://127.0.0.1:5173/'; // 网站上线以后，换成正式的网址
const MESSAGE_TIME = 6000;

/* ---------- 顶栏 ---------- */

const header = document.querySelector('.header');
header.innerHTML = `
  <a class="home" href="./"><img src="images/logo.svg" alt="奶蛙档案馆">后台</a>
  <nav class="links" aria-label="后台导航">
    <a href="./">概览</a>
    <a href="review.html">审核<span class="badge" id="waiting" hidden></span></a>
    <a href="pictures.html">图片</a>
    <a href="categories.html">分类</a>
    <a href="users.html">用户</a>
  </nav>
  <a class="out" href="${SITE}">查看网站<svg class="icon" aria-hidden="true"><use href="images/icons.svg#out"></use></svg></a>
  <span class="library" hidden></span>
`;

const here = location.pathname.replace(/index\.html$/, '');
for (const link of header.querySelectorAll('.links a')) {
  if (link.pathname === here) link.setAttribute('aria-current', 'page');
}

/** 顶栏里等审核的张数 */
export function showWaiting(number) {
  const badge = document.getElementById('waiting');
  badge.textContent = count(number);
  badge.hidden = number === 0;
}

async function showLibrary() {
  const { library, temporary, storage, waiting } = await api.status();
  const name = header.querySelector('.library');
  name.textContent = temporary ? '示例图库' : '正式图库';
  name.title = temporary ? '重启以后，这里的改动都会还原' : `PostgreSQL 数据库 ${library}，图片在 ${storage}`;
  name.dataset.temporary = temporary;
  name.hidden = false;
  showWaiting(waiting);
}

/* ---------- 打开页面 ---------- */

const notice = document.createElement('div'); // 还没读到数据时，在 <main> 的位置说明情况
notice.className = 'page';

/** 打开页面时读数据，读到以后才显示 <main>。读不到时说明原因，可以重试 */
export async function start(load) {
  const main = document.querySelector('main');
  notice.remove();
  // 等审核的图片有几百张时，后台启动后的第一次要读几秒
  const waitedLong = setTimeout(() => {
    notice.innerHTML = '<section class="empty" role="status"><p>正在读图库…</p></section>';
    main.before(notice);
  }, 500);
  showLibrary().catch(() => {}); // 连不上时，下面会告诉用户
  try {
    await load();
    notice.remove();
    main.hidden = false;
  } catch (error) {
    notice.innerHTML = `
      <section class="empty" id="load-problem" role="alert">
        <h1 class="title-large">没有读到图库</h1>
        <p></p>
        <button class="button button-small" type="button">重试</button>
      </section>
    `;
    notice.querySelector('p').textContent = error.message;
    notice.querySelector('button').addEventListener('click', () => start(load));
    main.before(notice);
  } finally {
    clearTimeout(waitedLong);
  }
}

/* ---------- 提示 ---------- */

const message = document.createElement('div');
message.className = 'message';
let hideTimer;
let isProgress = false; // 提示说的是还没做完的事
let pressed = Promise.resolve(); // 提示里刚按过的按钮正在做的事
const later = []; // 后台做完的事，等现在的提示消失了再说

/** buttons 是 [[文字, 按下时要做的事], …] */
function show(text, { buttons = [], isProblem = false } = {}) {
  clearTimeout(hideTimer);
  isProgress = false;
  const words = document.createElement('span');
  words.textContent = text;
  message.replaceChildren(words, ...buttons.map(([label, action]) => createMessageButton(label, action)));
  message.dataset.problem = isProblem;
  message.setAttribute('role', isProblem ? 'alert' : 'status');
  // 弹窗开着时，只有弹窗里面的东西能按，所以提示要放进去
  (document.querySelector('dialog[open]:last-of-type') ?? document.body).append(message);
}

/** 用户又开始做别的事了，就收起上一个提示，不然看不到新的进度 */
export function dismiss() {
  clearTimeout(hideTimer);
  message.remove();
}

function showNext() {
  if (!message.isConnected) later.shift()?.();
}

function createMessageButton(label, action) {
  const button = document.createElement('button');
  button.className = 'text-button';
  button.type = 'button';
  button.textContent = label;
  button.addEventListener('click', (event) => {
    if (event.detail > 1) return; // 双击“下架”时，第二下可能正好落在刚出来的“撤销”上
    dismiss();
    pressed = act(label, action).then(showNext);
  });
  return button;
}

/** 连不上后台时，同一个按钮还能再按，不然就没有机会撤销了 */
async function act(label, action) {
  try {
    await action();
  } catch (error) {
    tell(error.message, { buttons: error instanceof NoConnection ? [[label, action]] : [], isProblem: true });
  }
}

/** 告诉用户做完了，过一会儿就消失。undo 是按“撤销”时要做的事，没有就不显示“撤销” */
export function say(text, undo) {
  show(text, { buttons: undo ? [['撤销', undo]] : [] });
  hideTimer = setTimeout(() => {
    dismiss();
    showNext();
  }, MESSAGE_TIME);
}

/** 告诉用户一件要看清楚的事，按了一个按钮才消失。最后总有“知道了” */
export function tell(text, { buttons = [], isProblem = false } = {}) {
  show(text, { buttons: [...buttons, ['知道了', () => {}]], isProblem });
}

/**
 * 说后台做完的事。用户还在看别的提示，就等它消失，不然它的“撤销”会不见。
 * 轮到的时候叫 show，它用 say 或 tell 说
 */
export function afterMessage(show) {
  void pressed.then(() => {
    if (message.isConnected && !isProgress) later.push(show);
    else show();
  });
}

function showProgress(text) {
  if (message.isConnected && !isProgress) return; // 上一个提示还没消失，不要盖住它
  if (message.isConnected) message.firstElementChild.textContent = text; // 不要每一步都重新弹出来
  else show(text);
  isProgress = true;
}

let jobs = 0; // 现在有几件事正在一步一步地做

/** 一个一个地做完 items，提示里说做到哪里了，例如“正在加入 12 / 40”。做完以前关掉页面，浏览器会先问一声 */
export async function doEach(items, doing, action) {
  jobs += 1;
  try {
    for (const [index, item] of items.entries()) {
      showProgress(`${doing} ${index + 1} / ${items.length}`);
      await action(item);
    }
  } finally {
    jobs -= 1;
  }
}
window.addEventListener('beforeunload', (event) => {
  if (jobs > 0) event.preventDefault();
});

/** 做 action，失败时告诉用户原因。按钮用 onPress，它会叫这个 */
export async function attempt(action) {
  try {
    await action();
  } catch (error) {
    tell(error.message, { isProblem: true });
  }
}

/**
 * 按下 button 时做 action。做完以前再按没有用，失败时告诉用户原因。
 * 双击的第二下和按住回车不放都不算，不然会决定刚换上来、还没看过的下一张图片。
 */
export function onPress(button, action) {
  button.addEventListener('keydown', (event) => {
    if (event.repeat) event.preventDefault();
  });
  button.addEventListener('click', async (event) => {
    if (button.ariaBusy === 'true' || event.detail > 1) return;
    button.ariaBusy = 'true'; // 不用 disabled，因为它会让键盘的焦点跑掉
    await attempt(action);
    button.ariaBusy = 'false';
  });
}

/**
 * 按 ← 时做 move(-1)，按 → 时做 move(1)。输入框里有字的时候不算，因为那时是在移动光标。
 * options 和 addEventListener 的一样，例如 { signal }
 */
export function onArrowKeys(move, options) {
  document.addEventListener(
    'keydown',
    (event) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      const isShortcut = event.altKey || event.ctrlKey || event.metaKey; // Alt 加 ← 是浏览器的后退
      if (!step || isShortcut || event.target.closest('select') || event.target.value) return;
      event.preventDefault(); // 不要同时左右滚动
      move(step);
    },
    options,
  );
}

/* ---------- 弹窗 ---------- */

/** 打开一个 <dialog>。按 Esc、按弹窗旁边或按带 data-close 的按钮时关上，关上以后删掉 */
export function openDialog(dialog) {
  // 双击打开弹窗时，第二下会落在弹窗里，不能让它按到什么。在弹窗里按过第一下以后，双击才算数
  let isUsed = false;
  dialog.addEventListener(
    'click',
    (event) => {
      if (event.detail < 2) isUsed = true;
      if (isUsed) return;
      event.preventDefault();
      event.stopImmediatePropagation();
    },
    { capture: true },
  );
  // 在输入框里选文字，松手时常常已经在弹窗外面。从旁边按下去的才算
  let pressedBeside = false;
  dialog.addEventListener('pointerdown', (event) => {
    pressedBeside = event.target === dialog;
  });
  dialog.addEventListener('click', (event) => {
    const isBeside = event.target === dialog && pressedBeside;
    if (isBeside || event.target.closest('[data-close]')) dialog.close();
  });
  dialog.addEventListener('close', () => {
    // 弹窗里的提示还没消失，就留在页面上，不然“撤销”会跟着弹窗一起不见
    if (dialog.contains(message)) document.body.append(message);
    dialog.remove();
  });
  document.body.append(dialog);
  dialog.showModal();
}

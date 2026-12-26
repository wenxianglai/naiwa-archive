// 每个页面都有的部分：顶栏、屏幕下方的提示和弹窗。
import { api } from './api.js';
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
  <a class="out" href="static/" title="导入整个文件夹、批量改标签、替换原图、官方头像">批量工具</a>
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
  const { library, temporary, waiting } = await api.status();
  const name = header.querySelector('.library');
  name.textContent = temporary ? '示例图库' : '正式图库';
  name.title = temporary ? '重启以后，这里的改动都会还原' : `PostgreSQL 数据库 ${library}`;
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
message.innerHTML = '<span></span><button class="text-button" type="button"></button>';
const [messageText, messageButton] = message.children;
let hideLater;
let whenPressed;

messageButton.addEventListener('click', () => {
  message.remove();
  void attempt(whenPressed);
});

function show(text, { button = '', action = () => {}, isProblem = false } = {}) {
  clearTimeout(hideLater);
  messageText.textContent = text;
  messageButton.textContent = button;
  messageButton.hidden = !button;
  whenPressed = action;
  message.dataset.problem = isProblem;
  message.setAttribute('role', isProblem ? 'alert' : 'status');
  // 弹窗开着时，只有弹窗里面的东西能按，所以提示要放进去
  (document.querySelector('dialog[open]:last-of-type') ?? document.body).append(message);
}

/** 告诉用户做完了。undo 是按“撤销”时要做的事，没有就不显示“撤销” */
export function say(text, undo) {
  show(text, undo && { button: '撤销', action: undo });
  hideLater = setTimeout(() => message.remove(), MESSAGE_TIME);
}

/** 告诉用户哪里不对，按“知道了”才消失 */
function warn(text) {
  show(text, { button: '知道了', isProblem: true });
}

async function attempt(action) {
  try {
    await action();
  } catch (error) {
    warn(error.message);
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

/* ---------- 弹窗 ---------- */

/** 打开一个 <dialog>。按 Esc、按弹窗旁边或按带 data-close 的按钮时关上，关上以后删掉 */
export function openDialog(dialog) {
  // 在输入框里选文字，松手时常常已经在弹窗外面。从旁边按下去的才算
  let pressedBeside = false;
  dialog.addEventListener('pointerdown', (event) => {
    pressedBeside = event.target === dialog;
  });
  dialog.addEventListener('click', (event) => {
    const isBeside = event.target === dialog && pressedBeside && event.detail < 2; // 双击打开时，第二下会落在旁边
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

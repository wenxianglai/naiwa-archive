// 屏幕下方的提示，由 components/Message.tsx 显示。
import { createStore } from '../data/store';
import { NoConnection } from './data/api';

const MESSAGE_TIME = 6000;

export interface MessageButton {
  readonly label: string;
  readonly action: () => unknown;
}

interface Message {
  /** 每个提示一个新的。进度往前走时不变，提示就不会每一步都重新弹出来 */
  readonly key: number;
  readonly text: string;
  readonly buttons: readonly MessageButton[];
  readonly isProblem: boolean;
  /** 说的是还没做完的事 */
  readonly progress?: { readonly completed: number; readonly total: number };
  /** 弹窗开着时，只有弹窗里面的东西能按，所以提示要放进去 */
  readonly dialog: HTMLDialogElement | null;
}

interface Options {
  readonly buttons?: readonly MessageButton[];
  readonly isProblem?: boolean;
}

export const message = createStore<Message | null>(null);

const openDialogs = () => [...document.querySelectorAll<HTMLDialogElement>('dialog[open]')];

let key = 0;
let hideTimer: number | undefined;
let pressed: Promise<unknown> = Promise.resolve(); // 提示里刚按过的按钮正在做的事
const later: (() => void)[] = []; // 后台做完的事，等现在的提示消失了再说

function show(text: string, { buttons = [], isProblem = false }: Options, progress?: Message['progress']): void {
  window.clearTimeout(hideTimer);
  key += 1;
  message.set({ key, text, buttons, isProblem, progress, dialog: openDialogs().at(-1) ?? null });
}

/** 用户又开始做别的事了，就收起上一个提示，不然看不到新的进度 */
export function dismiss(): void {
  window.clearTimeout(hideTimer);
  message.set(null);
}

/** 弹窗关上了。里面的提示还没消失，就换个地方，不然“撤销”会跟着弹窗一起不见 */
export function leaveDialog(dialog: HTMLDialogElement): void {
  const now = message.get();
  if (now?.dialog !== dialog) return;
  message.set({ ...now, dialog: openDialogs().filter((other) => other !== dialog).at(-1) ?? null });
}

function showNext(): void {
  if (!message.get()) later.shift()?.();
}

export function pressMessageButton(button: MessageButton): void {
  dismiss();
  pressed = act(button).then(showNext);
}

const reasonOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** 连不上后台时，同一个按钮还能再按，不然就没有机会撤销了 */
async function act(button: MessageButton): Promise<void> {
  try {
    await button.action();
  } catch (error) {
    tell(reasonOf(error), { buttons: error instanceof NoConnection ? [button] : [], isProblem: true });
  }
}

/** 告诉用户做完了，过一会儿就消失。undo 是按“撤销”时要做的事，没有就不显示“撤销” */
export function say(text: string, undo?: () => unknown): void {
  show(text, { buttons: undo ? [{ label: '撤销', action: undo }] : [] });
  hideTimer = window.setTimeout(() => {
    dismiss();
    showNext();
  }, MESSAGE_TIME);
}

/** 告诉用户一件要看清楚的事，按了一个按钮才消失。最后总有“知道了” */
export function tell(text: string, { buttons = [], isProblem }: Options = {}): void {
  show(text, { buttons: [...buttons, { label: '知道了', action: () => {} }], isProblem });
}

/**
 * 说后台做完的事。用户还在看别的提示，就等它消失，不然它的“撤销”会不见。
 * 轮到的时候叫 speak，它用 say 或 tell 说
 */
export function afterMessage(speak: () => void): void {
  void pressed.then(() => {
    const now = message.get();
    if (now && !now.progress) later.push(speak);
    else speak();
  });
}

function showProgress(doing: string, completed: number, total: number): void {
  // 文字说当前是第几张，进度条只计已经处理完的。
  const text = `${doing} ${completed + 1} / ${total}`;
  const progress = { completed, total };
  const now = message.get();
  if (!now) show(text, {}, progress);
  else if (now.progress) message.set({ ...now, text, progress });
  // 不是进度的提示还没消失，不要盖住它
}

let jobs = 0; // 现在有几件事正在一步一步地做

/** 一个一个地做完 items，提示里说做到哪里了，例如“正在加入 12 / 40”。做完以前关掉页面，浏览器会先问一声 */
export async function doEach<Item>(
  items: readonly Item[],
  doing: string,
  action: (item: Item) => Promise<unknown>,
): Promise<void> {
  jobs += 1;
  try {
    for (const [index, item] of items.entries()) {
      showProgress(doing, index, items.length);
      await action(item);
    }
  } finally {
    jobs -= 1;
  }
}

window.addEventListener('beforeunload', (event) => {
  if (jobs > 0) event.preventDefault();
});

/** 做 action，失败时告诉用户原因。按钮用 PressButton，它会叫这个 */
export async function attempt(action: () => unknown): Promise<void> {
  try {
    await action();
  } catch (error) {
    tell(reasonOf(error), { isProblem: true });
  }
}

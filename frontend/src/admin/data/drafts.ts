// 写好、还没有收录的名称、合集和标签。每改一下就存进浏览器，关掉页面再回来还在。审核页和上传弹窗用同一份。
import { useSyncExternalStore } from 'react';
import type { Labels } from './api';

const PREFIX = 'naiwa:v1:'; // 后面是图片的 digest

/** 旧草稿和只写标签的清单可以省略名称。null 表示明确留空 */
export type Draft = Omit<Labels, 'name'> & { readonly name?: string | null };

const listeners = new Set<() => void>();
const changedElsewhere = new Map<string, number>(); // digest → 不是在编辑控件里改的，有几次

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function announce(digest: string, isElsewhere: boolean): void {
  if (isElsewhere) changedElsewhere.set(digest, (changedElsewhere.get(digest) ?? 0) + 1);
  for (const listener of listeners) listener();
}

function savedText(digest: string): string | null {
  try {
    return localStorage.getItem(PREFIX + digest);
  } catch {
    return null; // 浏览器不让存
  }
}

function parse(text: string | null): Draft | null {
  if (!text) return null;
  try {
    const { name, tag, series } = JSON.parse(text) as Draft;
    return name === undefined ? { tag, series } : { name, tag, series };
  } catch {
    return null; // 没有存过，或者存的坏了
  }
}

export const readDraft = (digest: string): Draft | null => parse(savedText(digest));

const textOf = ({ name, tag, series }: Draft) => JSON.stringify({ name, tag, series });

function save(digest: string, labels: Draft | null, isElsewhere: boolean): void {
  try {
    if (labels === null) localStorage.removeItem(PREFIX + digest);
    else localStorage.setItem(PREFIX + digest, textOf(labels));
  } catch {
    // 浏览器不让存时，草稿就没有了，但是不能挡住审核
  }
  announce(digest, isElsewhere);
}

/** 用户在编辑控件里写的。original 是控件里本来有的 */
export const keepDraft = (digest: string, labels: Labels, original?: Labels) =>
  save(digest, original && textOf(labels) === textOf(original) ? null : labels, false);

export const replaceDraft = (digest: string, draft: Draft | null) => save(digest, draft, true);
export const dropDraft = (digest: string) => save(digest, null, false);

// 别的窗口改了草稿
window.addEventListener('storage', ({ key }) => {
  if (key?.startsWith(PREFIX)) announce(key.slice(PREFIX.length), true);
});

/** 在组件里用，草稿变了就重新显示 */
export const useDraft = (digest: string): Draft | null =>
  parse(useSyncExternalStore(subscribe, () => savedText(digest)));

/** 草稿在别的地方改了时，action 会收到是哪张图片的。返回的函数用来停止 */
export function onDraftElsewhere(action: (digest: string) => void): () => void {
  const seen = new Map(changedElsewhere);
  return subscribe(() => {
    for (const [digest, times] of changedElsewhere) {
      if (seen.get(digest) === times) continue;
      seen.set(digest, times);
      action(digest);
    }
  });
}

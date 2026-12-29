// 写好、还没有收录的名称、合集和标签。每改一下就存进浏览器，关掉页面再回来还在。审核页和上传弹窗用同一份。
import { useCallback, useSyncExternalStore } from 'react';
import type { Labels } from './api';

export type Draft = Omit<Labels, 'name'> & { readonly name?: string | null };

const PREFIX = 'naiwa:v1:'; // 后面是图片的 digest

// 按图片通知，批量保存时每张卡片只读自己的草稿。
const listeners = new Map<string, Set<() => void>>();
const elsewhere = new Set<(digest: string) => void>();

function subscribe(digest: string, listener: () => void) {
  const group = listeners.get(digest) ?? new Set<() => void>();
  listeners.set(digest, group);
  group.add(listener);
  return () => {
    group.delete(listener);
    if (!group.size) listeners.delete(digest);
  };
}

// 整个队列的筛选和进度共用一次刷新，逐张保存仍然只通知对应卡片。
let revision = 0;
const observers = new Set<() => void>();
function observe(callback: () => void) {
  observers.add(callback);
  return () => { observers.delete(callback); };
}
export const useDraftVersion = () => useSyncExternalStore(observe, () => revision);
export function editedAt(digest: string): number {
  try { return JSON.parse(savedText(digest) ?? 'null')?.editedAt ?? 0; }
  catch { return 0; }
}

let dirty = false;
function announce(digest: string, isElsewhere: boolean): void {
  revision++;
  if (!dirty) {
    dirty = true;
    queueMicrotask(() => {
      dirty = false;
      observers.forEach((listener) => listener());
    });
  }
  if (isElsewhere) {
    for (const action of elsewhere) action(digest);
  }
  listeners.get(digest)?.forEach((listener) => listener());
}

function savedText(digest: string): string | null {
  try {
    return localStorage.getItem(PREFIX + digest);
  } catch {
    return null; // 浏览器不让存
  }
}

function stored(text: string | null) {
  if (!text) return null;
  try {
    const { name, tag, series } = JSON.parse(text) as Draft;
    if (!Array.isArray(tag) || !tag.every((item) => typeof item === 'string') ||
        (name !== undefined && name !== null && typeof name !== 'string') ||
        (series !== null && typeof series !== 'string')) return null;
    return { name, tag, series };
  } catch {
    return null; // 没有存过，或者存的坏了
  }
}

/** 导入清单时要区分无名称字段的旧草稿和明确清空的名称。 */
export const readStoredDraft = (digest: string) => stored(savedText(digest));

function parse(text: string | null, defaultName: string | null = null): Labels | null {
  const draft = stored(text);
  if (!draft) return null;
  const { name = defaultName, tag, series } = draft;
  return { name, tag, series };
}

/** 没有草稿时返回 null。以前的草稿里没有名称这一项，这时用传入的默认名称 */
export const readDraft = (digest: string, defaultName?: string | null): Labels | null =>
  parse(savedText(digest), defaultName);

const textOf = ({ name, tag, series }: Labels) => JSON.stringify({ name, tag, series });

function save(digest: string, labels: Draft | null, isElsewhere: boolean): boolean {
  try {
    if (labels === null) localStorage.removeItem(PREFIX + digest);
    else localStorage.setItem(PREFIX + digest, JSON.stringify({ ...labels, editedAt: Date.now() }));
  } catch {
    return false; // 批量页要能指出哪些没有存下来
  }
  announce(digest, isElsewhere);
  return true;
}

/** 用户在编辑控件里写的。original 是控件里本来有的 */
export const keepDraft = (digest: string, labels: Labels, original?: Labels) =>
  save(digest, original && textOf(labels) === textOf(original) ? null : labels, false);

/** 不是在编辑控件里写的，例如 manifest.json 里的。正打开着这张图片的控件会换上它 */
export const replaceDraft = (digest: string, labels: Draft | null) => save(digest, labels, true);

export const dropDraft = (digest: string) => save(digest, null, false);
/** 撤销了加入。正打开着这张图片的控件也要清空 */
export const takeAwayDraft = (digest: string) => save(digest, null, true);

// 别的窗口改了草稿
window.addEventListener('storage', ({ key }) => {
  if (key?.startsWith(PREFIX)) announce(key.slice(PREFIX.length), true);
});

/** 在组件里用，草稿变了就重新显示 */
export function useDraft(digest: string, defaultName?: string | null): Labels | null {
  const listen = useCallback((listener: () => void) => subscribe(digest, listener), [digest]);
  return parse(useSyncExternalStore(listen, () => savedText(digest)), defaultName);
}

/** 草稿在别的地方改了时，action 会收到是哪张图片的。返回的函数用来停止 */
export function onDraftElsewhere(action: (digest: string) => void): () => void {
  elsewhere.add(action);
  return () => elsewhere.delete(action);
}

// 备份必须区分“读不到”和“没有草稿”。保留原文，用于确认导入前再次核对。
export function draftSnapshot(): Map<string, string> {
  const texts = new Map<string, string>();
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key?.startsWith(PREFIX)) continue;
      const text = localStorage.getItem(key);
      if (text !== null) texts.set(key.slice(PREFIX.length), text);
    }
  } catch {
    throw new Error('无法读取草稿，请检查浏览器的网站存储权限');
  }
  return texts;
}

/** 从备份恢复时保留原有的编辑时间，旧草稿可以没有 name 和 editedAt。 */
export function restoreDraft(digest: string, before: string | null, text: string) {
  try {
    if (localStorage.getItem(PREFIX + digest) !== before) return '草稿已变动，请重新预览';
    localStorage.setItem(PREFIX + digest, text);
  } catch {
    return '保存失败，请检查浏览器存储空间和权限';
  }
  announce(digest, true);
  return null;
}

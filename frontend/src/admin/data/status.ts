// 有几张图片等审核，和动态页叫什么。顶栏和别的页面都用。
import { useEffect, useEffectEvent, useRef } from 'react';
import { createStore } from '../../data/store';
import { api } from './api';

export const libraryName = createStore('');
export const waiting = createStore(0);
export const pendingSubmissions = createStore(0);
export const pendingDuplicates = createStore<number | undefined>(undefined);
export const pendingComments = createStore(0);
let badgeRevision = 0;

/** 列表已数过待审图片，较早发出的状态请求不能再改写这个数字。 */
export function showWaiting(count: number) {
  badgeRevision++;
  waiting.set(count);
}

/** 记住本页上传和撤销的次数。打开审核页的请求还没回来时也不会漏掉变化。 */
export const inboxChanges = createStore(0);

export function notifyInboxChange(): void {
  inboxChanges.set(inboxChanges.get() + 1);
  void readStatus().catch(() => {});
}

export async function loadInbox(signal?: AbortSignal, focus = '') {
  const localVersion = inboxChanges.get();
  return { ...await api.inbox(signal, focus), localVersion };
}

/** 轮询和手动刷新共用请求。本页又上传或撤销时，重新读取，丢弃较早的结果。 */
export function useInboxRefresh(
  active: boolean,
  localVersion: number,
  read: (signal: AbortSignal) => Promise<void>,
  onError?: (error: Error) => void,
) {
  const changes = inboxChanges.use();
  const pending = useRef<AbortController | null>(null);

  async function refresh() {
    if (!active || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    try {
      await read(controller.signal);
    } catch (error) {
      if (!controller.signal.aborted) onError?.(error as Error);
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  const refreshNow = useEffectEvent(refresh);
  useEffect(() => () => {
    pending.current?.abort();
    pending.current = null;
  }, [active, changes]);
  useEffect(() => {
    if (active && localVersion !== changes) void refreshNow();
  }, [active, changes, localVersion]);
  return refresh;
}

/** 云端不提供本机修复模型，读到本地后台状态后再显示修复入口。 */
export const canRestore = createStore(false);

/** 正式图库的动态统计仅包含点赞，用户投稿单独审核。 */
export const activityName = createStore('点赞动态');

export async function readStatus(): Promise<void> {
  const revision = ++badgeRevision;
  const status = await api.status();
  libraryName.set(status.temporary ? '示例图库' : '正式图库');
  pendingSubmissions.set(status.submissions ?? 0);
  pendingComments.set(status.comments ?? 0);
  if (revision === badgeRevision) waiting.set(status.waiting);
  canRestore.set(status.cloud !== true);
  activityName.set(status.temporary ? '动态' : '点赞动态');
}

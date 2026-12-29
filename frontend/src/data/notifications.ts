import { useEffect } from 'react';
import type { NotificationCategory } from '../../naiwa';
import { asMember, getAccount, onAccountSwitch, useAccount } from './account';
import { api } from './api';
import { isDemo } from './samples';
import { createStore } from './store';

export function getInbox(query: { category: NotificationCategory; unread_only?: boolean; before?: number; limit?: number }) {
  return asMember(api.notifications(query));
}

export function markRead(change: { id: number } | { through: number; category: NotificationCategory }) {
  return asMember(api.readNotifications(change));
}

// 只在内存中保留未读数，消息正文由收件箱页面单独加载。
const unread = createStore(0);
let version = 0;
onAccountSwitch(() => {
  version++;
  unread.set(0);
});

export function setUnread(owner: number, count: number) {
  if (owner !== getAccount()?.id) return;
  version++;
  unread.set(count);
}

export async function refreshUnread() {
  const owner = getAccount()?.id;
  if (!owner || document.hidden || isDemo) return;
  const run = ++version;
  try {
    const result = await getInbox({ category: 'all', limit: 0 });
    if (run === version && result.user_id === owner) setUnread(owner, result.unread);
  } catch {
    // 临时断网保留上一次结果，下一次进入页面再查。
  }
}

export const useUnread = unread.use;

export function useNotificationBadge() {
  const id = useAccount()?.id;
  useEffect(() => {
    if (!id || isDemo) return;
    void refreshUnread();
    const timer = window.setInterval(refreshUnread, 30000);
    document.addEventListener('visibilitychange', refreshUnread);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshUnread);
    };
  }, [id]);
  return useUnread();
}

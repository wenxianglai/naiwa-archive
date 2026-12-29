// 有几张图片等审核，和动态页叫什么。顶栏和别的页面都用。
import { createStore } from '../../data/store';
import { api } from './api';

export const waiting = createStore(0);
export const pendingSubmissions = createStore(0);
export const pendingComments = createStore(0);

/** 正式图库的动态统计仅包含点赞，用户投稿单独审核。 */
export const activityName = createStore('点赞动态');

export async function readStatus(): Promise<void> {
  const status = await api.status();
  waiting.set(status.waiting);
  pendingSubmissions.set(status.submissions ?? 0);
  pendingComments.set(status.comments ?? 0);
  activityName.set(status.temporary ? '动态' : '点赞动态');
}

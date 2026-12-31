// 有几张图片等审核，和动态页叫什么。顶栏和别的页面都用。
import { createStore } from '../../data/store';
import { api } from './api';

export const waiting = createStore(0);

/** 云端不提供本机修复模型，读到本地后台状态后再显示修复入口。 */
export const canRestore = createStore(false);

/** 正式图库只记录点赞。评论、收藏和投稿只有示例图库里有 */
export const activityName = createStore('点赞动态');

export async function readStatus(): Promise<void> {
  const status = await api.status();
  waiting.set(status.waiting);
  canRestore.set(status.cloud !== true);
  activityName.set(status.temporary ? '动态' : '点赞动态');
}

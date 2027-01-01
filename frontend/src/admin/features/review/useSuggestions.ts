import { useModelStatus } from '../models/useModelStatus';
import { applySuggestions, type useReviewRefresh } from './desk';

/** 空队列也读取云端状态，其他管理员更新队列时才重读图片。 */
export function useSuggestions({ state, refresh, active, batch }: ReturnType<typeof useReviewRefresh>) {
  useModelStatus(active && state.analysis === 'cloud', (status) => {
    if (status.inbox_revision !== undefined && status.inbox_revision !== state.inboxRevision) void refresh();
    else void applySuggestions(status, batch);
  }, undefined, true);
}

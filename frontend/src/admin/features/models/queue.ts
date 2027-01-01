import type { Entry, ModelReview } from '../../data/api';

export const PAGE_SIZE = 32;
const MAX_BYTES = 32 * 1024 * 1024;

export const states = {
  all: '全部', idle: '未运行', active: '处理中', done: '已回传', failed: '失败', manual: '仅可手审',
};
export type Filter = keyof typeof states;

/** 只依赖待审核状态和图片摘要。后续用户投稿进入同一队列即可。 */
export function queueFor(entries: readonly Entry[], status?: ModelReview) {
  return entries.filter((entry) => entry.state === 'waiting').map((entry) => {
    const job = status?.jobs[entry.digest];
    const result = status?.results[entry.digest] ?? entry.suggestion;
    const manual = entry.media_type === 'gif' ? 'GIF 仅人工审核' : entry.bytes > MAX_BYTES ? '超过 32 MiB' :
      (entry.width ?? 0) <= 0 || (entry.height ?? 0) <= 0 ? '无法读取尺寸' : null;
    const state = manual ? 'manual' : job === 'failed' ? 'failed' :
      job ? 'active' : result ? 'done' : 'idle';
    const selectable = status?.operator === true && status.connected === true && state !== 'active' && state !== 'manual';
    return { entry, state, job, result, selectable, manual } as const;
  });
}

export type Row = ReturnType<typeof queueFor>[number];

export function filterRows(rows: readonly Row[], filter: Filter, query: string) {
  const words = query.trim().toLowerCase();
  return rows.filter(({ entry, state, result }) => (filter === 'all' || state === filter) &&
    (!words || [entry.name, entry.source_title, result?.name, result?.series, ...(result?.tag ?? [])]
      .join(' ').toLowerCase().includes(words)));
}

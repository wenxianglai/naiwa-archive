import { json, request, type Labels, type Picture } from './api';

export type Status = 'pending' | 'deferred' | 'confirmed' | 'dismissed';
export type ScanMode = 'auto' | 'full' | 'report';
export interface Job {
  id: string | null;
  state: 'idle' | 'running' | 'stopping' | 'stopped' | 'publishing' | 'done' | 'failed';
  processed: number | null;
  pairs: number | null;
  cached: boolean | null;
  error: string | null;
}

export interface Pair {
  id: number;
  a: Picture;
  b: Picture;
  revision: string;
  score: number;
  model_version: string;
  status: Status;
}

export interface RecordOfMerge {
  id: number;
  source_id: number;
  target_id: number;
  created_at: string;
  undone_at: string | null;
}

export interface Snapshot extends Labels {
  id: number;
  likes: number;
  legacy_likes: number;
  media: { width: number; height: number; sha256: string };
}

interface Preview {
  revision: string;
  target: Snapshot;
  source: Snapshot;
}

export interface MergePreview extends Preview {
  target_locked: boolean;
  after: Snapshot;
  media_id: number;
  overlap: number;
  registered: number;
  conflicts: string[];
  can_merge: boolean;
}

export type Field = 'name' | 'series' | 'tag' | 'media';
export type Resolution = Partial<Record<Field, 'current' | 'before'>>;
export interface UndoPreview extends Preview {
  current: Snapshot;
  conflicts: Field[];
  can_undo: boolean;
}

export interface Selection {
  a: Picture;
  b: Picture;
  candidate?: number;
}

export interface Options {
  target_id?: number;
  media_id?: number;
  metadata?: Labels;
}

export interface Write {
  operation_id: string;
  revision: string;
}

export const PAGE_SIZE = 30;

function page<T>(path: string, offset: number) {
  return request<{ total: number; items: T[] }>(path + 'limit=' + PAGE_SIZE + '&offset=' + offset);
}

// 预览和提交使用完全相同的选项。候选对的编号由后台确定。
function merge<T>({ a, b, candidate }: Selection, options: Options, write?: Write) {
  const path = candidate ? `duplicates/${candidate}/merge` : 'merges';
  const selection = candidate ? {} : { ids: [a.id, b.id] };
  return request<T>(path + (write ? '' : '/preview'), json('POST', { ...selection, ...options, ...write }));
}

export const duplicates = {
  previewPending: (signal: AbortSignal) =>
    request<{ total: number; items: Pair[] }>('duplicates?status=pending&limit=2', { signal }),
  job: () => request<Job>('duplicates/scan'),
  start: (mode: ScanMode) => request<Job>('duplicates/scan', json('POST', { mode })),
  stop: (id: string) => request<Job>('duplicates/scan/stop', json('POST', { id })),
  list: (status: Status, offset: number) => page<Pair>(`duplicates?status=${status}&`, offset),
  decide: (pair: Pair, action: 'confirm' | 'dismiss' | 'defer' | 'reopen') =>
    request<Pair>(`duplicates/${pair.id}/${action}`, json('POST', { revision: pair.revision })),
  preview: (pair: Selection, options: Options) => merge<MergePreview>(pair, options),
  commit: (pair: Selection, options: Options, write: Write) => merge<RecordOfMerge>(pair, options, write),
  history: (offset: number) => page<RecordOfMerge>('merges?', offset),
  previewUndo: (id: number, resolve: Resolution) =>
    request<UndoPreview>(`merges/${id}/undo/preview`, json('POST', { resolve })),
  undo: (id: number, resolve: Resolution, write: Write) =>
    request<RecordOfMerge>(`merges/${id}/undo`, json('POST', { resolve, ...write })),
};

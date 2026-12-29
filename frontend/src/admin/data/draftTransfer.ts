import { LONGEST_NAME } from '../labels';
import type { Entry, Labels } from './api';
import { draftSnapshot, restoreDraft } from './drafts';

const FORMAT = 'naiwa.drafts';
const VERSION = 1;
const MAX_RECORDS = 50_000;
const MAX_BYTES = 16 * 1024 * 1024;
const DIGEST = /^[a-f0-9]{64}$/;

type Draft = Pick<Labels, 'tag' | 'series'> & { name?: string | null; editedAt?: number };
export type DraftRecord = Draft & { digest: string };
type Inbox = readonly Pick<Entry, 'digest' | 'state' | 'name'>[];
type Issue = { title: string; reason: string };
type Change = {
  title: string;
  incoming: DraftRecord;
  before: string | null;
};

export interface Preview {
  additions: Change[];
  conflicts: (Change & { local: DraftRecord })[];
  same: string[];
  missing: string[];
  decided: string[];
  invalid: Issue[];
}

const object = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === 'object' && !Array.isArray(value);

function label(value: unknown): value is string {
  return typeof value === 'string' && !!value.trim() && [...value].length <= LONGEST_NAME &&
    !/[\u0000\uD800-\uDFFF]/u.test(value);
}

function valid(value: unknown): value is Draft {
  if (!object(value)) return false;
  const { name, tag, series, editedAt } = value;
  return Object.keys(value).every((key) => ['name', 'tag', 'series', 'editedAt'].includes(key)) &&
    (name === undefined || name === null || label(name)) &&
    Array.isArray(tag) && tag.every(label) && new Set(tag).size === tag.length &&
    (series === null || label(series)) &&
    (editedAt === undefined || (typeof editedAt === 'number' && Number.isSafeInteger(editedAt) && editedAt >= 0));
}

function fromStorage(digest: string, text: string): DraftRecord | undefined {
  try {
    const draft: unknown = JSON.parse(text);
    if (DIGEST.test(digest) && valid(draft)) return { digest, ...draft };
  } catch {
    // 损坏的草稿保留在原处，导入时也不能把它当作空白。
  }
}

export function collectDrafts(entries: Inbox) {
  const stored = draftSnapshot();
  const known = new Set(entries.map(({ digest }) => digest));
  const records: DraftRecord[] = [];
  const invalid: string[] = [];
  for (const [digest, text] of stored) {
    const record = fromStorage(digest, text);
    if (record) records.push(record);
    else invalid.push(digest);
  }
  return { records, invalid, unmatched: records.filter(({ digest }) => !known.has(digest)).length };
}

function checkSize(bytes: number) {
  if (bytes > MAX_BYTES) throw new Error('草稿文件不能超过 16 MB');
}

function checkCount(length: number) {
  if (length > MAX_RECORDS) throw new Error('一次最多处理 50,000 条草稿');
}

export function draftFile(records: readonly DraftRecord[]) {
  checkCount(records.length);
  const exportedAt = new Date().toISOString();
  const text = JSON.stringify({ format: FORMAT, version: VERSION, exportedAt, records });
  const file = new File([text], 'naiwa-drafts-' + exportedAt.slice(0, 10) + '.json', { type: 'application/json' });
  checkSize(file.size);
  return file;
}

export async function readDraftFile(file: File): Promise<unknown[]> {
  checkSize(file.size);
  let data: unknown;
  try {
    data = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()));
  } catch {
    throw new Error('文件读不了，请选择 UTF-8 编码的草稿 JSON');
  }
  if (!object(data) || data.format !== FORMAT || !Array.isArray(data.records) ||
      typeof data.exportedAt !== 'string' || !Number.isFinite(Date.parse(data.exportedAt))) {
    throw new Error('请选择从「审核」导出的草稿文件');
  }
  if (data.version !== VERSION) throw new Error('暂不支持这个草稿版本，请检查导出端和导入端的版本');
  checkCount(data.records.length);
  return data.records;
}

function sameLabels(a: Draft, b: Draft) {
  return a.name === b.name && a.series === b.series && a.tag.length === b.tag.length &&
    a.tag.every((item, index) => item === b.tag[index]);
}

export function previewDrafts(records: readonly unknown[], entries: Inbox, accepting: ReadonlySet<string>): Preview {
  checkCount(records.length);
  const stored = draftSnapshot();
  const inbox = new Map(entries.map((entry) => [entry.digest, entry]));
  const result: Preview = { additions: [], conflicts: [], same: [], missing: [], decided: [], invalid: [] };
  const counts = new Map<string, number>();
  for (const row of records) {
    if (object(row) && typeof row.digest === 'string') counts.set(row.digest, (counts.get(row.digest) ?? 0) + 1);
  }
  records.forEach((row, index) => {
    const position = `第 ${index + 1} 条`;
    if (!object(row) || typeof row.digest !== 'string' || !DIGEST.test(row.digest)) {
      result.invalid.push({ title: position, reason: '图片摘要无效' });
      return;
    }
    const { digest, ...draft } = row;
    const entry = inbox.get(digest);
    const title = entry?.name ?? digest;
    if (counts.get(digest) !== 1) {
      result.invalid.push({ title: position, reason: '文件中重复的图片摘要' });
    } else if (!valid(draft)) {
      result.invalid.push({ title: position, reason: '草稿字段或内容无效' });
    } else if (!entry) {
      result.missing.push(title);
    } else if (entry.state !== 'waiting' || accepting.has(digest)) {
      result.decided.push(title);
    } else {
      const before = stored.get(digest) ?? null;
      const incoming = { digest, ...draft };
      if (before === null) {
        result.additions.push({ title, incoming, before });
      } else {
        const local = fromStorage(digest, before);
        if (!local) result.invalid.push({ title, reason: '本地草稿损坏，已保留原值' });
        else if (sameLabels(local, incoming)) result.same.push(title);
        else result.conflicts.push({ title, incoming, before, local });
      }
    }
  });
  return result;
}

/** entries 来自确认时重新读取的队列。仅写浏览器草稿，不修改审核状态。 */
export function applyDrafts(changes: readonly Change[], entries: Inbox, accepting: ReadonlySet<string>) {
  const waiting = new Set(entries.filter((entry) => entry.state === 'waiting').map((entry) => entry.digest));
  const failed: Issue[] = [];
  for (const { title, before, incoming: { digest, ...draft } } of changes) {
    const reason = waiting.has(digest) && !accepting.has(digest)
      ? restoreDraft(digest, before, JSON.stringify(draft))
      : '图片已移出待审核队列';
    if (reason) failed.push({ title, reason });
  }
  return { saved: changes.length - failed.length, failed };
}

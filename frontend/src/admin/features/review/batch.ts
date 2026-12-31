import type { Entry, Labels } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import { dropDraft, readStoredDraft, replaceDraft, type Draft } from '../../data/drafts';
import { waiting } from '../../data/status';
import { doEach } from '../../messages';
import { entriesIn, readInbox } from './desk';
import { labelsFor } from './opinion';

export type TagMode = 'add' | 'remove' | 'replace';
export interface Change {
  mode: TagMode;
  tags: readonly string[];
  series?: string | null;
}
export interface Plan {
  entry: Entry;
  before: Labels;
  after: Labels;
  /** 明确清空名称或合集时，即使暂时没有建议也要记住。 */
  explicitClear?: 'name' | 'series';
}
export type Undo = () => Promise<number>;
const equal = (a: Labels, b: Labels) => a.name === b.name && a.series === b.series &&
  a.tag.length === b.tag.length && a.tag.every((name, i) => name === b.tag[i]);

export function preview(entries: readonly Entry[], change?: Change): Plan[] {
  return entries.map((entry) => {
    const before = labelsFor(entry);
    if (!change) return { entry, before, after: before };
    const { mode, tags, series } = change;
    const tag = mode === 'remove' ? before.tag.filter((name) => !tags.includes(name))
      : mode === 'replace' ? tags : [...new Set([...before.tag, ...tags])];
    return { entry, before, after: { ...before, tag, series: series === undefined ? before.series : series },
      explicitClear: series === null ? 'series' : undefined };
  });
}

/** 预览后模型可能又有了结果。沿用预览时看到的标注，只核对文件、来源和人工草稿的变化。 */
function matchesPreview(entry: Entry, row: Plan) {
  const original = labelsFor({ ...entry, model: row.entry.model, suggestion: row.entry.suggestion });
  return entry.name === row.entry.name && equal(original, row.before);
}

async function pending() {
  await readInbox();
  const entries = entriesIn('waiting');
  waiting.set(entries.length);
  return new Map(entries.map((entry) => [entry.digest, entry]));
}

/** 以点开铅笔时的草稿为基准，避免用过期的编辑框覆盖其他窗口的改动。 */
export function renamePlan(entry: Entry, before: Labels, text: string): Plan {
  const name = text.trim() || null;
  return { entry, before, after: { ...before, name }, explicitClear: name ? undefined : 'name' };
}

export async function savePlan(plan: readonly Plan[]) {
  const queue = await pending();
  const failed = new Set<string>();
  const current: Entry[] = [];
  const saved: (Plan & { draft: Draft | null })[] = [];
  for (const row of plan) {
    const entry = queue.get(row.entry.digest);
    if (!entry) continue;
    current.push(entry);
    const { digest } = entry;
    if (!matchesPreview(entry, row)) {
      failed.add(digest);
      continue;
    }
    const draft = readStoredDraft(digest);
    if (equal(row.before, row.after) && (!row.explicitClear || draft?.[row.explicitClear] === null)) continue;
    if (replaceDraft(digest, row.after)) saved.push({ ...row, draft });
    else failed.add(digest);
  }
  const undo = async () => {
    const queue = await pending();
    let undone = 0;
    for (const { entry: { digest }, after, draft } of saved) {
      const entry = queue.get(digest);
      if (!entry || !equal(labelsFor(entry), after)) continue;
      if (replaceDraft(digest, draft)) undone++;
    }
    return undone;
  };
  return { changed: saved.length, failed, current, skipped: plan.length - current.length, undo };
}

export function applyLabels(entries: readonly Entry[], tags: readonly string[], series?: string | null) {
  return savePlan(preview(entries, { mode: 'add', tags, series }));
}

// 只处理预览仍匹配的待审图片。逐张完成，部分失败不会回滚已成功的收录。
export async function decidePlan(plan: readonly Plan[], reason: string | null) {
  const queue = await pending();
  const left = new Set(plan.map(({ entry }) => entry.digest));
  const accepted = new Map<number, Plan>();
  const rejected: { digest: string; token: string }[] = [];
  let takenDown = 0;
  let problem = '';
  try {
    await doEach(plan, reason ? '正在退回' : '正在通过', async (row) => {
      const { digest } = row.entry;
      const entry = queue.get(digest);
      if (!entry || !matchesPreview(entry, row)) {
        problem ||= '部分图片或草稿已改变';
        return;
      }
      if (!reason && (entry.similar !== row.entry.similar || entry.twin !== row.entry.twin ||
        Boolean(entry.indexing) !== Boolean(row.entry.indexing))) {
        problem ||= '重复提示已变化，请重新预览';
        return;
      }
      try {
        if (reason) {
          const result = await api.rejectWaiting(entry, reason);
          rejected.push({ digest, token: result.undo_token });
        } else {
          const result = await api.accept(entry, row.before, 'bulk');
          if (result.status !== 'imported') throw new Error('未收录');
          accepted.set(result.id, row);
          if (equal(labelsFor(entry), row.before)) dropDraft(digest);
        }
        left.delete(digest);
      } catch (error) {
        if (error instanceof NoConnection) throw error;
        problem ||= (error as Error).message;
      }
    });
  } catch (error) {
    problem = (error as Error).message;
  }
  const undo = async () => {
    if (reason) {
      let done = 0;
      await doEach(rejected, '重新审核', async ({ digest, token }) => {
        try { await api.undoRejection(digest, reason, token); done++; }
        catch (error) { if (error instanceof NoConnection) throw error; }
      });
      return done;
    }
    // 与单张审核一致，撤销通过即下架。只下架本轮收录且没有被替换或编辑的图片。
    const rows = (await api.pictures()).filter((item) => {
      const row = accepted.get(item.id);
      return row && !item.deleted && row.entry.digest === item.digest && equal(row.before, item);
    });
    const limit = 5000; // /batch 单次请求上限
    for (let start = 0; start < rows.length; start += limit) {
      const chunk = rows.slice(start, start + limit);
      await api.takeDown(chunk);
      for (const item of chunk) accepted.delete(item.id);
      takenDown += chunk.length;
    }
    return takenDown;
  };
  return { left, problem, changed: accepted.size + rejected.length, undo };
}

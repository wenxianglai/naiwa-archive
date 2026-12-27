import type { Entry } from '../../data/api';
import { replaceDraft } from '../../data/drafts';
import { entriesIn, readInbox } from './desk';
import { labelsFor } from './opinion';

/** 选图后其他窗口可能已通过、退回或移走图片。核对队列后再读草稿追加。 */
export async function applyLabels(entries: readonly Entry[], tags: readonly string[], series?: string | null) {
  const selected = new Set(entries.map(({ digest }) => digest));
  await readInbox();
  const current = entriesIn('waiting').filter(({ digest }) => selected.has(digest));
  const failed = new Set<string>();
  let changed = 0;
  for (const entry of current) {
    const before = labelsFor(entry);
    const merged = [...new Set([...before.tag, ...tags])];
    const next = series || before.series;
    if (merged.length === before.tag.length && next === before.series) continue;
    if (replaceDraft(entry.digest, { name: before.name, tag: merged, series: next })) changed++;
    else failed.add(entry.digest);
  }
  return { changed, failed, current, skipped: selected.size - current.length };
}

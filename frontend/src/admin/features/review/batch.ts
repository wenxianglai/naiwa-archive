import type { Entry } from '../../data/api';
import { replaceDraft } from '../../data/drafts';
import { labelsFor } from './opinion';

/** 只写待审草稿。每次都重新读，让下一轮追加到上一轮（或另一窗口）刚保存的标签后面。 */
export function applyLabels(entries: readonly Entry[], tags: readonly string[], series?: string | null) {
  const failed = new Set<string>();
  let changed = 0;
  for (const entry of entries) {
    if (entry.state !== 'waiting') continue;
    const before = labelsFor(entry);
    const merged = [...new Set([...before.tag, ...tags])];
    const next = series || before.series;
    if (merged.length === before.tag.length && next === before.series) continue;
    if (replaceDraft(entry.digest, { name: before.name, tag: merged, series: next })) changed++;
    else failed.add(entry.digest);
  }
  return { changed, failed };
}

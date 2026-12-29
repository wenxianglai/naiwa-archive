// Bun CLI only. Exercise the actual Local Admin importer in a fresh process.
// Nothing from the backup is executed or persisted to the browser.
import { isDeepStrictEqual } from 'node:util'

const data = new Map()
const keys = []
Object.defineProperty(globalThis, 'localStorage', { value: {
  get length() { return keys.length },
  key: i => keys[i] ?? null,
  getItem: k => data.get(k) ?? null,
  setItem(k, v) {
    if (!data.has(k)) keys.push(k)
    data.set(k, v)
  },
} })
globalThis.window = new EventTarget()
const { readDraftFile, previewDrafts, applyDrafts, collectDrafts } =
  await import('./src/admin/data/draftTransfer.ts')
const states = await Bun.stdin.json()
const entries = Object.entries(states).map(([digest, state]) => ({ digest, state, name: digest }))
const records = await readDraftFile(Bun.file(process.argv[2]))
const preview = previewDrafts(records, entries, new Set())
const result = applyDrafts(preview.additions, entries, new Set())
const exported = collectDrafts(entries)
if (preview.invalid.length || result.failed.length || exported.invalid.length ||
    !isDeepStrictEqual(exported.records, preview.additions.map(row => row.incoming)) ||
    result.saved + preview.missing.length + preview.decided.length !== records.length) {
  throw Error('草稿导入或回读不一致')
}
console.log(JSON.stringify({ restored: result.saved, missing: preview.missing.length, decided: preview.decided.length }))

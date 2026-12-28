import { useRef, useState } from 'react';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { api, imageOf, type Kind, type MergePreview } from '../../data/api';
import { count, nameOf } from '../../format';
import type { Category } from './useCategories';

interface Props {
  kind: Kind;
  category: Category;
  categories: readonly Category[];
  close: () => void;
  done: (target: string, message: string, undo: () => Promise<void>) => Promise<void>;
}

export function CategoryDialog({ kind, category, categories, close, done }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [target, setTarget] = useState('');
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [partial, setPartial] = useState(false);
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const word = kind === 'tag' ? '标签' : '合集';
  const source = category.name;
  const chosen = category.shown.filter(({ id }) => selected.has(id));
  const change = { kind, source, target };
  const hidden = preview?.items.filter((row) => row.deleted || row.merged).length ?? 0;

  async function inspect() {
    setBusy(true);
    try { setPreview(await api.previewCategory(change)); }
    finally { setBusy(false); }
  }

  async function submit() {
    if (!preview || !target) return;
    setBusy(true);
    try {
      if (partial) {
        const moved = chosen.map((picture) => ({ ...picture, series: target }));
        await api.changeLabels(chosen, { add: [], remove: [], series: target });
        dialog.current?.close();
        await done(target, `已移动 ${count(chosen.length)} 张，保留原合集`, async () => { await api.giveLabels(moved, chosen); });
      } else {
        const result = await api.mergeCategory(change, preview.revision);
        dialog.current?.close();
        await done(target, `已将「${source}」并入「${target}」`, async () => { await api.undoCategory(result.token); });
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog ref={dialog} className="dialog category-transfer" aria-label={`整理${word}`} onClosed={close}>
      <div className="dialog-head"><h2>整理{word} · {source}</h2><CloseButton /></div>
      <div className="dialog-body">
        <fieldset disabled={busy}>
          {kind === 'series' && (
            <div className="tabs">
              <button type="button" aria-pressed={!partial} onClick={() => { setPartial(false); setPreview(null); }}>合并整个合集</button>
              <button type="button" aria-pressed={partial} onClick={() => { setPartial(true); setPreview(null); }}>移动部分图片</button>
            </div>
          )}
          <label>目标{word}
            <select value={target} onChange={(e) => { setTarget(e.target.value); setPreview(null); }}>
              <option value="">选择已有{word}</option>
              {categories.filter(({ name }) => name !== source).map(({ name }) => <option key={name}>{name}</option>)}
            </select>
          </label>
          {partial && !preview && (
            <button type="button" className="text-button"
              onClick={() => setSelected(new Set(selected.size === category.shown.length ? [] : category.shown.map((p) => p.id)))}>
              {selected.size === category.shown.length ? '清空选择' : '全选在架图片'}
            </button>
          )}
          {partial ? (
            <>
              <p className="muted">已选 {count(chosen.length)} 张，移动后保留「{source}」。仅列出在架图片。</p>
              <div className="batch-preview">
                {(preview ? chosen : category.shown).map((p) => (
                  <label key={p.id}>
                    <img loading="lazy" src={imageOf(p.id, 320, p.digest)} alt="" />
                    {!preview && <input type="checkbox" checked={selected.has(p.id)} onChange={() => {
                      const next = new Set(selected);
                      if (!next.delete(p.id)) next.add(p.id);
                      setSelected(next);
                    }} />}
                    {nameOf(p)}
                  </label>
                ))}
              </div>
            </>
          ) : preview ? (
            <>
              <p>将移除原{word}「{source}」，共影响 {count(preview.items.length)} 张，含 {count(hidden)} 张下架或已合并的图片。
                {kind === 'tag' && `其中 ${count(preview.overlap)} 张已含目标标签，将自动去重。`}
              </p>
              <p className="muted">仅更新图库，不改待审草稿。保留目标封面。后台重启或下一次合并后无法撤销。</p>
              <div className="batch-preview">
                {preview.items.map((item) => (
                  <div key={item.id}>
                    {!item.merged && <img loading="lazy" src={imageOf(item.id, 320)} alt="" />}
                    <small>#{item.id} {item.name} {item.deleted ? '已下架' : item.merged ? '已合并' : ''}</small>
                  </div>
                ))}
              </div>
            </>
          ) : <p className="muted">将所有使用「{source}」的图片归到目标{word}，包括已下架图片。请先预览影响范围。</p>}
        </fieldset>
      </div>
      <div className="dialog-foot button-pair">
        {preview && <button type="button" disabled={busy} className="button button-quiet" onClick={() => setPreview(null)}>返回修改</button>}
        {preview ? <PressButton className="button" disabled={busy} onPress={submit}>确认{partial ? '移动' : '合并'}</PressButton> :
          <PressButton className="button" disabled={!target || busy || (partial && !chosen.length)} onPress={inspect}>
            预览{partial ? '移动' : '合并'}
          </PressButton>}
      </div>
    </Dialog>
  );
}

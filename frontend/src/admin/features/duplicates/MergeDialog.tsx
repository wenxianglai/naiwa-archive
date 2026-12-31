import { useRef, useState } from 'react';
import { Bone, LoadingStatus } from '../../../components/Skeleton';
import { Dialog, CloseButton } from '../../components/Dialog';
import { Group, LabelEditor, Pick } from '../../components/LabelEditor';
import { PageData } from '../../components/PageData';
import { PressButton } from '../../components/PressButton';
import { api, type Names } from '../../data/api';
import {
  duplicates, type Field, type MergePreview, type Options, type Resolution, type Selection, type Snapshot,
  type UndoPreview, type Write,
} from '../../data/duplicates';
import { codeOf, count, nameOf } from '../../format';
import { formOf, labelsIn, type LabelForm } from '../../labels';
import { Compare } from './Review';

interface MergeProps {
  pair: Selection;
  keep?: number;
  close: () => void;
  done: (id: number) => void;
}

function operation(preview: MergePreview | UndoPreview): Write {
  // 同一次预览重试时保留相同的 operation_id。
  return { revision: preview.revision, operation_id: crypto.randomUUID() };
}

function Summary({ picture }: { picture: Snapshot }) {
  return (
    <div className="merge-summary">
      <h3 className="title-small">{nameOf(picture)} · {count(picture.likes)} 赞</h3>
      <p className="muted number">{codeOf(picture.id)} · {picture.media.width}×{picture.media.height}</p>
      <p>{picture.series ?? '没有合集'} · {picture.tag.join('、') || '没有标签'}</p>
    </div>
  );
}

function MergeSkeleton({ undo = false }: { undo?: boolean }) {
  return (
    <>
      <LoadingStatus>{undo ? '正在读取撤销预览…' : '正在读取合并选项…'}</LoadingStatus>
      <div className="skeleton merge-review" aria-hidden="true">
        {undo ? (
          <>
            <Bone width="85%" />
            <div className="undo-split">
              {[0, 1].map((i) => (
                <div className="merge-summary" key={i}>
                  <Bone width="66%" height={16} /><Bone width="90%" /><Bone width="48%" />
                </div>
              ))}
            </div>
            <Bone width="55%" />
          </>
        ) : (
          <>
            {[108, 164].map((width) => (
              <div className="sk-pair-text" key={width}>
                <Bone width={64} />
                <div className="picks"><Bone width={width} height={36} /><Bone width={width} height={36} /></div>
              </div>
            ))}
            <Bone width={40} /><Bone height={48} radius={14} />
            <Bone width={52} />
            <div className="picks">
              {[66, 94, 74, 108, 56, 86].map((w) => <Bone key={w} width={w} height={36} />)}
            </div>
          </>
        )}
        <div className="dialog-foot"><Bone height={48} /></div>
      </div>
    </>
  );
}

export function MergeDialog({ pair, keep, close, done }: MergeProps) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <Dialog ref={ref} className="dialog merge-dialog" aria-label="合并图片" onClosed={close}>
      <div className="dialog-head"><h2>合并图片</h2><CloseButton /></div>
      <div className="dialog-body">
        <Compare pair={pair} />
        <PageData read={() => Promise.all([duplicates.preview(pair, {}), api.names()])} skeleton={<MergeSkeleton />}>
          {([preview, names]) => <Choices pair={pair} keep={keep} initial={preview} names={names} done={done} />}
        </PageData>
      </div>
    </Dialog>
  );
}

interface ChoiceProps extends Omit<MergeProps, 'close'> {
  initial: MergePreview;
  names: Names;
}

function formFor({ target, source }: MergePreview, targetId: number): LabelForm {
  const [a, b] = target.id === targetId ? [target, source] : [source, target];
  const form = formOf({ name: a.name || b.name, tag: [...new Set([...a.tag, ...b.tag])], series: a.series || b.series });
  if (a.series && b.series && a.series !== b.series) return { ...form, series: { chosen: undefined, text: '' } };
  return form;
}

// 已打开的窗口里可能还显示着上次编辑的图片或标签。
function matches(pair: Selection, preview: MergePreview) {
  return [pair.a, pair.b].every((pic) => {
    const current = preview.target.id === pic.id ? preview.target : preview.source;
    return current.id === pic.id && current.media.sha256 === pic.digest && current.name === pic.name
      && current.series === pic.series && JSON.stringify(current.tag) === JSON.stringify(pic.tag);
  });
}

function Choices({ pair, keep, initial, names, done }: ChoiceProps) {
  const [target, setTarget] = useState(initial.target_locked ? initial.target.id : keep ?? initial.target.id);
  const [media, setMedia] = useState(keep ?? initial.media_id);
  const [edited, setEdited] = useState<LabelForm | null>(null);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState<{ preview: MergePreview; options: Options; write: Write } | null>(null);
  const form = edited ?? formFor(initial, target);
  const missingSeries = form.series.chosen === undefined && !form.series.text.trim();

  if (!matches(pair, initial)) return <p className="problem">图片或标签有变动，请关闭窗口并刷新查重页。</p>;

  async function previewMerge() {
    const options = { target_id: target, media_id: media, metadata: labelsIn(form) };
    setBusy(true);
    try {
      const preview = await duplicates.preview(pair, options);
      if (!matches(pair, preview)) throw new Error('图片或标签有变动，请关闭窗口并刷新查重页');
      if (!preview.can_merge) throw new Error('请先处理合集冲突');
      setReady({ preview, options, write: operation(preview) });
    } finally {
      setBusy(false);
    }
  }

  if (ready) {
    const { preview, options, write } = ready;
    return (
      <section className="merge-review">
        <h3 className="title-small">合并预览</h3>
        <Summary picture={preview.after} />
        <p>使用 {codeOf(preview.media_id)} 的原图。{codeOf(preview.source.id)} 的旧链接将跳到主图，两份原文件都会保留。</p>
        <p>重叠账号 {count(preview.overlap)} 个。去重后有 {count(preview.registered)} 个账号点赞，另有 {count(preview.after.legacy_likes)} 个历史赞。</p>
        <div className="dialog-foot button-pair">
          <button className="button button-quiet" disabled={busy} onClick={() => setReady(null)}>返回修改</button>
          <PressButton className="button" onPress={async () => {
            setBusy(true);
            try {
              done((await duplicates.commit(pair, options, write)).id);
            } finally {
              setBusy(false);
            }
          }}>确认合并</PressButton>
        </div>
      </section>
    );
  }

  return (
    <>
      <fieldset className="merge-settings" disabled={busy}>
        <Group label="保留编号">
          {initial.target_locked ? (
            <p>{codeOf(target)} 已合并过其他图片，需保留此编号。</p>
          ) : (
            <div className="picks">{[pair.a, pair.b].map((pic) => (
              <Pick key={pic.id} isChosen={target === pic.id} onClick={() => setTarget(pic.id)}>{codeOf(pic.id)}</Pick>
            ))}</div>
          )}
        </Group>
        <Group label="使用原图">
          <div className="picks">{[pair.a, pair.b].map((pic) => (
            <Pick key={pic.id} isChosen={media === pic.id} onClick={() => setMedia(pic.id)}>{codeOf(pic.id)} · {pic.width}×{pic.height}</Pick>
          ))}</div>
        </Group>
        {missingSeries && (
          <div className="picks">
            <p className="problem">两张图片的合集不同，请选择下方的合集。</p>
            <button className="text-button" onClick={() => setEdited({ ...form, series: { chosen: null, text: '' } })}>不放进合集</button>
          </div>
        )}
        <LabelEditor form={form} names={names} onChange={setEdited} />
      </fieldset>
      <div className="dialog-foot">
        <PressButton className="button" disabled={missingSeries} onPress={previewMerge}>预览合并</PressButton>
      </div>
    </>
  );
}

const fieldNames = { name: '名称', series: '合集', tag: '标签', media: '原图' };

function describe(pic: Snapshot, key: Field) {
  if (key === 'tag') return pic.tag.join('、') || '无';
  if (key === 'media') return pic.media.width + '×' + pic.media.height + ' · ' + pic.media.sha256.slice(0, 8);
  return pic[key] || '无';
}

interface UndoProps {
  id: number;
  close: () => void;
  done: () => void;
}

export function UndoDialog({ id, close, done }: UndoProps) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <Dialog ref={ref} className="dialog merge-dialog" aria-label="撤销合并" onClosed={close}>
      <div className="dialog-head"><h2>撤销合并</h2><CloseButton /></div>
      <div className="dialog-body">
        <PageData read={() => duplicates.previewUndo(id, {})} skeleton={<MergeSkeleton undo />}>
          {(initial) => <UndoChoices initial={initial} id={id} done={done} />}
        </PageData>
      </div>
    </Dialog>
  );
}

function UndoChoices({ id, initial, done }: Omit<UndoProps, 'close'> & { initial: UndoPreview }) {
  const [resolve, setResolve] = useState<Resolution>({});
  const [ready, setReady] = useState(() => initial.can_undo ? { preview: initial, write: operation(initial) } : null);
  const [busy, setBusy] = useState(false);

  if (!ready) return (
    <>
      <p>合并后主图有变化。请逐项选择撤销后要用的内容。</p>
      <fieldset className="merge-settings" disabled={busy}>
        {initial.conflicts.map((key) => (
          <Group key={key} label={fieldNames[key]}>
            <div className="picks">
              <Pick isChosen={resolve[key] === 'current'} onClick={() => setResolve({ ...resolve, [key]: 'current' })}>
                保留当前 · {describe(initial.current, key)}
              </Pick>
              <Pick isChosen={resolve[key] === 'before'} onClick={() => setResolve({ ...resolve, [key]: 'before' })}>
                恢复原来 · {describe(initial.target, key)}
              </Pick>
            </div>
          </Group>
        ))}
      </fieldset>
      <div className="dialog-foot">
        <PressButton className="button" disabled={initial.conflicts.some((key) => !resolve[key])} onPress={async () => {
          setBusy(true);
          try {
            const preview = await duplicates.previewUndo(id, resolve);
            if (!preview.can_undo) throw new Error('主图又有变化，请关闭后重新预览');
            setReady({ preview, write: operation(preview) });
          } finally {
            setBusy(false);
          }
        }}>更新预览</PressButton>
      </div>
    </>
  );

  const { preview, write } = ready;
  return (
    <section className="merge-review">
      <p>撤销后，两张图片将分别展示。合并后取消的赞不会恢复，新增的赞保留在主图。</p>
      <div className="undo-split">
        <Summary picture={preview.target} />
        <Summary picture={preview.source} />
      </div>
      <div className="dialog-foot button-pair">
        {initial.conflicts.length ? <button className="button button-quiet" disabled={busy} onClick={() => setReady(null)}>返回修改</button>
          : <button className="button button-quiet" disabled={busy} data-close>取消</button>}
        <PressButton className="button" onPress={async () => {
          setBusy(true);
          try {
            await duplicates.undo(id, resolve, write);
            done();
          } finally {
            setBusy(false);
          }
        }}>确认撤销</PressButton>
      </div>
    </section>
  );
}

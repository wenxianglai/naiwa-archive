import type { Ref } from 'react';
import { useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { LoadingStatus } from '../../../components/Skeleton';
import { SeriesPicker, TagPicker } from '../../components/LabelEditor';
import { PressButton } from '../../components/PressButton';
import { ReadyImage } from '../../components/ReadyImage';
import { canRestore } from '../../data/status';
import { RestoreButton } from '../../components/RestoreButton';
import type { Picture } from '../../data/api';
import { api, imageOf, labelsOf } from '../../data/api';
import { chooseFiles } from '../../data/files';
import { names, readLibrary } from '../../data/library';
import { codeOf, count, dateOf, mention, nameOf, weightOf } from '../../format';
import { useKeys } from '../../hooks';
import type { LabelForm } from '../../labels';
import { formOf, labelsIn, LONGEST_NAME, seriesIn, tagsIn } from '../../labels';
import { attempt, say } from '../../messages';
import { ContributorDialog } from './ContributorDialog';

export interface EditorHandle {
  canLeave: () => boolean;
}

interface PictureEditorProps {
  readonly ref: Ref<EditorHandle>;
  readonly picture: Picture;
  readonly ids: readonly number[];
  readonly onShow: (id: number) => void;
  readonly onClosed: () => void;
}

function largeImage(picture: Picture): HTMLImageElement {
  const image = new Image();
  image.src = imageOf(picture.id, 640, picture.digest);
  image.alt = nameOf(picture);
  return image;
}

function PicturePreview({ image, picture }: { image: HTMLImageElement; picture: Picture }) {
  const href = imageOf(picture.id, 'original', picture.digest);
  const [finished, setFinished] = useState<HTMLImageElement>();
  useEffect(() => {
    const finish = () => setFinished(image);
    if (image.complete) return finish();
    image.addEventListener('load', finish);
    image.addEventListener('error', finish);
    return () => {
      image.removeEventListener('load', finish);
      image.removeEventListener('error', finish);
    };
  }, [image]);
  if (!image.complete && finished !== image) {
    return (
      <>
        <LoadingStatus>正在读取图片…</LoadingStatus>
        <a className="shot" href={href} target="_blank" rel="noreferrer" aria-label="看原图">
          <span className="sk skeleton" aria-hidden="true" />
        </a>
      </>
    );
  }
  return <ReadyImage className="shot" image={image} href={href} />;
}

export function PictureEditor({ ref, picture, ids, onShow, onClosed }: PictureEditorProps) {
  const editor = useRef<HTMLElement>(null);
  const saveRef = useRef<HTMLButtonElement>(null);
  const [saving, setSaving] = useState(false);
  const image = useMemo(() => largeImage(picture), [picture.id, picture.digest, picture.name]);
  const [editingCredit, setEditingCredit] = useState(false);
  const allNames = names.use();
  const restoreEnabled = canRestore.use();
  // 修改期间保留编辑前的标签，服务器能发现别处的修改。更换原图时沿用新的摘要。
  const [draft, setDraft] = useState<{ before: Picture; form: LabelForm } | null>(null);
  const form = draft?.form ?? formOf(picture);
  const old = draft ? { ...draft.before, digest: picture.digest } : picture;
  const changed = JSON.stringify(labelsIn(form)) !== JSON.stringify(labelsOf(old));
  function canLeave() {
    if (saving) return false;
    if (!changed) return true;
    if (!window.confirm('放弃这张图片尚未保存的修改？')) return false;
    setDraft(null);
    return true;
  }
  useImperativeHandle(ref, () => ({ canLeave }));

  useEffect(() => {
    if (!changed && !saving) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    function leave(event: Event) {
      if (event instanceof MouseEvent && (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)) return;
      if (!(event.target instanceof Element) || !event.target.closest('.header a, .nav-search')) return;
      if (event.type === 'click' && !event.target.closest('a')) return;
      if (!canLeave()) {
        event.preventDefault();
        event.stopPropagation();
      }
    }
    window.addEventListener('beforeunload', warn);
    document.addEventListener('click', leave, true);
    document.addEventListener('submit', leave, true);
    return () => {
      window.removeEventListener('beforeunload', warn);
      document.removeEventListener('click', leave, true);
      document.removeEventListener('submit', leave, true);
    };
  }, [changed, saving]);

  function edit(next: LabelForm) {
    setDraft({ before: old, form: next });
  }

  async function write(action: () => Promise<void>) {
    if (saving) return;
    setSaving(true);
    try {
      await action();
    } finally {
      setSaving(false);
    }
  }

  async function save() {
    const saved = await api.saveLabels(old, labelsIn(form));
    await readLibrary();
    setDraft(null);
    say(`${mention(saved)}已保存`, async () => {
      await api.saveLabels(saved, labelsOf(old));
      await readLibrary();
    });
  }

  async function move(step: 1 | -1) {
    const index = ids.indexOf(picture.id);
    const next = ids[index + step];
    if (index < 0 || !next || saving) return;
    if (changed) await save();
    if (editor.current) onShow(next);
  }

  useKeys((event) => {
    if (event.defaultPrevented || document.querySelector('dialog[open]')) return;
    if (event.key.toLowerCase() === 's' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      saveRef.current?.click();
      return;
    }
    if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
    if (event.key === 'Escape') return onClosed();
    const target = event.target as HTMLElement;
    if (target.closest('input, select, textarea, [aria-haspopup], [role="tablist"]')) return;
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    attempt(() => write(() => move(event.key === 'ArrowLeft' ? -1 : 1)));
  });

  async function flip() {
    const now = changed ? await api.saveLabels(old, labelsIn(form)) : old;
    if (changed) setDraft({ before: now, form: formOf(now) });
    const [act, actBack] = now.deleted ? [api.putUp, api.takeDown] : [api.takeDown, api.putUp];
    await act([now]);
    await readLibrary();
    setDraft(null);
    say(`${mention(now)}已${now.deleted ? '上架' : '下架'}`, () => actBack([now]).then(readLibrary));
  }

  async function replace() {
    const {
      files: [file],
    } = await chooseFiles({ many: false });
    if (file && window.confirm(`已核对「${file.name}」的内容和水印？确认后将替换当前图片并立即公开。`)) {
      await replaceWith(file);
    }
  }
  async function replaceWith(file: Blob, restored?: string) {
    const oldFile = await api.original(picture).catch(() => null); // 原图可能已经丢了，换一张正好补上，只是没有“撤销”
    const replaced = await api.replaceOriginal(picture, file, restored);
    await readLibrary();
    say(
      `${mention(picture)}换了图片`,
      oldFile ? async () => { await api.replaceOriginal(replaced, oldFile); await readLibrary(); } : undefined,
    );
  }

  return (
    <aside className="edit-layout" inert={saving} aria-label="编辑图片" ref={editor} tabIndex={-1}>
      <div className="edit-picture">
        <PicturePreview image={image} picture={picture} />
        {!picture.deleted && (
          <div className="picture-actions">
            <PressButton className="text-button" onPress={replace}>
              替换图片
            </PressButton>
            {restoreEnabled && (
              <RestoreButton
                key={picture.digest}
                source={picture}
                onApply={async (restored) => replaceWith(await api.restored(picture, restored), restored)}
              />
            )}
          </div>
        )}
      </div>
      <div className="edit-side">
        <div className="editor-meta">
          <span>{codeOf(picture.id)}</span>
          <span>{picture.deleted ? '已下架' : '展示中'}</span>
          <button type="button" className="text-button" onClick={onClosed}>收起</button>
        </div>
        <fieldset className="label-editor" disabled={picture.deleted}>
          <label className="field">
            <span className="label">名称</span>
            <input id="picture-name" className="input" type="text" autoComplete="off"
              maxLength={LONGEST_NAME} value={form.name} placeholder="给它起个名字"
              onChange={(event) => edit({ ...form, name: event.target.value })} />
          </label>
          <details>
            <summary>合集　{seriesIn(form.series) || '没有合集'}</summary>
            <SeriesPicker names={allNames} choice={form.series} onChange={(series) => edit({ ...form, series })} />
          </details>
          <details>
            <summary>标签　{tagsIn(form.tags).join('、') || '还没有标签'}</summary>
            <TagPicker names={allNames} choice={form.tags} onChange={(tags) => edit({ ...form, tags })} />
          </details>
        </fieldset>
        {picture.deleted && <p className="muted">先把图片上架，才能修改名称、合集和标签。</p>}
        <div className="picture-credit">
          <span>{picture.contributor_id ? `投稿人 · ${picture.contributor_name ?? ''} #${picture.contributor_id}` : '尚未指定投稿人'}</span>
          {!picture.deleted && (
            <button className="text-button" type="button" onClick={() => setEditingCredit(true)}>
              设置投稿人
            </button>
          )}
        </div>
        <dl className="facts">
          <dt>收录时间</dt>
          <dd>{dateOf(picture.created_at)}</dd>
          <dt>点赞</dt>
          <dd>{count(picture.likes)}</dd>
          <dt>尺寸</dt>
          <dd>
            {picture.width}×{picture.height}
          </dd>
          <dt>大小</dt>
          <dd>{weightOf(picture.bytes)}</dd>
        </dl>
        <div className="button-pair">
          <PressButton className="button button-quiet" onPress={() => write(flip)}>
            {picture.deleted ? '上架' : '下架'}
          </PressButton>
          {!picture.deleted && (
            <PressButton className="button button-save" ref={saveRef} onPress={() => write(save)}>
              保存
            </PressButton>
          )}
        </div>
      </div>
      {editingCredit && <ContributorDialog selected={[picture]} onClosed={() => setEditingCredit(false)} />}
    </aside>
  );
}

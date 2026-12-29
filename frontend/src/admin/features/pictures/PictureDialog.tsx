// 图片页的编辑弹窗：改一张图片的名称、合集和标签，换到下一张，替换图片，下架或上架。
import { useEffect, useRef, useState } from 'react';
import { LoadingStatus } from '../../../components/Skeleton';
import { createStore } from '../../../data/store';
import { CloseButton, Dialog } from '../../components/Dialog';
import { LabelEditor } from '../../components/LabelEditor';
import { PressButton } from '../../components/PressButton';
import { ReadyImage } from '../../components/ReadyImage';
import { RestoreButton } from '../../components/RestoreButton';
import type { Picture } from '../../data/api';
import { api, imageOf, labelsOf } from '../../data/api';
import { chooseFiles } from '../../data/files';
import { names, pictures, pictureWith, readLibrary } from '../../data/library';
import { codeOf, count, dateOf, mention, nameOf, weightOf } from '../../format';
import { useArrowKeys, useKeys } from '../../hooks';
import type { LabelField } from '../../labels';
import { focusedField, formOf, labelsIn } from '../../labels';
import { attempt, say } from '../../messages';
import { ContributorDialog } from './ContributorDialog';

interface PictureDialogProps {
  readonly first: Picture;
  /** 表格现在的顺序，方向键照着它走，改了图片以后表格变了也一样 */
  readonly ids: readonly number[];
  readonly onShow: (id: number) => void;
  /** 关上了，id 是最后看的那一张 */
  readonly onClosed: (id: number) => void;
}

function largeImage(picture: Picture): HTMLImageElement {
  const image = new Image();
  image.src = imageOf(picture.id, 640, picture.digest);
  image.alt = nameOf(picture);
  return image;
}

/** 读好了再换上去。不然慢的时候，画面上还是上一张，写的就会存到别的图片上 */
async function loadImage(picture: Picture): Promise<HTMLImageElement> {
  const image = largeImage(picture);
  await image.decode().catch(() => {}); // 坏了的图片也要能打开
  return image;
}

const isSame = (one: object, other: object) => JSON.stringify(one) === JSON.stringify(other);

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

export function PictureDialog({ first, ids, onShow, onClosed }: PictureDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const saveRef = useRef<HTMLButtonElement>(null);
  const isMovingRef = useRef(false);
  // 画面上的图片和写着的名称、合集、标签。存和读都要等一会儿，等完以后要用最新的，所以放在 createStore 里。
  // picture 是打开时的样子，存的时候告诉后台。所以别的窗口先改了，后台就会拒绝，不会悄悄盖掉它
  const [shown] = useState(() =>
    createStore({
      picture: first,
      image: largeImage(first),
      form: formOf(first),
      number: 1,
      wasWriting: null as LabelField | null,
    }),
  );
  const { picture, image, form, number, wasWriting } = shown.use();
  const [editingCredit, setEditingCredit] = useState(false);
  // 归属单独保存和撤销，不重置正在编辑的名称和标签。
  const current = pictures.use().find((p) => p.id === picture.id && p.digest === picture.digest) ?? picture;
  const allNames = names.use();
  const code = codeOf(picture.id);
  const list = ids.includes(first.id) ? ids : [first.id]; // 从地址打开的，可能不在筛选里

  useEffect(() => onShow(picture.id), [picture.id]);

  function show(next: Picture, nextImage: HTMLImageElement) {
    shown.set({
      picture: next,
      image: nextImage,
      form: formOf(next),
      number: shown.get().number + 1,
      wasWriting: focusedField(),
    });
  }

  /** 存好以后做 goOn：关上弹窗，或者换到下一张 */
  async function save(goOn: () => void) {
    const { picture: old, form: written } = shown.get();
    const saved = await api.saveLabels(old, labelsIn(written));
    await readLibrary();
    goOn();
    say(`${mention(saved)}已保存`, async () => {
      await api.saveLabels(saved, labelsOf(old));
      await readLibrary();
      const now = pictureWith(old.id);
      if (now && dialogRef.current?.open && shown.get().picture.id === old.id) show(now, largeImage(now)); // 又走回来了
    });
  }

  /** 改过的先存好，再换到下一张 */
  async function move(step: 1 | -1) {
    const next = pictureWith(list[list.indexOf(shown.get().picture.id) + step] ?? 0);
    if (!next || isMovingRef.current) return;
    isMovingRef.current = true;
    try {
      const nextImage = await loadImage(next);
      const goOn = () => {
        if (dialogRef.current?.open) show(next, nextImage);
      };
      const now = shown.get();
      if (isSame(labelsIn(now.form), labelsOf(now.picture))) goOn();
      else await save(goOn);
    } finally {
      isMovingRef.current = false;
    }
  }
  useArrowKeys((step) => !editingCredit && attempt(() => move(step)));
  useKeys((event) => {
    if (event.key.toLowerCase() !== 's' || !(event.ctrlKey || event.metaKey)) return;
    event.preventDefault(); // 不要打开浏览器的“另存为”
    if (!editingCredit) saveRef.current?.click();
  });

  /** 下架或者上架，再关上弹窗。改过的也先存好 */
  async function flip() {
    const { picture: old, form: written } = shown.get();
    const isChanged = !isSame(labelsIn(written), labelsOf(old));
    const now = isChanged ? await api.saveLabels(old, labelsIn(written)) : old;
    shown.set({ ...shown.get(), picture: now }); // 存好了、下架没有做成时，还可以再按一次
    const [act, actBack] = now.deleted ? [api.putUp, api.takeDown] : [api.takeDown, api.putUp];
    await act([now]);
    await readLibrary();
    dialogRef.current?.close();
    say(`${mention(now)}已${now.deleted ? '上架' : '下架'}`, () => actBack([now]).then(readLibrary));
  }

  /** 换了原图以后，还在写的都不动 */
  async function showReplaced(replaced: Picture) {
    await readLibrary();
    const nextImage = await loadImage(replaced);
    const now = shown.get();
    if (now.picture.id !== replaced.id) return; // 已经走到别的图片了
    shown.set({ ...now, picture: { ...replaced, ...labelsOf(now.picture) }, image: nextImage });
  }
  async function replace() {
    const {
      files: [file],
    } = await chooseFiles({ many: false });
    if (file) await replaceWith(file);
  }
  async function replaceWith(file: Blob) {
    const oldFile = await api.original(picture).catch(() => null); // 原图可能已经丢了，换一张正好补上，只是没有“撤销”
    const replaced = await api.replaceOriginal(picture, file);
    await showReplaced(replaced);
    say(
      `${mention(picture)}换了图片`,
      oldFile ? async () => showReplaced(await api.replaceOriginal(replaced, oldFile)) : undefined,
    );
  }

  return (
    <Dialog
      className="dialog dialog-picture"
      aria-labelledby="picture-title"
      ref={dialogRef}
      onClosed={() => onClosed(shown.get().picture.id)}
    >
      <div className="dialog-head">
        <h2 className="number" id="picture-title">
          {code}
        </h2>
        <CloseButton />
      </div>
      <div className="dialog-body edit-layout">
        <div className="edit-picture">
          <PicturePreview image={image} picture={picture} />
          {!picture.deleted && (
            <div className="picture-actions">
              <PressButton className="text-button" onPress={replace}>
                替换图片
              </PressButton>
              <RestoreButton
                key={picture.digest}
                source={picture}
                onApply={async (restored) => replaceWith(await api.restored(picture, restored))}
              />
            </div>
          )}
        </div>
        <div className="edit-side">
          <LabelEditor
            key={number}
            names={allNames}
            form={form}
            disabled={picture.deleted}
            autoFocus={wasWriting}
            onChange={(next) => shown.set({ ...shown.get(), form: next })}
          />
          {picture.deleted && <p className="muted">先把图片上架，才能修改名称、合集和标签。</p>}
          <div className="picture-credit">
            <span>{current.contributor_id ? `投稿人 · ${current.contributor_name ?? ''} #${current.contributor_id}` : '尚未指定投稿人'}</span>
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
            <PressButton className="button button-quiet" onPress={flip}>
              {picture.deleted ? '上架' : '下架'}
            </PressButton>
            {!picture.deleted && (
              <PressButton className="button" ref={saveRef} onPress={() => save(() => dialogRef.current?.close())}>
                保存
              </PressButton>
            )}
          </div>
        </div>
      </div>
      {editingCredit && <ContributorDialog selected={[current]} onClosed={() => setEditingCredit(false)} />}
    </Dialog>
  );
}

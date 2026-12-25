// 图片页的编辑弹窗：改合集和标签，下架或上架一张图片。
import { api, imageOf } from './api.js';
import { copy } from './dom.js';
import { codeOf, count, dateOf, weightOf } from './format.js';
import { onPress, openDialog, say } from './shell.js';
import { createLabelEditor } from './labels.js';

function setHash(id) {
  const hash = id === null ? '' : `#${codeOf(id)}`;
  history.replaceState(null, '', location.pathname + location.search + hash);
}

export function openPictureDialog(picture, { names, reload }) {
  const parts = copy('picture-dialog');
  const editor = createLabelEditor(names, { tag: picture.tag, series: picture.series });
  parts.labels.append(editor.element);
  editor.element.disabled = picture.deleted;
  parts.lockedNote.hidden = !picture.deleted;

  parts.code.textContent = codeOf(picture.id);
  parts.image.src = imageOf(picture.id, 640);
  parts.image.alt = codeOf(picture.id);
  parts.date.textContent = dateOf(picture.created_at);
  parts.likes.textContent = count(picture.likes);
  parts.size.textContent = `${picture.width}×${picture.height}`;
  parts.bytes.textContent = weightOf(picture.bytes);
  parts.flip.textContent = picture.deleted ? '上架' : '下架';
  parts.save.hidden = picture.deleted;

  setHash(picture.id);
  parts.root.addEventListener('close', () => setHash(null));

  onPress(parts.flip, async () => {
    const down = !picture.deleted;
    await (down ? api.takeDown([picture]) : api.putUp([picture]));
    parts.root.close();
    await reload();
    say(`${codeOf(picture.id)} 已${down ? '下架' : '上架'}`, () =>
      (down ? api.putUp([picture]) : api.takeDown([picture])).then(reload));
  });

  onPress(parts.save, async () => {
    const labels = editor.read();
    const updated = await api.saveLabels(picture, labels);
    parts.root.close();
    await reload();
    say(`${codeOf(updated.id)} 已保存`, () =>
      api.saveLabels(updated, { tag: picture.tag, series: picture.series }).then(reload));
  });

  openDialog(parts.root);
}

/** 地址里的 #NW-000042：打开以后，这个号码所在的图片 */
export function openFromHash(pictures, context) {
  const match = /^#NW-0*(\d+)$/.exec(location.hash);
  if (!match) return;
  const picture = pictures.find((p) => p.id === Number(match[1]));
  if (picture) openPictureDialog(picture, context);
}

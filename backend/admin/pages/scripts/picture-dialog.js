// 图片页的编辑弹窗：改一张图片的合集和标签，换到下一张，替换图片，下架或上架。
import { api, imageOf } from './api.js';
import { copy } from './dom.js';
import { chooseFiles } from './files.js';
import { codeOf, count, dateOf, weightOf } from './format.js';
import { showLabelEditor } from './labels.js';
import { attempt, onArrowKeys, onPress, openDialog, say } from './shell.js';

const labelsOf = ({ tag, series }) => ({ tag, series });
const isSame = (one, other) => JSON.stringify(labelsOf(one)) === JSON.stringify(labelsOf(other));

function setHash(hash) {
  history.replaceState(null, '', location.pathname + location.search + hash);
}

function largeImage(picture) {
  const image = new Image();
  image.src = imageOf(picture.id, 640, picture.digest);
  image.alt = codeOf(picture.id);
  return image;
}

/** 读好了再换上去。不然慢的时候，画面上还是上一张，标签就会写错图片 */
async function loadImage(picture) {
  const image = largeImage(picture);
  await image.decode().catch(() => {}); // 坏了的图片也要能打开
  return image;
}

/**
 * 打开一张图片。ids 是表格现在的顺序，‹ 和 › 照着它走，改了标签以后表格变了也一样。
 * state 里总是最新的图片和名字，reload 重新读图库，关上以后用 leave(id) 告诉页面最后看的是哪一张。
 */
export function openPictureDialog(id, { ids, state, reload, leave }) {
  const list = ids.includes(id) ? ids : [id]; // 从地址打开的，可能不在筛选里
  const parts = copy('picture-dialog');
  const closing = new AbortController();
  const untilClosed = { signal: closing.signal };
  let picture;
  let editor;
  let isMoving = false;

  const find = (wanted) => state.pictures.find((other) => other.id === wanted);

  function showFile(image) {
    parts.original.replaceChildren(image);
    parts.original.href = imageOf(picture.id, 'original', picture.digest);
    parts.size.textContent = `${picture.width}×${picture.height}`;
    parts.bytes.textContent = weightOf(picture.bytes);
  }

  function show(shown, image) {
    picture = shown;
    parts.code.textContent = codeOf(picture.id);
    showFile(image);
    editor = showLabelEditor(parts.labels, state.names, labelsOf(picture));
    editor.element.disabled = picture.deleted;
    parts.lockedNote.hidden = !picture.deleted;
    parts.replace.hidden = picture.deleted;
    parts.save.hidden = picture.deleted;
    parts.flip.textContent = picture.deleted ? '上架' : '下架';
    parts.date.textContent = dateOf(picture.created_at);
    parts.likes.textContent = count(picture.likes);
    setHash(`#${codeOf(picture.id)}`);

    const at = list.indexOf(picture.id);
    parts.previous.disabled = at === 0;
    parts.next.disabled = at === list.length - 1;
    if (document.activeElement.disabled) (at === 0 ? parts.next : parts.previous).focus(); // 走到头了，刚按的按钮不能再按
  }

  /** 存好以后做 after：关上弹窗，或者换到下一张 */
  async function save(after) {
    const old = picture;
    const saved = await api.saveLabels(old, editor.read());
    await reload();
    after();
    say(`${codeOf(old.id)} 已保存`, async () => {
      await api.saveLabels(saved, labelsOf(old));
      await reload();
      const now = find(old.id);
      if (parts.root.open && picture.id === old.id) show(now, largeImage(now)); // 又走回来了
    });
  }

  async function move(step) {
    const next = find(list[list.indexOf(picture.id) + step]);
    if (!next || isMoving) return;
    isMoving = true;
    try {
      const image = await loadImage(next);
      const goOn = () => {
        if (parts.root.open) show(next, image);
      };
      if (isSame(editor.read(), picture)) goOn();
      else await save(goOn);
    } finally {
      isMoving = false;
    }
  }
  // 不用 onPress，因为连着按几下就是要走几张
  parts.previous.addEventListener('click', () => attempt(() => move(-1)));
  parts.next.addEventListener('click', () => attempt(() => move(1)));
  onArrowKeys((step) => attempt(() => move(step)), untilClosed);

  onPress(parts.save, () => save(() => parts.root.close()));
  document.addEventListener(
    'keydown',
    (event) => {
      if (event.key.toLowerCase() !== 's' || !(event.ctrlKey || event.metaKey)) return;
      event.preventDefault(); // 不要打开浏览器的“另存为”
      if (!picture.deleted) parts.save.click();
    },
    untilClosed,
  );

  onPress(parts.flip, async () => {
    const old = picture;
    const [flip, flipBack] = old.deleted ? [api.putUp, api.takeDown] : [api.takeDown, api.putUp];
    await flip([old]);
    await reload();
    parts.root.close();
    say(`${codeOf(old.id)} 已${old.deleted ? '上架' : '下架'}`, () => flipBack([old]).then(reload));
  });

  /** 换了原图以后，还在写的合集和标签都不动 */
  async function showReplaced(replaced) {
    await reload();
    const image = await loadImage(replaced);
    if (picture.id !== replaced.id) return; // 已经走到别的图片了
    picture = { ...replaced, ...labelsOf(picture) };
    showFile(image);
  }
  onPress(parts.replace, async () => {
    const old = picture;
    const { files: [file] } = await chooseFiles({ many: false });
    if (!file) return;
    const oldFile = await api.original(old).catch(() => null); // 原图可能已经丢了，换一张正好补上，只是没有“撤销”
    const replaced = await api.replaceOriginal(old, file);
    await showReplaced(replaced);
    const undo = async () => showReplaced(await api.replaceOriginal(replaced, oldFile));
    say(`${codeOf(old.id)} 换了图片`, oldFile && undo);
  });

  parts.root.addEventListener('close', () => {
    closing.abort();
    setHash('');
    leave(picture.id);
  });

  show(find(id), largeImage(find(id)));
  openDialog(parts.root);
}

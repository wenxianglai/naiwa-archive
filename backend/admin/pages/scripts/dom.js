/**
 * 复制页面里的一个 <template>。
 * 返回的对象里，root 是最外层的元素，其余是里面带 data-part 的元素，用 data-part 的值取。
 */
export function copy(id) {
  // <template> 里的东西属于另一个文档，用 cloneNode 的话，相对的图片地址会认不出来
  const root = document.importNode(document.getElementById(id).content.firstElementChild, true);
  const parts = { root };
  for (const element of root.querySelectorAll('[data-part]')) parts[element.dataset.part] = element;
  return parts;
}

const controlsOf = (row) => [row, ...row.querySelectorAll('button, input')];
const imagesOf = (row) => [...row.querySelectorAll('img')];

/**
 * 换掉 list 里的所有行，每一行有 data-id。
 * 换完以后，键盘的焦点还在原来那一行的同一个按钮上，已经读好的图片也不会闪一下。
 */
export function replaceRows(list, rows) {
  const focused = document.activeElement;
  const oldRows = new Map([...list.children].map((row) => [row.dataset.id, row]));
  let focusLater;
  for (const row of rows) {
    const old = oldRows.get(row.dataset.id);
    if (!old) continue;
    if (old.contains(focused)) focusLater = controlsOf(row)[controlsOf(old).indexOf(focused)];
    for (const image of imagesOf(row)) {
      const loaded = imagesOf(old).find(({ src }) => src === image.src);
      if (loaded) image.replaceWith(loaded);
    }
  }
  list.replaceChildren(...rows);
  focusLater?.focus({ preventScroll: true });
}

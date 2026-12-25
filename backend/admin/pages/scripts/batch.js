// 图片页的批量操作：一起改很多张图片的合集和标签，和导出 manifest.json。
import { api } from './api.js';
import { copy } from './dom.js';
import { count } from './format.js';
import { createGroup, createPick, createSeriesPicker, createTagPicker } from './labels.js';
import { onPress, openDialog, say } from './shell.js';

/** 下载一个 manifest.json，写着这些图片的合集和标签。格式和 docs/IMPORT.md 里的一样 */
export function exportLabels(pictures) {
  const table = Object.fromEntries(pictures.map(({ filename, tag, series }) => [filename, { tag, series }]));
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(table, null, 2)], { type: 'application/json' }));
  link.download = 'manifest.json';
  link.click();
  say(`${count(pictures.length)} 张图片的标注已导出到 manifest.json`);
}

/** 这些图片用到的标签，按一下就是要去掉。返回 { element, removed }，removed 是选好的 Set */
function createRemovePicker(pictures) {
  const { element, list } = createGroup('去掉标签', 'picks');
  const removed = new Set();
  const uses = new Map(); // 标签 → 有几张图片在用
  for (const name of pictures.flatMap(({ tag }) => tag)) uses.set(name, (uses.get(name) ?? 0) + 1);
  for (const [name, times] of [...uses].sort((a, b) => b[1] - a[1])) {
    const pick = createPick(name, () => {
      if (!removed.delete(name)) removed.add(name);
      pick.setAttribute('aria-pressed', removed.has(name));
    });
    const number = document.createElement('small');
    number.textContent = count(times);
    pick.append(number);
    list.append(pick);
  }
  element.hidden = uses.size === 0;
  return { element, removed };
}

/** 改选中的图片。state 里总是最新的图片和名字，finish 收起操作条，再重新读图库 */
export function openBatchDialog(selected, { state, reload, finish }) {
  const pictures = selected.filter(({ deleted }) => !deleted);
  const skipped = selected.length - pictures.length;
  const parts = copy('batch-dialog');
  const series = createSeriesPicker(state.names, undefined, [['不改', undefined], ['没有合集', null]]);
  const added = createTagPicker(state.names, [], '加上标签');
  const { element, removed } = createRemovePicker(pictures);
  parts.title.textContent = `改 ${count(pictures.length)} 张图片`;
  parts.skipped.textContent = `已下架的 ${count(skipped)} 张不会改`;
  parts.skipped.hidden = skipped === 0;
  parts.labels.append(series.element, added.element, element);
  for (const kind of ['click', 'input']) {
    parts.labels.addEventListener(kind, () => {
      parts.problem.textContent = '';
    });
  }

  onPress(parts.save, async () => {
    const change = { add: added.read(), remove: [...removed], series: series.read() }; // series 是 undefined 时不会发出去
    const both = change.add.find((name) => removed.has(name));
    if (both) {
      parts.problem.textContent = `“${both}”不能又加上又去掉`;
      return;
    }
    if (change.add.length === 0 && change.remove.length === 0 && change.series === undefined) {
      parts.problem.textContent = '还没有选要改什么';
      return;
    }
    await api.changeLabels(pictures, change);
    parts.root.close();
    await finish();
    const changed = pictures.map(({ id }) => state.pictures.find((picture) => picture.id === id));
    say(`${count(pictures.length)} 张图片已改`, async () => {
      await api.giveLabels(changed, pictures); // 每张图片原来的都不一样
      await reload();
      say(`${count(pictures.length)} 张图片已还原`);
    });
  });

  openDialog(parts.root);
}

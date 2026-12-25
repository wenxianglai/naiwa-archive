// 图片页的上传弹窗：选或拖几个文件，每个文件一行，检查重复，然后一起上架。
import { api } from './api.js';
import { copy } from './dom.js';
import { codeOf } from './format.js';
import { onPress, openDialog, say } from './shell.js';

const SPLIT_TAGS = /[,，、]+/;

export function openUploadDialog({ names, reload }) {
  const parts = copy('upload-dialog');
  const rows = []; // { file, url, digest, locked, removed, parts }

  function readyRows() {
    return rows.filter((row) => row.digest && !row.locked);
  }

  function updateSend() {
    const ready = readyRows();
    parts.send.disabled = ready.length === 0;
    parts.send.textContent = ready.length > 0 ? `上架 ${ready.length} 张` : '上架';
  }

  /** 这次没有成功，但是改了标签或合集还能再试 */
  function showProblem(row, message) {
    row.parts.problem.textContent = `${row.file.name}：${message}`;
    row.parts.problem.hidden = false;
  }

  /** 这个文件怎么改也收不了，例如馆里已经有了。只留下原因和移除的按钮 */
  function markLocked(row, message) {
    row.locked = true;
    row.parts.root.dataset.locked = true;
    row.parts.tags.hidden = true;
    row.parts.series.hidden = true;
    showProblem(row, message);
  }

  function removeRow(row) {
    row.removed = true;
    rows.splice(rows.indexOf(row), 1);
    row.parts.root.remove();
    URL.revokeObjectURL(row.url);
    updateSend();
  }

  function addRow(file) {
    const row = { file, url: URL.createObjectURL(file), digest: null, locked: false, removed: false };
    const built = copy('upload-row');
    built.image.src = row.url;
    built.image.addEventListener('error', () => {
      built.image.hidden = true; // 不是图片，或者坏了
    });
    built.series.append(new Option('没有合集', ''));
    for (const { name } of names.series) built.series.append(new Option(name, name));
    built.remove.addEventListener('click', () => removeRow(row));
    row.parts = built;
    rows.push(row);
    parts.list.append(built.root);
    updateSend();

    if (!file.type.startsWith('image/')) {
      markLocked(row, '只收 JPG 和 PNG');
      return;
    }

    api.inspect(file).then(
      (info) => {
        if (row.removed) return;
        row.digest = info.digest;
        if (info.existing) markLocked(row, `馆里已经有这张图片（${codeOf(info.existing.id)}）`);
        updateSend();
      },
      (error) => {
        if (row.removed) return;
        markLocked(row, error.message);
        updateSend();
      },
    );
  }

  function addFiles(fileList) {
    for (const file of fileList) addRow(file);
  }

  parts.input.addEventListener('change', () => {
    addFiles(parts.input.files);
    parts.input.value = '';
  });

  for (const kind of ['dragenter', 'dragover']) {
    parts.drop.addEventListener(kind, (event) => {
      event.preventDefault();
      parts.drop.dataset.over = 'true';
    });
  }
  parts.drop.addEventListener('dragleave', () => delete parts.drop.dataset.over);
  parts.drop.addEventListener('drop', (event) => {
    event.preventDefault();
    delete parts.drop.dataset.over;
    addFiles(event.dataTransfer.files);
  });

  onPress(parts.send, async () => {
    const imported = [];
    const sending = readyRows();
    for (const row of sending) {
      if (row.removed) continue;
      const tags = row.parts.tags.value.split(SPLIT_TAGS).map((name) => name.trim()).filter(Boolean);
      const series = row.parts.series.value || null;
      row.parts.remove.disabled = true; // 这一行发出去了，等它完工前不能移除
      try {
        const result = await api.add(row.file, row.digest, { tag: tags, series });
        if (result.status === 'duplicate') {
          markLocked(row, `馆里已经有这张图片（${codeOf(result.id)}）`);
        } else {
          imported.push({ id: result.id, digest: row.digest, tag: tags, series });
          removeRow(row);
        }
      } catch (error) {
        showProblem(row, error.message);
      } finally {
        if (!row.removed) row.parts.remove.disabled = false;
      }
    }
    updateSend();
    // 上架时把窗口关掉了，就看不到哪些没有收下，所以再打开它
    if (sending.some((row) => !row.removed) && !parts.root.isConnected) openDialog(parts.root);
    if (imported.length > 0) {
      await reload();
      say(`${imported.length} 张图片已上架`, () => api.takeDown(imported).then(reload));
    }
    if (rows.length === 0) parts.root.close();
  });

  parts.root.addEventListener('close', () => {
    for (const row of rows) URL.revokeObjectURL(row.url);
  });

  updateSend();
  openDialog(parts.root);
}

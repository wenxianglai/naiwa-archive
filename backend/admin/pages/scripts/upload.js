// 图片页的上传弹窗：几个文件或者整个文件夹，每个文件一行，写好合集和标签，然后一起上架。
import { api, NoConnection } from './api.js';
import { copy } from './dom.js';
import { readDraft, keepDraft, dropDraft } from './drafts.js';
import { chooseFiles, isPicture, onDrop, sortFiles } from './files.js';
import { codeOf, count } from './format.js';
import { isEnter, splitTags } from './labels.js';
import { afterMessage, attempt, dismiss, doEach, onPress, openDialog, say, tell } from './shell.js';

const NEW_SERIES = ' '; // 选了“新合集…”。合集的名字不会是一个空格
const CHECKED_TOGETHER = 4;

const textOf = (tags) => tags.join('，');

/** 一行里现在写着的合集和标签。标签没有改过就用原来的，因为 manifest.json 里的标签自己可以有逗号 */
function labelsIn({ labels, parts: { tags, series, newSeries } }) {
  const name = series.value === NEW_SERIES ? newSeries.value.trim() : series.value;
  return { tag: tags.value === textOf(labels.tag) ? labels.tag : splitTags(tags.value), series: name || null };
}

/** selection 是拖进页面的 { files, folders }，可以是空的 */
export function openUploadDialog(selection, { names, reload }) {
  const parts = copy('upload-dialog');
  const seriesNames = names.series.map(({ name }) => name);
  // 每个文件一行：{ file, labels, state, digest, isEdited, parts }。state 是 checking、ready 或 locked
  const rows = [];
  let isSending = false;

  /** 都检查完了才能上架 */
  function drawSend() {
    const checking = rows.filter(({ state }) => state === 'checking').length;
    const ready = rows.filter(({ state }) => state === 'ready').length;
    parts.send.disabled = checking > 0 || ready === 0;
    if (checking > 0) parts.send.textContent = `正在检查 ${rows.length - checking} / ${rows.length}`;
    else parts.send.textContent = ready > 0 ? `上架 ${count(ready)} 张` : '上架';
  }

  /** 这次没有成功，但是改了标签或合集还能再试。reason 是几段文字，也可以有链接 */
  function showProblem(row, ...reason) {
    row.parts.problem.replaceChildren(...reason);
    row.parts.problem.hidden = false;
  }

  /** 这个文件怎么改也收不了。只留下名字、原因和移除的按钮 */
  function lock(row, ...reason) {
    row.state = 'locked';
    row.parts.root.dataset.locked = true;
    showProblem(row, ...reason);
    drawSend();
  }

  function lockKnown(row, { id, deleted }) {
    const link = document.createElement('a');
    link.href = `pictures.html#${codeOf(id)}`;
    link.target = '_blank'; // 不要离开这个窗口，别的文件还没有上架
    link.textContent = codeOf(id);
    lock(row, '馆里已经有这张图片 ', link, deleted ? '，已下架' : '');
  }

  function removeRow(row) {
    rows.splice(rows.indexOf(row), 1);
    row.parts.root.remove();
    drawSend();
  }

  /* ---------- 加进来的文件 ---------- */

  function addSeries(name) {
    if (seriesNames.includes(name)) return;
    seriesNames.push(name);
    for (const { parts: { series } } of rows) series.add(new Option(name, name), series.length - 1); // “新合集…”总在最后
  }

  function showLabels(row, labels) {
    row.labels = labels;
    if (labels.series) addSeries(labels.series);
    row.parts.tags.value = textOf(labels.tag);
    row.parts.series.value = labels.series ?? '';
  }

  function buildRow(file) {
    const built = copy('upload-row');
    const row = { file, labels: { tag: [], series: null }, state: 'checking', digest: '', isEdited: false, parts: built };
    built.root.setAttribute('aria-label', file.name);
    built.name.textContent = file.name;
    built.name.title = file.name;
    built.image.src = URL.createObjectURL(file); // 它只指向磁盘上的文件，不占内存，所以不用 revoke
    built.image.addEventListener('error', () => {
      built.image.hidden = true; // 不是图片，或者坏了
    });
    // 每改一下就存成草稿，关掉窗口再选这个文件时还在
    built.root.addEventListener('input', () => {
      row.isEdited = true;
      if (row.digest) keepDraft(row.digest, labelsIn(row));
    });

    const options = seriesNames.map((name) => new Option(name, name));
    built.series.append(new Option('没有合集', ''), ...options, new Option('新合集…', NEW_SERIES));
    /** 在选合集的地方写一个新的名字，或者变回选合集 */
    function writeSeries(isWriting) {
      built.series.hidden = isWriting;
      built.newSeries.hidden = !isWriting;
    }
    built.series.addEventListener('change', () => {
      if (built.series.value !== NEW_SERIES) return;
      writeSeries(true);
      built.newSeries.focus();
    });
    built.newSeries.addEventListener('keydown', (event) => {
      if (!isEnter(event)) return;
      event.preventDefault(); // 不然这个回车会接着把合集的列表打开
      built.newSeries.blur();
      built.series.focus();
    });
    built.newSeries.addEventListener('blur', () => {
      if (document.activeElement === built.newSeries) return; // 只是去看别的窗口，还没有写完
      const name = built.newSeries.value.trim();
      if (name) addSeries(name);
      built.series.value = name; // 什么都没有写，就是没有合集
      built.newSeries.value = '';
      writeSeries(false);
    });

    built.remove.addEventListener('click', () => {
      const at = rows.indexOf(row);
      const next = rows[at + 1] ?? rows[at - 1];
      removeRow(row);
      (next?.parts.remove ?? parts.choose).focus();
    });
    return row;
  }

  /** 问后台能不能收这个文件。连不上后台时，这一行什么也不改 */
  async function check(row) {
    try {
      if (!(await isPicture(row.file))) throw new Error('只收 JPG 和 PNG');
      const { digest, existing } = await api.inspect(row.file);
      if (existing) {
        lockKnown(row, existing);
        return;
      }
      row.digest = digest;
      row.state = 'ready';
      const draft = readDraft(digest); // 在这里或者审核页写过的，比 manifest.json 里的要紧
      if (row.isEdited) keepDraft(digest, labelsIn(row));
      else if (draft) showLabels(row, draft);
      drawSend();
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      lock(row, error.message);
    }
  }

  async function checkAll(added) {
    const left = [...added];
    const checkNext = async () => {
      while (left.length > 0) await check(left.shift());
    };
    try {
      await Promise.all(Array.from({ length: CHECKED_TOGETHER }, checkNext));
    } finally {
      // 连不上后台时，还有没检查的。让它们也能按“上架”，那时再检查
      for (const row of added) if (row.state === 'checking') row.state = 'ready';
      drawSend();
    }
  }

  async function addFiles({ files, folders }) {
    if (files.length === 0 && folders === 0) return; // 在系统的窗口里按了取消
    dismiss();
    const { files: sorted, labels } = await sortFiles(files);
    const added = sorted.map(buildRow);
    rows.push(...added);
    for (const row of added) if (labels.has(row.file.name)) showLabels(row, labels.get(row.file.name));
    parts.list.append(...added.map((row) => row.parts.root));
    drawSend();
    if (folders > 0) tell(`里面的 ${count(folders)} 个文件夹没有读`);
    void attempt(() => checkAll(added));
  }

  onPress(parts.choose, async () => addFiles(await chooseFiles()));
  onPress(parts.chooseFolder, async () => addFiles(await chooseFiles({ folder: true })));
  onDrop(parts.root, addFiles);

  /* ---------- 上架 ---------- */

  /** 上架一行。成功时返回新的图片，这一行就不见了。连不上后台时，这一行什么也不改 */
  async function send(row) {
    if (!row.digest) await check(row);
    if (row.state === 'locked') return null;
    const labels = labelsIn(row);
    row.parts.remove.disabled = true; // 已经发出去了，等它完成以前不能移除
    try {
      const { status, id } = await api.add(row.file, row.digest, labels);
      dropDraft(row.digest); // 合集和标签已经在图库里了
      if (status === 'duplicate') {
        lockKnown(row, { id });
        return null;
      }
      removeRow(row);
      return { id, digest: row.digest, ...labels };
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      showProblem(row, error.message);
      return null;
    } finally {
      row.parts.remove.disabled = false;
    }
  }

  onPress(parts.send, async () => {
    const sending = rows.filter(({ state }) => state === 'ready');
    const uploaded = [];
    let lost; // 做到一半连不上后台时的错误
    dismiss();
    isSending = true;
    try {
      await doEach(sending, '正在上架', async (row) => {
        if (!rows.includes(row)) return; // 还没有轮到它，就被移除了
        const picture = await send(row);
        if (picture) uploaded.push(picture);
      });
    } catch (error) {
      lost = error;
    }
    isSending = false;

    const failed = sending.filter((row) => rows.includes(row)).length;
    if (rows.length === 0) parts.root.close();
    // 上架时把弹窗关掉了，就看不到哪些没有收下，所以再打开它
    if (failed > 0 && !parts.root.open) openDialog(parts.root);
    if (lost) {
      const text = `上架了 ${count(uploaded.length)} 张，还有 ${count(failed)} 张没有。${lost.message}`;
      afterMessage(() => tell(text, { isProblem: true }));
    } else if (uploaded.length === 0) {
      afterMessage(() => tell(`${count(failed)} 张图片没有上架，原因写在图片下面`, { isProblem: true }));
    } else {
      await reload();
      const rest = failed > 0 ? `，${count(failed)} 张没有成功` : '';
      afterMessage(() => say(`${count(uploaded.length)} 张图片已上架${rest}`, () => api.takeDown(uploaded).then(reload)));
    }
  });

  parts.root.addEventListener('close', () => {
    const left = rows.filter(({ state }) => state !== 'locked').length;
    if (left > 0 && !isSending) say(`关掉了，还有 ${count(left)} 张没有上架`, () => openDialog(parts.root));
  });

  drawSend();
  openDialog(parts.root);
  void attempt(() => addFiles(selection));
}

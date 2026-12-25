// 把选来的或者拖来的文件放进 inbox/，也能再拿走。这里不管页面怎么显示。
import { api, NoConnection } from './api.js';
import { readDraft, keepDraft, dropDraft } from './drafts.js';
import { isPicture, sortFiles } from './files.js';
import { codeOf, count } from './format.js';
import { doEach } from './shell.js';

const MOST_NAMED = 3; // 提示里最多说几个名字

/**
 * 整理选来的 { files, folders }，准备放进 inbox/。返回的一批里：
 * - left：还没有加的文件
 * - pictures：加好的图片，每张是 { digest, state, added }。本来就有的，added 是 false
 * - refused：收不了的文件，每个是 { name, reason }
 */
export async function prepareBatch({ files, folders }) {
  const { files: left, labels } = await sortFiles(files);
  return { left, labels, folders, pictures: [], refused: [] };
}

/**
 * 把一批文件一张一张地放进 inbox/，一张收不了不会挡住别的。连不上后台时停在那里，再叫一次就接着加。
 * manifest.json 里写的合集和标签存成草稿，自己写过的不改。存好一张，就叫 onDraft(digest)
 */
export async function addToInbox(batch, onDraft) {
  await doEach([...batch.left], '正在加入', async (file) => {
    try {
      if (!(await isPicture(file))) throw new Error('不是 JPG 或 PNG');
      const picture = await api.addToInbox(file);
      batch.pictures.push(picture);
      const labels = batch.labels.get(file.name);
      if (labels && picture.state !== 'accepted' && !readDraft(picture.digest)) {
        keepDraft(picture.digest, labels);
        picture.draft = labels;
        onDraft(picture.digest);
      }
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      batch.refused.push({ name: file.name, reason: error.message });
    }
    batch.left.shift();
  });
}

/** 从 inbox/ 里拿走这批新加的图片，已经通过或退回的不动。manifest.json 里来的草稿也不留。返回拿走了几张 */
export async function takeBack(batch, onDraft) {
  const added = batch.pictures.filter((picture) => picture.added).map(({ digest }) => digest);
  const removed = new Set((await api.undoAdd(added)).removed);
  for (const { digest, draft, added: isNew } of batch.pictures) {
    const isUnchanged = draft && JSON.stringify(draft) === JSON.stringify(readDraft(digest));
    if (!isUnchanged || (isNew && !removed.has(digest))) continue;
    dropDraft(digest);
    onDraft(digest);
  }
  return removed.size;
}

/** 最多说三个名字，后面的用“等”代替 */
const someOf = (names) => names.slice(0, MOST_NAMED).join('、') + (names.length > MOST_NAMED ? ' 等' : '');

/** 把一批文件的结果说成一句话，没有的就不说 */
export function describeBatch({ left, folders, pictures, refused }) {
  const known = (state) => pictures.filter((picture) => !picture.added && picture.state === state);
  const added = pictures.filter((picture) => picture.added);
  const waiting = known('waiting');
  const accepted = known('accepted');
  const rejected = known('rejected');
  const codes = accepted.map(({ meme, deleted }) => codeOf(meme) + (deleted ? ' 已下架' : ''));
  const reasons = refused.map(({ name, reason }) => `${name}（${reason}）`);
  return [
    added.length > 0 && `加进来 ${count(added.length)} 张`,
    waiting.length > 0 && `${count(waiting.length)} 张本来就在等审核`,
    accepted.length > 0 && `${count(accepted.length)} 张馆里已经有了（${someOf(codes)}）`,
    rejected.length > 0 && `${count(rejected.length)} 张以前退回过`,
    refused.length > 0 && `${count(refused.length)} 个文件收不了：${someOf(reasons)}`,
    folders > 0 && `里面的 ${count(folders)} 个文件夹没有读`,
    left.length > 0 && `还有 ${count(left.length)} 张没有加`,
  ].filter(Boolean).join('，');
}

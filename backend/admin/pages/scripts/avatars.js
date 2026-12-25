// 官方头像：用户在网站上能选的那些头像。这里画网格、处理停用和撤销，还有添加的弹窗。
import { api, avatarOf } from './api.js';
import { copy, replaceRows } from './dom.js';
import { chooseFiles, isPicture, onDrop } from './files.js';
import { LONGEST_NAME } from './labels.js';
import { onPress, openDialog, say } from './shell.js';

function buildCard(avatar, reload) {
  const parts = copy('avatar-card');
  parts.root.dataset.id = avatar.id;
  parts.root.dataset.active = avatar.active;
  const image = new Image();
  image.src = avatarOf(avatar.id);
  image.alt = '';
  parts.picture.replaceChildren(image);
  parts.name.textContent = avatar.name;
  parts.stopped.hidden = avatar.active;
  parts.toggle.textContent = avatar.active ? '停用' : '启用';
  onPress(parts.toggle, async () => {
    const next = !avatar.active;
    await api.setAvatarActive(avatar, next);
    await reload();
    say(`${avatar.name} 已${next ? '启用' : '停用'}`, () => api.setAvatarActive(avatar, avatar.active).then(reload));
  });
  return parts.root;
}

/** 画官方头像的网格，没有头像时显示空状态。avatars 是 api.avatars() 的结果 */
export function drawAvatars(avatars, reload) {
  document.getElementById('no-avatars').hidden = avatars.length > 0;
  replaceRows(document.getElementById('avatars'), avatars.map((avatar) => buildCard(avatar, reload)));
}

function problemWith(file, name) {
  if (!file && !name) return '请选一张图片，填上名字';
  if (!file) return '请选一张图片';
  if (!name) return '请填上名字';
  return '';
}

/** 打开添加头像的弹窗。添加成功后调用 reload，让网格和标签页的数字跟上 */
export function openAddAvatarDialog(reload) {
  const parts = copy('avatar-dialog');
  let file = null;
  let url = null;
  let isNamed = false; // 自己写过名字以后，再选图片也不改它

  async function setFile(chosen) {
    if (!(await isPicture(chosen))) throw new Error('头像要用 JPG 或 PNG 图片');
    file = chosen;
    if (url) URL.revokeObjectURL(url);
    url = URL.createObjectURL(chosen);
    const image = new Image();
    image.src = url;
    image.alt = '';
    parts.preview.replaceChildren(image);
    parts.pickText.textContent = '换一张';
    parts.problem.hidden = true;
    if (!isNamed) parts.name.value = [...chosen.name.replace(/\.[^.]+$/, '')].slice(0, LONGEST_NAME).join('');
  }

  parts.name.addEventListener('input', () => {
    isNamed = true;
    parts.problem.hidden = true;
  });
  onPress(parts.pick, async () => {
    const { files: [chosen] } = await chooseFiles({ many: false });
    if (chosen) await setFile(chosen);
  });
  onDrop(parts.root, async ({ files: [chosen] }) => {
    if (chosen) await setFile(chosen);
  });

  onPress(parts.send, async () => {
    const name = parts.name.value.trim();
    const problem = problemWith(file, name);
    parts.problem.textContent = problem;
    parts.problem.hidden = !problem;
    if (problem) return;
    const { id } = await api.addAvatar(name, file);
    parts.root.close();
    await reload();
    say(`头像“${name}”已添加`, () => api.setAvatarActive({ id }, false).then(reload));
  });

  parts.root.addEventListener('close', () => {
    if (url) URL.revokeObjectURL(url);
  });
  openDialog(parts.root);
}

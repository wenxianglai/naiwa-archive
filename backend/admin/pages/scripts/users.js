// 用户：谁注册了，点了多少赞。官方头像在第二个标签页。昵称和密码只有用户自己能改。
import { api, avatarOf, imageOf } from './api.js';
import { copy, replaceRows } from './dom.js';
import { codeOf, count, dateOf, timeOf } from './format.js';
import { onPress, openDialog, start } from './shell.js';
import { drawAvatars, openAddAvatarDialog } from './avatars.js';

const tabs = [...document.querySelectorAll('.tabs button')];
const search = document.getElementById('search');
const rows = document.getElementById('rows');
const badgeFor = (name) => tabs.find((button) => button.dataset.tab === name).querySelector('.badge');

let users = [];
let tab = location.hash === '#avatars' ? 'avatars' : 'users';

function fillAvatar(element, user) {
  if (user.avatar_id === null) {
    element.textContent = [...user.username][0];
    return;
  }
  const image = new Image();
  image.src = avatarOf(user.avatar_id);
  image.alt = '';
  element.append(image);
}

function fillUser(parts, user) {
  fillAvatar(parts.avatar, user);
  parts.name.textContent = user.username;
  parts.id.textContent = `#${user.id}`;
  parts.likes.textContent = count(user.likes);
  parts.joined.textContent = dateOf(user.created_at);
  parts.seen.textContent = user.last_login_at ? timeOf(user.last_login_at) : '还没有登录过';
}

async function openUser(user) {
  const liked = await api.likedBy(user);
  const parts = copy('user-dialog');
  fillUser(parts, user);
  parts.liked.hidden = liked.length === 0;
  for (const id of liked) {
    const image = new Image();
    image.src = imageOf(id);
    image.alt = codeOf(id);
    parts.pictures.append(image);
  }
  openDialog(parts.root);
}

function showUsers() {
  // 网站上显示的是 用户名#ID，所以这样搜也找得到
  const words = search.value.trim().toLowerCase();
  const found = users.filter((user) => `${user.username}#${user.id}`.toLowerCase().includes(words));

  replaceRows(
    rows,
    found.map((user) => {
      const parts = copy('user-row');
      parts.root.dataset.id = user.id;
      fillUser(parts, user);
      onPress(parts.open, () => openUser(user));
      return parts.root;
    }),
  );
  badgeFor('users').textContent = count(users.length);
  document.getElementById('found').hidden = found.length === 0;
  document.getElementById('nobody').hidden = users.length > 0;
  document.getElementById('not-found').hidden = users.length === 0 || found.length > 0;
}

async function reloadAvatars() {
  const avatars = await api.avatars();
  drawAvatars(avatars, reloadAvatars);
  badgeFor('avatars').textContent = count(avatars.length);
}

/** 换标签页：改地址但不留历史，用 ← 回不到上一个标签页 */
function showTab() {
  for (const button of tabs) button.setAttribute('aria-selected', button.dataset.tab === tab);
  document.getElementById('users-panel').hidden = tab !== 'users';
  document.getElementById('avatars-panel').hidden = tab !== 'avatars';
  document.getElementById('search-box').hidden = tab !== 'users';
  document.getElementById('add-avatar').hidden = tab !== 'avatars';
  history.replaceState(null, '', tab === 'avatars' ? '#avatars' : location.pathname + location.search);
}

for (const button of tabs) {
  button.addEventListener('click', () => {
    tab = button.dataset.tab;
    showTab();
  });
}
search.addEventListener('input', showUsers);
document.getElementById('add-avatar').addEventListener('click', () => openAddAvatarDialog(reloadAvatars));
document.getElementById('empty-add-avatar').addEventListener('click', () => openAddAvatarDialog(reloadAvatars));

start(async () => {
  [users] = await Promise.all([api.users(), reloadAvatars()]);
  showUsers();
  showTab();
});

// 用户：谁注册了，点了多少赞。这里只能看，昵称和密码只有用户自己能改。
import { api, avatarOf, imageOf } from './api.js';
import { copy, replaceRows } from './dom.js';
import { codeOf, count, dateOf, timeOf } from './format.js';
import { onPress, openDialog, start } from './shell.js';

const search = document.getElementById('search');
const rows = document.getElementById('rows');

let users = [];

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

function show() {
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
  document.getElementById('total').textContent = count(users.length);
  document.getElementById('found').hidden = found.length === 0;
  document.getElementById('nobody').hidden = users.length > 0;
  document.getElementById('not-found').hidden = users.length === 0 || found.length > 0;
}

search.addEventListener('input', show);

start(async () => {
  users = await api.users();
  show();
});

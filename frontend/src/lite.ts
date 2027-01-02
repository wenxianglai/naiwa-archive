// Safari 12 没有 WebP、ResizeObserver 和 Web Animations。列表只加载静态封面。
import { api, explain } from './data/api';
import { codeOf, pictureIdFrom } from './data/pictureCode';
import type { MemeResponse } from '../naiwa';
import './styles/lite.css';

const root = document.getElementById('root')!;
root.innerHTML = `
  <main>
    <h1><img src="/images/logo.svg" width="32" height="32" alt="">奶蛙档案馆</h1>
    <nav><a href="/explore">探索</a><a href="/categories">分类</a><a href="/ranking">排行榜</a></nav>
    <form action="/explore" role="search">
      <input type="search" name="q" aria-label="搜索奶蛙" placeholder="搜索奶蛙">
      <button>搜索</button>
    </form>
    <p role="status">正在加载…</p>
    <section aria-label="奶蛙画廊"></section>
    <footer>轻量版 · 登录和点赞请使用新版浏览器</footer>
  </main>`;

const gallery = root.querySelector('section')!;
const message = root.querySelector('[role="status"]')!;
const params = new URLSearchParams(location.search);
const q = params.get('q') || '';
root.querySelector('input')!.value = q;

function link(href: string, text: string, parent: HTMLElement = gallery) {
  const a = document.createElement('a');
  a.href = href;
  a.textContent = text;
  parent.appendChild(a);
  return a;
}

function formats() {
  const value = params.get('media_type');
  const type = value === 'gif' || value === 'static' ? value : undefined;
  const nav = document.createElement('nav');
  nav.setAttribute('aria-label', '图片格式');
  const query = new URLSearchParams(location.search);
  query.delete('cursor');
  for (const [key, title] of [['', '全部'], ['static', '静态图'], ['gif', 'GIF']]) {
    if (key) query.set('media_type', key);
    else query.delete('media_type');
    const a = link('?' + query.toString(), title, nav);
    if (key === (type || '')) a.setAttribute('aria-current', 'page');
  }
  message.before(nav);
  if (type) {
    const hidden = document.createElement('input');
    hidden.type = 'hidden';
    hidden.name = 'media_type';
    hidden.value = type;
    root.querySelector('form')!.appendChild(hidden);
  }
  return type;
}

function gifControl(image: HTMLImageElement, item: MemeResponse) {
  const cover = image.src;
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const button = document.createElement('button');
  const start = item.animated === false ? '查看 GIF 原图' : '播放 GIF';
  const stop = item.animated === false ? '查看封面' : '停止播放';
  let playing = false;
  function showOriginal(play: boolean) {
    playing = play;
    button.textContent = play ? stop : start;
    image.alt = '';
    image.src = play ? api.image(item.id) : cover;
  }
  image.onerror = () => {
    if (!playing) {
      image.alt = '图片未加载';
      return;
    }
    showOriginal(false);
    button.textContent = 'GIF 加载失败，重试';
  };
  button.onclick = () => showOriginal(!playing);
  const pause = () => { if (playing) showOriginal(false); };
  const changed = () => { if (motion.matches) pause(); };
  if (motion.addEventListener) motion.addEventListener('change', changed);
  else motion.addListener(changed);
  window.addEventListener('pagehide', pause);
  gallery.appendChild(button);
  showOriginal(!motion.matches);
}

function picture(item: MemeResponse, detail: boolean) {
  const code = codeOf(item.id);
  const name = item.name || code;
  const image = new Image();
  image.alt = '';
  image.onerror = () => { image.alt = '图片未加载'; };
  image.src = api.image(item.id, detail ? 640 : 320);
  const card = link(detail ? api.image(item.id) : '/picture/' + code, '');
  card.appendChild(image);
  if (item.media_type === 'gif') {
    const badge = document.createElement('strong');
    badge.textContent = 'GIF';
    card.appendChild(badge);
    if (detail) gifControl(image, item);
  }
  card.appendChild(document.createTextNode(name));
  if (detail) {
    link(api.image(item.id), '查看原图');
    link(api.image(item.id, 'original', true), '保存原图');
    for (const tag of item.tag) link('/categories?tag=' + encodeURIComponent(tag), tag);
  }
}

async function show() {
  const path = location.pathname.replace(/\.html$/, '');
  if (path.startsWith('/picture/')) {
    const id = pictureIdFrom(path.slice('/picture/'.length));
    if (id === null) {
      message.textContent = '找不到图片';
      return;
    }
    const { data } = await api.detail(id);
    message.textContent = data.likes + ' 人点赞';
    picture(data, true);
    return;
  }

  const tag = params.get('tag');
  const series = params.get('series');
  if (path === '/categories' && !tag && !series) {
    const categories = await api.categories();
    message.textContent = '话题和合集';
    for (const kind of ['tag', 'series'] as const) {
      for (const item of kind === 'tag' ? categories.tags : categories.series) {
        link('/categories?' + kind + '=' + encodeURIComponent(item.name), item.name);
      }
    }
    return;
  }

  // 一页只保留八个缩略图。浏览器的后退键回到上一页，避免滚动时一直积累图片。
  const ranking = path === '/ranking';
  const page = await api.list({
    q, mode: q.trim() ? 'text' : undefined, sort: ranking ? 'likes' : undefined,
    tag: tag ? [tag] : undefined, series,
    media_type: formats(), limit: 8, cursor: params.get('cursor'),
  });
  message.textContent = page.data.length
    ? (q || tag || series || (ranking ? '排行榜' : '探索')) + ' · ' + page.total + ' 张'
    : '没有找到图片，换个词试试';
  gallery.className = 'grid';
  for (const item of page.data) picture(item, false);
  if (page.next_cursor) {
    params.set('cursor', page.next_cursor);
    link('?' + params.toString(), '下一页').className = 'next';
  }
}

// 老分享链接可能只改变当前页的锚点。替换这条历史，后退时直接回到原列表。
function followShare() {
  const id = pictureIdFrom(location.hash.slice(1));
  if (id === null) return false;
  location.replace('/picture/' + codeOf(id));
  return true;
}

window.addEventListener('hashchange', followShare);
if (!followShare()) show().catch(error => {
  message.textContent = explain(error);
  link(location.href, '重试');
});

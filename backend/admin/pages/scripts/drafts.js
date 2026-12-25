// 写好、还没有收录的合集和标签。每改一下就存进浏览器，关掉页面再回来还在。审核页和上传弹窗用同一份。
const PREFIX = 'naiwa:v1:'; // 后面是图片的 digest

/** 没有草稿时返回 null */
export function readDraft(digest) {
  try {
    const { tag, series } = JSON.parse(localStorage.getItem(PREFIX + digest));
    return { tag, series };
  } catch {
    return null; // 没有存过，或者浏览器不让存
  }
}

/** 什么都没有写时，就不留草稿 */
export function keepDraft(digest, { tag, series }) {
  try {
    if (tag.length === 0 && series === null) localStorage.removeItem(PREFIX + digest);
    else localStorage.setItem(PREFIX + digest, JSON.stringify({ tag, series }));
  } catch {
    // 浏览器不让存时，草稿就没有了，但是不能挡住审核
  }
}

export const dropDraft = (digest) => keepDraft(digest, { tag: [], series: null });

/** 别的窗口改了一张图片的草稿时，叫 action(digest) */
export function onOtherWindow(action) {
  window.addEventListener('storage', ({ key }) => {
    if (key?.startsWith(PREFIX)) action(key.slice(PREFIX.length));
  });
}

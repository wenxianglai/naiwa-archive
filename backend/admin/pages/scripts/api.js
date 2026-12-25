// 后台的所有请求都在这里。接口在 backend/admin/ 的 server.py、manage.py、dashboard.py 和 inbox.py。
// 地址都是相对的，因为后台有时挂在别的服务的 /admin/ 下面。

/** 连不上后台。一件一件地做很多事时，遇到它就先停下，后面的也不会成功 */
export class NoConnection extends Error {}

/** 选好以后又改过或者移走了的文件，浏览器读不了。这时请求也会失败，看起来和连不上后台一样 */
export async function checkReadable(file) {
  await file.slice(0, 1).arrayBuffer().catch(() => {
    throw new Error('读不了这个文件，它可能改过或者移走了');
  });
}

/** 发一个请求。没有成功时，错误的 message 可以直接给用户看 */
async function send(path, { headers, ...options } = {}) {
  let response;
  try {
    // 没有 X-Naiwa-Admin 的写入会被拒绝，别的网站就不能替你操作
    response = await fetch(path, { ...options, headers: { 'X-Naiwa-Admin': '1', ...headers } });
  } catch {
    if (options.body instanceof Blob) await checkReadable(options.body);
    throw new NoConnection('连不上后台服务，看看终端里它还在不在运行');
  }
  if (response.ok) return response;
  const answer = await response.json().catch(() => null);
  throw new Error(typeof answer?.detail === 'string' ? answer.detail : '没有成功，请刷新页面再试');
}

const request = async (path, options) => (await send(path, options)).json();

const json = (method, data) => ({
  method,
  body: JSON.stringify(data),
  headers: { 'Content-Type': 'application/json' },
});

/** 文件的内容直接当请求的正文 */
const raw = (method, file, headers) => ({
  method,
  body: file,
  headers: { 'Content-Type': 'application/octet-stream', ...headers },
});

const labelsOf = ({ tag, series }) => ({ tag, series });

// 改一张图片时，要带上改之前的样子。别的窗口先改了，服务器就会拒绝
const before = (picture) => ({ id: picture.id, digest: picture.digest, previous: labelsOf(picture) });

export const api = {
  /** 用的是哪个图库，有几张图片等审核 */
  status: () => request('status'),
  overview: () => request('overview'),

  /** 所有图片，下架的排在后面，它们的 deleted 是 true */
  async pictures() {
    const { items, trash } = await request('library');
    return [...items, ...trash];
  },
  /** labels 是 { tag: [标签], series: 合集或 null } */
  saveLabels: (picture, labels) =>
    request(`library/${picture.id}`, json('PUT', { previous: labelsOf(picture), metadata: labels })),
  takeDown: (pictures) => request('batch', json('POST', { action: 'trash', rows: pictures.map(before) })),
  putUp: (pictures) => request('batch', json('POST', { action: 'restore', rows: pictures.map(before) })),
  /**
   * 一次改很多张展示中的图片。change 里写要改的：add 和 remove 是加上和去掉的标签，series 是合集，null 是不放进合集。
   * 有一张已经被别的窗口改过，就一张也不改
   */
  changeLabels: (pictures, change) => request('batch', json('POST', { action: 'edit', rows: pictures.map(before), ...change })),
  /** 给每张图片自己的合集和标签。labels 和 pictures 的顺序一样。有一张已经被别的窗口改过，就一张也不改 */
  giveLabels: (pictures, labels) => {
    const rows = pictures.map((picture, index) => ({ ...before(picture), labels: labelsOf(labels[index]) }));
    return request('batch', json('POST', { action: 'label', rows }));
  },

  /** 原图的文件 */
  original: async (picture) => (await send(imageOf(picture.id, 'original', picture.digest))).blob(),
  /** 换掉原图，编号、标签和点赞都不变。返回换好的图片 */
  replaceOriginal: (picture, file) =>
    request(`library/${picture.id}/image`, raw('PUT', file, { 'X-Previous-Digest': picture.digest })),

  /** 检查一个文件能不能收录。馆里已经有的，返回的 existing 是那张图片 */
  inspect: (file) => request('inspect', raw('POST', file)),
  /** 收录一个文件，马上在网站上展示。返回 { status, id }，馆里已经有时 status 是 'duplicate' */
  add: (file, digest, labels) =>
    request('import', raw('POST', file, { 'X-Digest': digest, 'X-Metadata': encodeURIComponent(JSON.stringify(labels)) })),

  /** 等审核、已通过和已退回的图片 */
  inbox: () => request('inbox'),
  /**
   * 把一个文件放进 inbox/，它就排进审核的队列。返回 { digest, state, added }。
   * 这张图片已经在等审核、通过了或者退回过，就什么也不放，added 是 false，state 说它在哪里。
   * 馆里已经有的，还有它的编号 meme，和有没有下架 deleted
   */
  addToInbox: (file) => request(`inbox?name=${encodeURIComponent(file.name)}`, raw('POST', file)),
  /** 拿走 addToInbox 刚放进去的文件。已经通过或退回的，和自己放进 inbox/ 的，都不会动。返回拿走了哪些 { removed } */
  undoAdd: (digests) => request('inbox/undo', json('POST', { digests })),
  async accept(entry, labels) {
    const image = await send(waitingImageOf(entry.digest));
    return api.add(await image.blob(), entry.digest, labels);
  },
  reject: (entry, reason) => request(`inbox/${entry.digest}`, json('PUT', { reason })),
  reopen: (entry) => request(`inbox/${entry.digest}`, json('PUT', { reason: null })),

  /** 所有名字，{ tag: [{ name, count }], series: [...] }。count 包括下架的图片 */
  names: () => request('vocabulary'),
  /** kind 是 'tag' 或 'series' */
  createName: (kind, name) => request('vocabulary', json('POST', { kind, action: 'create', name })),
  rename: (kind, name, newName) =>
    request('vocabulary', json('POST', { kind, action: 'rename', name, new_name: newName })),
  /** 还有图片在用的名字删不掉 */
  deleteName: (kind, name) => request('vocabulary', json('POST', { kind, action: 'delete', name })),

  users: () => request('users'),
  /** 这个用户最近点赞的三张图片的编号 */
  likedBy: (user) => request(`users/${user.id}/likes`),

  /** 用户可以选的头像，[{ id, name, active }]。停用的不能再选，已经选了的人还留着 */
  avatars: () => request('avatars'),
  addAvatar: (name, file) => request(`avatars?name=${encodeURIComponent(name)}`, raw('POST', file)),
  setAvatarActive: (avatar, active) => request(`avatars/${avatar.id}`, json('PUT', { active })),
};

/** size 是 320、640 或 'original'。同一个页面里可能会换掉原图时，要带上 digest，不然浏览器会拿出原来的那张 */
export const imageOf = (id, size = 320, digest = '') => `library/${id}/image?size=${size}${digest && `&v=${digest}`}`;
export const waitingImageOf = (digest) => `inbox/${digest}/image`;
export const avatarOf = (id) => `avatars/${id}/image`;

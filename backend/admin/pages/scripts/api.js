// 后台的所有请求都在这里。接口在 backend/admin/ 的 server.py、manage.py、dashboard.py 和 inbox.py。
// 地址都是相对的，因为后台有时挂在别的服务的 /admin/ 下面。

/** 发一个请求。没有成功时，错误的 message 可以直接给用户看 */
async function send(path, { headers, ...options } = {}) {
  let response;
  try {
    // 没有 X-Naiwa-Admin 的写入会被拒绝，别的网站就不能替你操作
    response = await fetch(path, { ...options, headers: { 'X-Naiwa-Admin': '1', ...headers } });
  } catch {
    throw new Error('连不上后台服务，看看终端里它还在不在运行');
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

  /** 检查一个文件能不能收录。馆里已经有的，返回的 existing 是那张图片 */
  inspect: (file) =>
    request('inspect', { method: 'POST', body: file, headers: { 'Content-Type': 'application/octet-stream' } }),
  /** 收录一个文件，马上在网站上展示。返回 { status, id }，馆里已经有时 status 是 'duplicate' */
  add: (file, digest, labels) =>
    request('import', {
      method: 'POST',
      body: file,
      headers: {
        'Content-Type': 'application/octet-stream',
        'X-Digest': digest,
        'X-Metadata': encodeURIComponent(JSON.stringify(labels)),
      },
    }),

  /** 等审核、已通过和已退回的图片 */
  inbox: () => request('inbox'),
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
};

/** size 是 320、640 或 'original' */
export const imageOf = (id, size = 320) => `library/${id}/image?size=${size}`;
export const waitingImageOf = (digest) => `inbox/${digest}/image`;
export const avatarOf = (id) => `avatars/${id}/image`;

// 图片，和页面上的图片列表。每个页面都从这里拿图片，内容来自接口，见 docs/API.md。
// 每张图片只存一份，所以在详情里点赞，卡片和排行里的数字也一起变
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import type { MemeResponse, Page, Pagination, Search } from '../../naiwa';
import { asMember, askToLogIn, getAccount, onAccountSwitch } from './account';
import { api, isError, markReplaced } from './api';
import { codeOf } from './pictureCode';
import { createStore, keepOverReload } from './store';

export { codeOf, pictureIdFrom } from './pictureCode';

// 整个模块只建一个，每张图片都新建一个会很慢
const dateFormatter = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' });

export interface PictureItem {
  readonly id: number;
  /** 编号，例如 NW-000029 */
  readonly code: string;
  /** 图片的名字。还没有人起名字时是 null */
  readonly name: string | null;
  /** 页面都用它称呼图片：有名字用名字，没有就用编号。名字可能重复 */
  readonly title: string;
  /** 原图的宽和高，接口给的，不用等图片载入就知道 */
  readonly width: number;
  readonly height: number;
  /** 收进档案馆的日期，例如 2026.12.01 */
  readonly addedOn: string;
  readonly href: string;
  readonly tags: readonly string[];
  /** 有的图片不属于任何系列 */
  readonly series: string | null;
  readonly likes: number;
  /** 没有点成时，点赞按钮上代替数字的话。过一会儿就没有了 */
  readonly likeNote: string | null;
  readonly liked: boolean;
  readonly heart: 'heart' | 'heart-filled';
  /** 读屏软件念的名字 */
  readonly label: string;
  readonly toggleLiked: () => void;
  /** 接口给的数据。点赞、换账号和刷新以后，用它重新做出这一项，别的字段才不会丢 */
  readonly record: MemeResponse;
}

/** 页面上的一个列表。图片按接口给的顺序排 */
interface PictureList {
  readonly ids: readonly number[];
  readonly mediaType?: Search['media_type'];
  /** 一共有多少张，不只是已经取到的 */
  readonly total: number;
  /** 从哪里接着取下一页，是接口给的。null 表示已经到底 */
  readonly cursor: string | null;
  readonly status: 'loading' | 'ready' | 'failed';
  /** 是第几个账号的时候取的，见 accountTurn */
  readonly turn: number;
}

/** 从哪里取图片。key 相同的是同一个列表 */
export interface Source {
  readonly key: string;
  readonly mediaType?: Search['media_type'];
  /** 第一次取多少张 */
  readonly first: number;
  readonly getPage: (page: Pagination) => Promise<Page>;
}

const PAGE = 40; // 接口一次最多给 50 张
const NO_PICTURES: PictureList = { ids: [], total: 0, cursor: null, status: 'loading', turn: -1 };

export function allPictures(search: Omit<Search, 'limit' | 'cursor'> = {}, first = PAGE): Source {
  return {
    key: 'all ' + JSON.stringify(search),
    mediaType: search.media_type,
    first,
    getPage: (page) => api.list({ ...search, ...page }),
  };
}

export const relatedPictures = (id: number): Source => ({
  key: `related ${id}`,
  first: 15,
  // 相近的不够时，用点赞最多的补满
  getPage: async (page) => {
    const related = await api.related(id, page);
    const { limit = PAGE } = page;
    if (related.data.length >= limit) return related;
    const popular = await api.list({ sort: 'likes', limit: limit + 1 }); // 里面可能有这张图片自己
    const others = popular.data.filter((meme) => meme.id !== id && !related.data.some((other) => other.id === meme.id));
    return {
      ...related,
      data: [...related.data, ...others].slice(0, limit),
      liked_ids: [...related.liked_ids, ...popular.liked_ids],
    };
  },
});

const LIKED = 'liked';
// 个人主页里的搜索要在全部点赞里找，所以一次取完
export const likedPictures: Source = {
  key: LIKED,
  first: Infinity,
  getPage: (page) => asMember(api.liked(page)),
};

function describePicture(record: MemeResponse, liked: boolean, likeNote: string | null = null): PictureItem {
  const { id, tag, series, likes, name, width, height, created_at } = record;
  const code = codeOf(id);
  const title = name ?? code;
  return {
    id,
    code,
    name,
    title,
    width,
    height,
    addedOn: dateFormatter.format(new Date(created_at)).replaceAll('/', '.'),
    href: '/picture/' + code,
    tags: tag,
    series,
    likes,
    likeNote,
    liked,
    heart: liked ? 'heart-filled' : 'heart',
    label: [title, record.media_type === 'gif' && 'GIF', tag.join('、'), liked && '已点赞'].filter(Boolean).join('，'),
    toggleLiked: () => toggleLiked(id),
    record,
  };
}

// ---------- 存下来的图片和列表 ----------

interface Archive {
  readonly pictures: ReadonlyMap<number, PictureItem>;
  readonly lists: ReadonlyMap<string, PictureList>;
}

const archive = createStore<Archive>({ pictures: new Map(), lists: new Map() });

function putPictures(changed: readonly PictureItem[], lists = archive.get().lists): void {
  const pictures = new Map(archive.get().pictures);
  for (const picture of changed) pictures.set(picture.id, picture);
  archive.set({ pictures, lists });
}

function putList(key: string, changes: Partial<PictureList>): void {
  const lists = new Map(archive.get().lists);
  lists.set(key, { ...(lists.get(key) ?? NO_PICTURES), ...changes });
  archive.set({ ...archive.get(), lists });
}

interface SavedArchive {
  /** 是谁看的。没有登录时是 null */
  readonly owner: number | null;
  readonly pictures: [MemeResponse, boolean][];
  readonly lists: [string, PictureList][];
}

const saved = keepOverReload<SavedArchive>('naiwa-archive', (last) => {
  const owner = getAccount()?.id ?? null;
  const pictures = [...archive.get().pictures.values()].map(
    ({ record, liked }): [MemeResponse, boolean] => [record, liked],
  );
  // 还没有取到的列表不存，回来以后重新取。一张图片也没有的要存，这样刷新以后马上知道该显示哪一个
  const lists = new Map([...archive.get().lists].filter(([, list]) => list.ids.length > 0 || list.status === 'ready'));
  const before = last?.owner === owner ? last : null;
  return {
    owner,
    pictures: [...(before?.pictures ?? []).filter(([{ id }]) => !archive.get().pictures.has(id)), ...pictures],
    lists: [...(before?.lists ?? []).filter(([key]) => !lists.has(key)), ...lists],
  };
});
// 换过账号的话，存下来的是别人点的赞
if (saved && saved.owner === (getAccount()?.id ?? null)) {
  archive.set({
    pictures: new Map(saved.pictures.map(([record, liked]) => [record.id, describePicture(record, liked)])),
    // turn 是 -1，所以显示以后还会向接口取一次新的
    lists: new Map(saved.lists.map(([key, list]) => [key, { ...list, status: 'ready', turn: -1 }])),
  });
}

// ---------- 换账号 ----------

// 每换一次账号加一。接口的回答如果是换账号以前要的，就不能用，因为里面是前一个人点的赞
let accountTurn = 0;

onAccountSwitch(() => {
  accountTurn += 1;
  const { pictures, lists } = archive.get();
  // 图片留着，红心都去掉。其他列表的 turn 旧了，再用到时会重新取
  archive.set({
    pictures: new Map(
      [...pictures.values()].map(({ id, record, likes }) => {
        const known = presses.get(id)?.before.likes ?? likes; // 刚点的赞还没有回音，不算
        return [id, describePicture({ ...record, likes: known }, false)];
      }),
    ),
    lists: new Map([...lists].filter(([key]) => key !== LIKED)),
  });
  presses.clear();
  likesChangedAt.clear(); // 不清掉的话，还没有回音的赞会一直是 Infinity，接口给的就都不算了
});

// ---------- 取列表 ----------

// 列表、详情和点赞共用一个时钟。不同页面也可能同时读取同一张图。
let clock = 0;
const likesChangedAt = new Map<number, number>();
const lastRead = new Map<number, number>();

// 分类封面有独立的缓存。只用分类请求之后读到的完整记录更新它。
export const pictureClock = () => clock;
export function usePicturesReadAfter(since: number) {
  const { pictures } = archive.use();
  return (id: number) => (lastRead.get(id) ?? 0) > since ? pictures.get(id)?.record : undefined;
}

function sameMedia(a: MemeResponse, b: MemeResponse): boolean {
  return a.media_revision === b.media_revision && a.width === b.width && a.height === b.height &&
    a.media_type === b.media_type && a.animated === b.animated &&
    a.frame_count === b.frame_count && a.duration_ms === b.duration_ms;
}

function sameRecord(a: MemeResponse, b: MemeResponse): boolean {
  return a.id === b.id && a.name === b.name && a.series === b.series && a.likes === b.likes &&
    sameMedia(a, b) && a.created_at === b.created_at &&
    a.tag.length === b.tag.length && a.tag.every((tag, i) => tag === b.tag[i]);
}

// 每个列表最近一次是哪个请求。先前的请求后到时，不用它的回答
const latestRequests = new Map<string, symbol>();

// 换格式会同时影响两种筛选，原本空的列表也可能有图了。保留编号以便恢复浏览深度。
function invalidateFormats(fresh?: string) {
  const lists = new Map(archive.get().lists);
  for (const [key, list] of lists) {
    if (!list.mediaType || key === fresh) continue;
    latestRequests.delete(key);
    lists.set(key, { ...list, status: 'loading', turn: -1, total: 0, cursor: null });
  }
  return lists;
}

/** 记下接口给的图片。since 是什么时候要的：那以后访客又点了赞，就以访客点的为准 */
function keepPage(page: Page, since: number, firstPage?: string): number[] {
  const { pictures } = archive.get();
  const changed: PictureItem[] = [];
  let formatChanged = false;
  let staleFormat = false;
  for (const meme of page.data) {
    const known = pictures.get(meme.id);
    const switched = known && (known.record.media_type ?? 'static') !== (meme.media_type ?? 'static');
    if ((lastRead.get(meme.id) ?? 0) > since) {
      if (switched) staleFormat = true;
      continue;
    }
    lastRead.set(meme.id, since);
    if (known && !meme.media_revision && !sameMedia(known.record, meme)) markReplaced(meme.id, since);
    if (switched) formatChanged = true;
    const isOutdated = known && (likesChangedAt.get(meme.id) ?? 0) > since;
    const record = isOutdated ? { ...meme, likes: known.likes } : meme;
    const liked = isOutdated ? known.liked : page.liked_ids.includes(meme.id);
    const note = isOutdated ? known.likeNote : null;
    if (known && known.liked === liked && known.likeNote === note && sameRecord(known.record, record)) continue;
    changed.push(describePicture(record, liked, note));
  }
  // 格式、图片地址和分页一起更新，避免用旧格式显示新地址的原图。
  const lists = formatChanged || staleFormat ? invalidateFormats(staleFormat ? undefined : firstPage) : undefined;
  if (changed.length || lists) putPictures(changed, lists);
  return page.data.map((meme) => meme.id);
}

/** 从第一页开始重新取，至少取到 wanted 张。取完以前，页面上还是原来的图片 */
async function reload(source: Source, wanted: number): Promise<void> {
  const { key, getPage } = source;
  const turn = accountTurn;
  const request = Symbol();
  latestRequests.set(key, request);
  putList(key, { status: 'loading', turn, mediaType: source.mediaType });
  const wasEmpty = archive.get().lists.get(key)?.ids.length === 0;

  const isLate = () => latestRequests.get(key) !== request || turn !== accountTurn;
  const ids = new Set<number>(); // 翻页时别人也在点赞，同一张图片可能出现两次
  let cursor: string | null = null;
  let isDone = false;
  try {
    while (!isDone) {
      const since = ++clock;
      const page: Page = await getPage({ limit: Math.min(wanted - ids.size, 50), cursor });
      if (isLate()) return;
      keepPage(page, since, cursor === null ? key : undefined).forEach((id) => ids.add(id));
      if (isLate()) return; // 翻页期间发现换图，旧游标已失效
      cursor = page.next_cursor;
      isDone = !cursor || ids.size >= wanted;
      if (isDone) putList(key, { ids: [...ids], total: page.total, cursor, status: 'ready' });
      else if (wasEmpty) putList(key, { ids: [...ids], total: page.total }); // 先看到前面的
    }
  } catch {
    if (!isLate()) putList(key, { status: 'failed' });
  }
}

/** 接着取下一页 */
async function loadMore(source: Source): Promise<void> {
  const { key, getPage } = source;
  const list = archive.get().lists.get(key);
  if (!list?.cursor || list.status === 'loading') return;
  const request = Symbol();
  latestRequests.set(key, request);
  putList(key, { status: 'loading' });

  const isLate = () => latestRequests.get(key) !== request || list.turn !== accountTurn;
  try {
    const since = ++clock;
    const page = await getPage({ limit: PAGE, cursor: list.cursor });
    if (isLate()) return;
    const ids = [...new Set([...list.ids, ...keepPage(page, since)])];
    if (isLate()) return;
    putList(key, { ids, total: page.total, cursor: page.next_cursor, status: 'ready' });
  } catch (error) {
    if (isLate()) return;
    // 图片有变动，接不上了，就从第一页重新取
    if (isError(error, 'INVALID_CURSOR')) await reload(source, list.ids.length + PAGE);
    else putList(key, { status: 'failed' });
  }
}

/** 页面上显示的一个列表 */
export interface ShownPictures<Shown extends Source = Source> {
  /** 正在显示的是哪一个。换了列表以后，新的图片来到以前，还是原来那个 */
  readonly source: Shown;
  readonly pictures: readonly PictureItem[];
  readonly total: number;
  /** 还有没取到的 */
  readonly hasMore: boolean;
  /** 新查询的第一张图片还没取到，屏幕上可能留着上次的结果 */
  readonly waitingForFirstPage: boolean;
  readonly status: PictureList['status'];
  readonly loadMore: () => void;
  readonly retry: () => void;
}

/** 在页面里用一个列表。没有取过就去取。给了几个时，前一个里一张图片也没有，才用下一个 */
export function usePictures<Shown extends Source>(...choices: readonly Shown[]): ShownPictures<Shown> {
  const { pictures, lists } = archive.use();
  const navigationType = useNavigationType();
  const isNothing = ({ key }: Shown) => lists.get(key)?.status === 'ready' && lists.get(key)?.total === 0;
  const source = choices.find((choice) => !isNothing(choice)) ?? choices[choices.length - 1];
  // 前面那些现在没有图片，以后也许有，所以重新取的时候也算上
  const inUse = choices.slice(0, choices.indexOf(source) + 1);
  const shownRef = useRef(source);
  const asked = lists.get(source.key) ?? NO_PICTURES;
  const isWaiting = asked.status === 'loading' && asked.ids.length === 0;
  if (!isWaiting || shownRef.current.mediaType !== source.mediaType) shownRef.current = source;
  const shown = shownRef.current;
  const list = lists.get(shown.key) ?? NO_PICTURES;

  // 点链接、切换格式从第一页重新取。返回、前进和刷新时保留原来的滚动位置和分页。
  const previousType = useRef(source.mediaType);
  useEffect(() => {
    const changed = previousType.current !== source.mediaType;
    previousType.current = source.mediaType;
    if (navigationType === 'PUSH' || (changed && navigationType === 'REPLACE')) {
      for (const each of inUse) void reload(each, each.first);
    }
  }, [source.mediaType]);

  // 没有取过，或者那以后换过账号、换过图片格式
  useEffect(() => {
    for (const each of inUse) {
      const now = archive.get().lists.get(each.key) ?? NO_PICTURES;
      if (now.turn !== accountTurn) void reload(each, Math.max(each.first, now.ids.length));
    }
  }, [inUse.map(({ key }) => [key, lists.get(key)?.turn]).join(), accountTurn]);

  return {
    source: shown,
    pictures: useMemo(() => list.ids.flatMap((id) => {
      const picture = pictures.get(id);
      if (shown.mediaType && (picture?.record.media_type ?? 'static') !== shown.mediaType) return [];
      return picture ?? [];
    }), [list.ids, pictures, shown.mediaType]),
    total: list.total,
    hasMore: list.cursor !== null,
    waitingForFirstPage: isWaiting,
    status: isWaiting ? 'loading' : list.status,
    loadMore: () => void loadMore(shown),
    retry: () => void (list.cursor ? loadMore(shown) : reload(shown, Math.max(shown.first, list.ids.length))),
  };
}

/** 一张图片，用在详情里。先显示已经知道的，再向接口要最新的。id 是 null 时，网址里的编号写错了 */
export function usePicture(id: number | null) {
  const { pictures } = archive.use();
  const [problem, setProblem] = useState<'missing' | 'failed' | null>(null);
  const [request, setRequest] = useState<{ recheck?: { from: number; turn: number } }>({});
  const rechecking = request.recheck?.from === id && request.recheck.turn === accountTurn;
  const [canonical, setCanonical] = useState<{
    from: number; record: MemeResponse; turn: number; request: typeof request;
  } | null>(null);
  const current = canonical?.from === id && canonical.turn === accountTurn ? canonical : null;
  const known = id === null ? undefined : pictures.get(current?.record.id ?? id);
  const changed = !!current && !!known && !sameMedia(current.record, known.record);

  // 新列表可能发现换图。若详情请求还在途中，先等它完成再判断，避免重复读取。
  useEffect(() => {
    if (changed && current?.request === request) setRequest({});
  }, [changed, current, request]);

  // img 的错误事件无法区分版本冲突和断网。保留封面，每次打开或手动重试只自动复查一次。
  function recheckMedia(manual = false) {
    if (!current?.record.media_revision || changed || current.request !== request || (rechecking && !manual)) return;
    const { from, turn } = current;
    setRequest(now => now === request ? { recheck: { from, turn } } : now);
  }

  useEffect(() => {
    if (id === null) return;
    setProblem(null);
    if (!rechecking) setCanonical(null);
    let isLate = false;
    const since = ++clock;
    const turn = accountTurn;
    api.detail(id).then(
      ({ data, liked_ids }) => {
        if (isLate || turn !== accountTurn) return;
        keepPage({ data: [data], liked_ids, total: 1, next_cursor: null }, since);
        setCanonical({ from: id, record: data, turn, request });
      },
      (error: unknown) => {
        if (isLate || turn !== accountTurn) return;
        if (isError(error, 'NOT_FOUND')) {
          // 后发的列表已看到同编号重新上架，需按新记录确认详情。
          if ((lastRead.get(id) ?? 0) > since) setRequest({});
          else setProblem('missing');
        } else if (rechecking) setCanonical(last => last && { ...last, request });
        else setProblem('failed');
      },
    );
    return () => {
      isLate = true; // 换了一张图片，或者换了账号
    };
  }, [id, request, accountTurn, rechecking]);

  const isMissing = id === null || problem === 'missing';
  return {
    picture: problem || isMissing ? undefined : known,
    confirmed: !problem && !!current && !changed,
    isMissing,
    hasFailed: problem === 'failed',
    retry: () => setRequest({}),
    recheckMedia,
  };
}

// ---------- 点赞 ----------

/** 点了还没有回音的赞。before 是接口上次说的，没有点成就变回去 */
interface Press {
  count: number;
  before: { readonly liked: boolean; readonly likes: number };
}
const presses = new Map<number, Press>();

function showLikes(id: number, { liked, likes }: Press['before'], likeNote?: string): void {
  const picture = archive.get().pictures.get(id);
  if (!picture) return;
  putPictures([describePicture({ ...picture.record, likes }, liked, likeNote)]);
  // 新点赞的排在个人主页的最前面。取消的先留在列表里，页面不会显示它，再点赞时还在原来的地方
  const likedList = archive.get().lists.get(LIKED);
  if (liked && likedList && !likedList.ids.includes(id)) {
    putList(LIKED, { ids: [id, ...likedList.ids], total: likedList.total + 1 });
  }
}

/** 按钮马上变，再告诉接口。接口按先后一个一个处理，所以连着点几下，最后和页面上的一样 */
async function setLiked(id: number, liked: boolean): Promise<void> {
  const picture = archive.get().pictures.get(id);
  if (!picture) return;
  const turn = accountTurn;
  const press = presses.get(id) ?? { count: 0, before: { liked: picture.liked, likes: picture.likes } };
  presses.set(id, press);
  press.count += 1;
  const count = press.count;
  const { before } = press;
  likesChangedAt.set(id, Infinity); // 等到回音以前，都以访客点的为准
  showLikes(id, { liked, likes: before.likes + Number(liked) - Number(before.liked) });

  let hasFailed = false;
  let wasMerged = false;
  try {
    press.before = (await asMember(api.setLiked(id, liked))).data;
  } catch (error) {
    if (isError(error, 'AUTH_REQUIRED') && getAccount() === null) askToLogIn(id);
    else {
      hasFailed = true;
      wasMerged = isError(error, 'MEME_MERGED');
    }
  }
  if (turn !== accountTurn || count !== press.count) return; // 换了账号，或者后面又点了一下

  presses.delete(id);
  const version = ++clock;
  likesChangedAt.set(id, version);
  showLikes(id, press.before, wasMerged ? '已合并，请刷新' : hasFailed ? '没有成功' : undefined);
  if (hasFailed) {
    window.setTimeout(() => {
      const current = archive.get().pictures.get(id);
      if (turn === accountTurn && likesChangedAt.get(id) === version && current?.likeNote) {
        putPictures([{ ...current, likeNote: null }]);
      }
    }, 1600);
  }
}

/** 点赞，再点一次取消。访客要先登录。刚打开网站、还没有问到是谁时，先点了再说 */
function toggleLiked(id: number): void {
  const picture = archive.get().pictures.get(id);
  if (getAccount() === null) askToLogIn(id);
  else if (picture) void setLiked(id, !picture.liked);
}

/** 访客点赞时去登录了。登录以后先看这个账号有没有点过，没有才点，不然会变成取消 */
export async function likeAfterLogin(id: number): Promise<void> {
  try {
    const turn = accountTurn;
    const since = ++clock;
    const { data, liked_ids } = await api.detail(id);
    if (turn !== accountTurn) return;
    keepPage({ data: [data], liked_ids, total: 1, next_cursor: null }, since);
    if (data.id === id && liked_ids.length === 0) await setLiked(id, true);
  } catch {
    // 图片已经移走，或者没有连上。回到页面以后，访客看得到有没有点上
  }
}

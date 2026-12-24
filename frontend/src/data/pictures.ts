// 全部图片，以及找图片的规则。每个页面都从这里拿图片。
// 接入 API 后，把这里的函数换成 docs/API.md 里的 /memes 和 /tags
import { getVisitor, toggleLiked } from './visitor';

export interface PictureRecord {
  readonly id: number;
  readonly title: string;
  readonly tag: string;
  readonly series: string;
  readonly likes: number;
  /** 图片大致的颜色（红, 绿, 蓝），用在图片载入之前和操作层上 */
  readonly tint: string;
  readonly width: number;
  readonly height: number;
}

export interface PictureItem extends PictureRecord {
  readonly code: string;
  readonly href: string;
  readonly src: string;
  readonly label: string;
  readonly liked: boolean;
  readonly likes: number;
  readonly heart: 'heart' | 'heart-filled';
  toggleLiked: () => void;
}

export interface PictureQuery {
  q?: string;
  tag?: string;
  series?: string;
  sort?: 'likes';
}

/** 分类页“趋势”里的话题。它的头像是 ids 里的第一张。fit 是头像放进圆圈的方式：contain 露出整只奶蛙，cover 填满圆圈 */
export interface Topic {
  readonly name: string;
  readonly ids: readonly number[];
  readonly fit: 'contain' | 'cover';
}

/** 分类页的合集，名字和图片的 series 一样，covers 是封面上的三张图片 */
export interface Collection {
  readonly name: string;
  readonly covers: readonly number[];
}

export interface TagCount {
  readonly name: string;
  readonly count: number;
}

// 40 张示例图片。文件名里的数字就是编号，比如 4 号是 /images/naiwa-04.webp
export const PICTURES: readonly PictureRecord[] = [
  { id: 3, title: '海边双笑奶蛙', tag: '经典', series: '经典原图', likes: 182, tint: '71, 69, 63', width: 800, height: 720 },
  { id: 4, title: '经典站立奶蛙', tag: '经典', series: '经典原图', likes: 128, tint: '92, 79, 50', width: 800, height: 1236 },
  { id: 5, title: '伦敦雨夜奶蛙', tag: '场景', series: '场景艺术', likes: 268, tint: '22, 27, 25', width: 776, height: 800 },
  { id: 6, title: '蛋形呆萌奶蛙', tag: '经典', series: '经典原图', likes: 154, tint: '95, 84, 59', width: 800, height: 782 },
  { id: 7, title: '愤怒模式奶蛙', tag: '形态', series: '形态变体', likes: 290, tint: '95, 38, 39', width: 298, height: 300 },
  { id: 8, title: '老鼠奶蛙', tag: '变身', series: '形态变体', likes: 148, tint: '93, 86, 57', width: 800, height: 789 },
  { id: 9, title: '叉腰生气奶蛙', tag: '表情', series: '抽象梗图', likes: 86, tint: '95, 79, 38', width: 800, height: 828 },
  { id: 10, title: '侧目凝视奶蛙', tag: '表情', series: '抽象梗图', likes: 164, tint: '89, 74, 42', width: 566, height: 385 },
  { id: 11, title: '虚空模式奶蛙', tag: '形态', series: '形态变体', likes: 340, tint: '41, 39, 62', width: 300, height: 300 },
  { id: 12, title: '密谋课桌奶蛙', tag: '表情', series: '抽象梗图', likes: 221, tint: '73, 63, 39', width: 400, height: 400 },
  { id: 13, title: '猫咪奶蛙', tag: '变身', series: '形态变体', likes: 204, tint: '91, 87, 55', width: 800, height: 764 },
  { id: 14, title: '惊鸿一瞥奶蛙', tag: '表情', series: '抽象梗图', likes: 318, tint: '88, 70, 34', width: 724, height: 800 },
  { id: 15, title: '圣诞红帽奶蛙', tag: '节日', series: '场景艺术', likes: 235, tint: '55, 35, 19', width: 800, height: 797 },
  { id: 16, title: '高空坠落大笑', tag: '表情', series: '抽象梗图', likes: 312, tint: '21, 31, 32', width: 800, height: 807 },
  { id: 17, title: '车窗emo奶蛙', tag: '表情', series: '场景艺术', likes: 195, tint: '32, 33, 27', width: 800, height: 794 },
  { id: 18, title: '惊恐抱头奶蛙', tag: '表情', series: '经典原图', likes: 289, tint: '94, 82, 58', width: 777, height: 800 },
  { id: 19, title: '忧郁模式奶蛙', tag: '形态', series: '形态变体', likes: 264, tint: '51, 76, 94', width: 300, height: 300 },
  { id: 20, title: '沙漠蛋奶蛙', tag: '场景', series: '场景艺术', likes: 188, tint: '45, 37, 25', width: 614, height: 800 },
  { id: 21, title: '温柔粉色奶蛙', tag: '表情', series: '形态变体', likes: 198, tint: '95, 59, 72', width: 800, height: 776 },
  { id: 22, title: '捧腹大笑奶蛙', tag: '经典', series: '经典原图', likes: 94, tint: '83, 74, 57', width: 800, height: 1061 },
  { id: 23, title: '死神形态奶蛙', tag: '形态', series: '形态变体', likes: 305, tint: '36, 35, 41', width: 300, height: 300 },
  { id: 24, title: '肌肉猛男奶蛙', tag: '表情', series: '经典原图', likes: 248, tint: '86, 69, 36', width: 800, height: 784 },
  { id: 25, title: '比心mua奶蛙', tag: '表情', series: '抽象梗图', likes: 272, tint: '98, 81, 42', width: 445, height: 468 },
  { id: 26, title: '狗狗奶蛙', tag: '变身', series: '形态变体', likes: 165, tint: '78, 72, 55', width: 800, height: 716 },
  { id: 27, title: '指指点点大笑', tag: '表情', series: '经典原图', likes: 276, tint: '80, 68, 46', width: 800, height: 838 },
  { id: 28, title: '正面呆萌奶蛙', tag: '经典', series: '经典原图', likes: 142, tint: '98, 89, 61', width: 800, height: 720 },
  { id: 29, title: '天使模式奶蛙', tag: '形态', series: '形态变体', likes: 214, tint: '94, 93, 89', width: 300, height: 300 },
  { id: 30, title: '奔跑张臂奶蛙', tag: '经典', series: '经典原图', likes: 176, tint: '94, 79, 54', width: 792, height: 800 },
  { id: 31, title: '战斗模式奶蛙', tag: '形态', series: '形态变体', likes: 256, tint: '90, 70, 51', width: 324, height: 324 },
  { id: 32, title: '公鸡奶蛙', tag: '变身', series: '形态变体', likes: 159, tint: '90, 80, 53', width: 800, height: 759 },
  { id: 42, title: '黑框眼镜奶蛙', tag: '日常', series: '抽象梗图', likes: 157, tint: '87, 70, 37', width: 800, height: 742 },
  { id: 43, title: '蒙娜丽莎奶蛙', tag: '艺术', series: '二创艺术', likes: 279, tint: '29, 24, 13', width: 717, height: 960 },
  { id: 44, title: '日落旷野奶蛙', tag: '场景', series: '场景艺术', likes: 139, tint: '68, 48, 30', width: 536, height: 960 },
  { id: 45, title: '抱臂站立奶蛙', tag: '经典', series: '经典原图', likes: 171, tint: '97, 81, 48', width: 800, height: 942 },
  { id: 46, title: '珍珠耳环奶蛙', tag: '艺术', series: '二创艺术', likes: 243, tint: '24, 21, 18', width: 717, height: 960 },
  { id: 47, title: '呐喊奶蛙', tag: '艺术', series: '二创艺术', likes: 286, tint: '60, 42, 26', width: 644, height: 960 },
  { id: 48, title: '云海漫步奶蛙', tag: '艺术', series: '二创艺术', likes: 192, tint: '57, 59, 61', width: 717, height: 960 },
  { id: 49, title: '维纳斯奶蛙', tag: '艺术', series: '二创艺术', likes: 118, tint: '57, 51, 37', width: 800, height: 598 },
  { id: 50, title: '睡莲奶蛙', tag: '艺术', series: '二创艺术', likes: 133, tint: '49, 56, 61', width: 717, height: 960 },
  { id: 51, title: '向日葵奶蛙', tag: '艺术', series: '二创艺术', likes: 208, tint: '81, 66, 20', width: 723, height: 960 },
];

// 上下两排。“全部图片”不挑图片，所以 ids 是空的
export const TREND_ROWS: readonly (readonly Topic[])[] = [
  [
    { name: '全部图片', ids: [], fit: 'contain' },
    { name: '经典站姿与日常', ids: [4, 28, 45, 42], fit: 'contain' },
    { name: '抽象表情与梗图', ids: [10, 14, 25, 9, 12], fit: 'cover' },
    { name: '伦敦雨夜与城市', ids: [5, 17], fit: 'cover' },
    { name: '天使与变身形态', ids: [29, 21, 19, 7, 11, 23, 31], fit: 'contain' },
    { name: '奔跑与跃起动作', ids: [30, 22, 16], fit: 'contain' },
    { name: '睡莲禅意与向日葵', ids: [50, 51], fit: 'cover' },
    { name: '震惊张嘴名场面', ids: [18, 47], fit: 'cover' },
    { name: '死神与魔法斗篷', ids: [23, 15, 48], fit: 'cover' },
  ],
  [
    { name: '海边双笑名场面', ids: [3], fit: 'cover' },
    { name: '肌肉与战斗模式', ids: [24, 31], fit: 'contain' },
    { name: '圣诞节日限定', ids: [15], fit: 'cover' },
    { name: '眼镜与奇幻变装', ids: [8, 42, 46, 43, 48], fit: 'contain' },
    { name: '沙漠与自然光影', ids: [20, 44], fit: 'cover' },
    { name: '叉腰抱臂与生气', ids: [9, 7, 45], fit: 'cover' },
    { name: '公鸡与动物联名', ids: [32, 8, 13, 26], fit: 'contain' },
    { name: '疑惑歪头与暗中观察', ids: [14, 10, 12], fit: 'cover' },
    { name: '星夜漫步与池塘', ids: [48, 50, 11], fit: 'cover' },
  ],
];

export const COLLECTIONS: readonly Collection[] = [
  { name: '经典原图', covers: [28, 22, 3] },
  { name: '抽象梗图', covers: [10, 25, 42] },
  { name: '二创艺术', covers: [43, 47, 50] },
  { name: '形态变体', covers: [29, 11, 23] },
  { name: '场景艺术', covers: [5, 15, 44] },
];

export const codeOf = (id: number): string => 'NW-' + String(id).padStart(6, '0');

export function describePicture(picture: PictureRecord): PictureItem {
  const liked = getVisitor().liked.includes(picture.id);
  const code = codeOf(picture.id);
  return {
    ...picture,
    code,
    href: '#' + code,
    src: `/images/naiwa-${String(picture.id).padStart(2, '0')}.webp`,
    label: picture.title + ' ' + picture.tag + (liked ? '，已点赞' : ''),
    liked,
    likes: picture.likes + (liked ? 1 : 0),
    heart: liked ? 'heart-filled' : 'heart',
    toggleLiked: () => toggleLiked(picture.id),
  };
}

// 全角换成半角，大写换成小写，标点换成空格：'＃ＥＭＯ！' 变成 ' emo '
function normalize(text: string): string {
  return text.normalize('NFKC').toLowerCase().replace(/[\p{P}\p{Sm}\s]+/gu, ' ');
}

// 每张图片都是奶蛙表情包，都有编号，所以搜索时不看这些词
const COMMON_WORDS = /奶蛙|表情包|图片|编号|第|号|\bno\b/g;

// 数字按编号找，其他文字在标题、标签和系列里找，几个词要同时符合。
// API 没有标题，也不会把文字拆成几个词，所以接入以后能找到的会变少，见 docs/API.md 里的 q
function matches(picture: PictureRecord, q: string): boolean {
  const code = codeOf(picture.id);
  const text = normalize([code, picture.title, picture.tag, picture.series].join(' '));
  return normalize(q)
    .replace(COMMON_WORDS, ' ')
    .split(' ')
    .every((word) => {
      // 15、nw15 和 no15 都是编号。“第 15 号”到这里只剩 15
      const digits = /^(?:nw|no)?(\d+)$/.exec(word)?.[1];
      if (!digits) return text.includes(word);
      // 后一半是 NW-00001 这样还没打完的编号
      return Number(digits) === picture.id || code.startsWith('NW-' + digits);
    });
}

/** 话题和标签的用法一样，在网址里都是 ?tag= */
function hasTag(picture: PictureRecord, name: string): boolean {
  const topic = TREND_ROWS.flat().find((other) => other.name === name);
  return picture.tag === name || !!topic?.ids.includes(picture.id);
}

// 排名不算访客自己的赞，不然点一下赞，图片就会在手指下面换位置
export function listPictures({ q = '', tag, series, sort }: PictureQuery = {}): PictureItem[] {
  const found = PICTURES.filter(
    (picture) => matches(picture, q) && (!tag || hasTag(picture, tag)) && (!series || picture.series === series),
  );
  if (sort === 'likes') found.sort((a, b) => b.likes - a.likes);
  return found.map(describePicture);
}

// 找不到时，从末尾一个字一个字去掉再找，至少留两个汉字，所以“圣诞节”也能找到“圣诞”的图片。
// word 是最后用来找的词
export function searchPictures(q: string): { pictures: PictureItem[]; word: string } {
  const pictures = listPictures({ q });
  const shorter = q.slice(0, -1);
  const canShorten = /^\p{Script=Han}{2,}$/u.test(shorter.replace(COMMON_WORDS, ''));
  return pictures.length === 0 && canShorten ? searchPictures(shorter) : { pictures, word: q };
}

export function findPicture(id: number): PictureItem | undefined {
  const record = PICTURES.find((picture) => picture.id === id);
  return record && describePicture(record);
}

// 先是同一系列的，再是同一标签的，然后按点赞数从多到少，取三张
export function relatedPictures(picture: PictureRecord): PictureItem[] {
  const closeness = (other: PictureItem) =>
    (other.series === picture.series ? 2 : 0) + (other.tag === picture.tag ? 1 : 0);
  return listPictures({ sort: 'likes' })
    .filter((other) => other.id !== picture.id)
    .sort((a, b) => closeness(b) - closeness(a))
    .slice(0, 3);
}

export function listTags(): TagCount[] {
  const counts: Record<string, number> = {};
  for (const { tag } of PICTURES) counts[tag] = (counts[tag] ?? 0) + 1;
  return Object.entries(counts)
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count);
}

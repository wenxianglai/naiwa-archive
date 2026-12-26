// 搜索框里的文字怎么变成接口的查询。接口里，纯数字是编号，其他文字要整个出现在某个标签或系列的名字里。
// 访客会写“第 15 号”“经典 奔跑”“圣诞节快乐”，所以先在这里换成接口找得到的。
// 原话也给接口，放在 ask 里。后端开着搜索模型的话，图里看得出这个意思的图片排在最前面
import type { Search } from '../../naiwa';
import type { PictureItem } from './pictures';

export interface SearchPlan {
  /** 给接口的查询。空的表示全部图片 */
  readonly search: Pick<Search, 'q' | 'tag' | 'ask'>;
  /** 实际搜索的词。和访客写的不一样时，页面要告诉他 */
  readonly word: string;
}

/** 图库里有的标签和系列 */
interface KnownNames {
  readonly tags: readonly { readonly name: string }[];
  readonly series: readonly { readonly name: string }[];
}

// 全角换成半角，大写换成小写：'ＥＭＯ' 变成 'emo'
const simplify = (text: string): string => text.normalize('NFKC').toLowerCase().trim();

// 每张图片都是奶蛙表情包，都有编号，所以搜索时不看这些词
const COMMON_WORDS = /奶蛙|表情包|图片|编号|第|号|\bno\b/g;

export function planSearch(text: string, { tags, series }: KnownNames): SearchPlan {
  const plan = (search: SearchPlan['search'], word = text): SearchPlan => ({ search, word });
  const allNames = [...tags, ...series].map(({ name }) => simplify(name));
  const isInName = (word: string) => allNames.some((name) => name.includes(word));

  const typed = simplify(text).slice(0, 80); // 接口最多收 80 个字
  const words = typed
    .replace(/[\p{P}\p{Sm}\s]+/gu, ' ')
    .replace(COMMON_WORDS, ' ')
    .split(' ')
    .filter(Boolean);
  if (words.length === 0) return plan({});

  // NW-000015、nw15 和“第 15 号”都是编号 15。标点已经换成空格，所以 NW-000015 是两个词
  const number = /^(?:nw ?)?(\d+)$/.exec(words.join(' '))?.[1];
  if (number) return plan({ q: number });

  const ask = typed;
  if (isInName(typed)) return plan({ ask, q: typed });

  // 几个词要同时符合。接口只能同时查几个标签，所以对得上一个标签的当作标签，剩下的合成一个词
  if (words.length > 1) {
    const tagOf = (word: string): string | undefined => {
      const fits = tags.filter(({ name }) => simplify(name).includes(word));
      return (fits.find(({ name }) => simplify(name) === word) ?? (fits.length === 1 ? fits[0] : undefined))?.name;
    };
    const chosen = [...new Set(words.flatMap((word) => tagOf(word) ?? []))].slice(0, 10);
    const rest = words.filter((word) => !tagOf(word)).join(' ');
    return plan({ ask, tag: chosen, q: rest || undefined });
  }

  const [word] = words;
  if (isInName(word)) return plan({ ask, q: word });
  // 找不到时，从末尾一个字一个字去掉，至少留两个汉字，所以“圣诞节快乐”也能找到“圣诞”的图片
  for (let shorter = word.slice(0, -1); /^\p{Script=Han}{2,}$/u.test(shorter); shorter = shorter.slice(0, -1)) {
    if (isInName(shorter)) return plan({ ask, q: shorter }, shorter);
  }
  return plan({ ask, q: word });
}

/** 在已经取到的图片里搜索，规则和接口的一样 */
export function searchIn(pictures: readonly PictureItem[], text: string) {
  const known = (names: readonly string[]) => [...new Set(names)].map((name) => ({ name }));
  const { search, word } = planSearch(text, {
    tags: known(pictures.flatMap(({ tags }) => tags)),
    series: known(pictures.flatMap(({ series }) => series ?? [])),
  });
  const { q = '', tag = [] } = search;
  const isNumber = /^\d+$/.test(q);
  const found = pictures.filter(({ id, tags, series }) => {
    if (isNumber) return id === Number(q);
    return (
      tag.every((name) => tags.includes(name)) &&
      [...tags, series ?? ''].some((name) => simplify(name).includes(q))
    );
  });
  return { found, word };
}

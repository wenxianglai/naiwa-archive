// 五个算法。前四个问网站的接口，看它给的和这里自己算的是不是一样，最后一个在临时图库里试着收录。
// 规则和 backend/app/services/archive.py 里的一样，那里改了，这里也要改，不然会说它有问题。
import { useEffect, useEffectEvent, useState } from 'react';
import type { FoundPage, ImportStep, Picture } from '../../data/api';
import { api } from '../../data/api';
import { pictures } from '../../data/library';
import { codeOf } from '../../format';
import { reasonOf } from './calls';
import type { State } from './Mark';
import type { Round } from './useCalls';

/** 一个算法答应的一件事，做到了没有 */
interface Check {
  readonly text: string;
  readonly state: State;
}

export interface Outcome<Data> {
  readonly checks: readonly Check[];
  /** 没有测成时是 null，checks 里说为什么 */
  readonly data: Data | null;
}

const check = (text: string, isKept: boolean): Check => ({ text, state: isKept ? 'ok' : 'down' });
const NOT_TESTED = { checks: [{ text: '连不上网站，所以没有测', state: 'skip' }], data: null } as const;

export function stateOfChecks(outcome: Outcome<unknown> | null): State {
  if (!outcome) return 'skip';
  return outcome.checks.find(({ state }) => state !== 'ok')?.state ?? 'ok';
}

/**
 * 一个算法现在的结果，还没有测过时是 null。
 * 接口每测完一轮，还有 question 变了，就再测一次。同一轮换问题时，等新结果期间还显示旧的
 */
export function useOutcome<Data>(
  test: () => Promise<Outcome<Data>>,
  round: Round | null,
  question?: unknown,
): Outcome<Data> | null {
  const [result, setResult] = useState<{ round: Round; outcome: Outcome<Data> } | null>(null);
  const testNow = useEffectEvent(test);

  useEffect(() => {
    if (round?.status !== 'complete') return;
    let isOver = false;
    testNow()
      .catch((error: Error) => ({ checks: [check(error.message, false)], data: null }))
      .then((next) => {
        if (!isOver) setResult({ round, outcome: next });
      });
    return () => {
      isOver = true;
    };
  }, [round, question]);

  return result?.round === round ? result.outcome : null;
}

/** 要问网站的算法。lookAgain 看看网站还在不在，再读一次图库，返回能不能再测 */
export function useWebsiteOutcome<Data>(
  test: () => Promise<Outcome<Data>>,
  { round, lookAgain }: { readonly round: Round | null; readonly lookAgain: () => Promise<boolean> },
  question?: unknown,
): Outcome<Data> | null {
  async function testTwice(): Promise<Outcome<Data>> {
    const first = await test().catch(() => null);
    if (first && stateOfChecks(first) === 'ok') return first;
    // 访客一直在点赞，图片也可能刚刚下架，所以读到新的图库以后还是不对，才算有问题
    return (await lookAgain()) ? test() : NOT_TESTED;
  }
  return useOutcome(testTwice, round, question);
}

/* ---------- 规则 ---------- */

const isSameSeries = (a: Picture, b: Picture) => a.series !== null && a.series === b.series;
export const commonTags = (a: Picture, b: Picture) => a.tag.filter((name) => b.tag.includes(name)).length;

const newestFirst = (a: Picture, b: Picture) => b.id - a.id;
const mostLikedFirst = (a: Picture, b: Picture) => b.likes - a.likes || newestFirst(a, b);
const sameSeriesFirst = (source: Picture) => (a: Picture, b: Picture) =>
  Number(isSameSeries(b, source)) - Number(isSameSeries(a, source));

function relatedTo(source: Picture, online: readonly Picture[]): readonly Picture[] {
  return online
    .filter((picture) => picture !== source && (isSameSeries(picture, source) || commonTags(picture, source) > 0))
    .sort(
      (a, b) =>
        sameSeriesFirst(source)(a, b) ||
        commonTags(b, source) - commonTags(a, source) ||
        mostLikedFirst(a, b),
    );
}

/**
 * 数字是编号，要一模一样。别的是图片、标签和合集的名字里的一段，不分大小写。
 * SQLite 只会改英文字母的大小写，所以示例图库里有名字用了 É 这样的字母时，网站搜不到，这里会说有问题
 */
function matches({ id, name, tag, series }: Picture, text: string): boolean {
  if (/^\d+$/.test(text)) return id === Number(text);
  return [name ?? '', series ?? '', ...tag].some((word) => word.toLowerCase().includes(text.toLowerCase()));
}

/* ---------- 测 ---------- */

/** 展示中的图片，新的在前 */
const picturesOnline = () => pictures.get().filter(({ deleted }) => !deleted).sort(newestFirst);

/** 当作访客，向网站要一页图片 */
async function ask(path: string, query: Readonly<Record<string, string>>): Promise<FoundPage> {
  const answer = await api.call(`${path}?${new URLSearchParams(query)}`);
  if (answer.code !== 200) throw new Error(reasonOf(path, answer));
  return answer.body as FoundPage;
}

/** 网站给的图片，资料从图库里拿 */
function picturesIn({ data }: FoundPage, online: readonly Picture[]): readonly Picture[] {
  return data.map(({ id }) => {
    const picture = online.find((entry) => entry.id === id);
    if (!picture) throw new Error(`网站给了 ${codeOf(id)}，但是它没有在展示。网站用的可能是另一个图库`);
    return picture;
  });
}

const isSameList = (found: readonly Picture[], expected: readonly Picture[]) =>
  found.length === expected.length && found.every((picture, index) => picture === expected[index]);

const isInOrder = (found: readonly Picture[], compare: (a: Picture, b: Picture) => number) =>
  found.every((picture, index) => index === 0 || compare(found[index - 1], picture) <= 0);

export interface Related {
  readonly source: Picture;
  readonly found: readonly (Picture & { readonly isSameSeries: boolean; readonly common: number })[];
}

export async function testRelated(id: number): Promise<Outcome<Related>> {
  const [page, similar] = await Promise.all([ask(`/memes/${id}/related`, { limit: '10' }), api.similarTo(id)]);
  const online = picturesOnline();
  const source = online.find((picture) => picture.id === id)!;
  const found = picturesIn(page, online);
  const alike = similar.flatMap((other) => online.find((picture) => picture.id === other) ?? []);
  const isByLooks = alike.length > 0; // 没有比较过的图片，按合集和标签找
  const expected = isByLooks ? alike : relatedTo(source, online);
  const isExpected = isSameList(found, expected.slice(0, 10));
  return {
    checks: [
      ...(isByLooks
        ? [check('最像的在前', isExpected)]
        : [
            check('同合集排在前面', isInOrder(found, sameSeriesFirst(source))),
            check('相同标签多的在前', isExpected),
          ]),
      check('没有推荐自己', !found.includes(source)),
      check('数量对得上', page.total === expected.length),
    ],
    data: {
      source,
      found: found.map((picture) => ({
        ...picture,
        isSameSeries: isSameSeries(picture, source),
        common: commonTags(picture, source),
      })),
    },
  };
}

export interface Filter {
  readonly text: string;
  readonly series: string | null;
  readonly tag: string | null;
}

export interface Searched {
  readonly online: readonly Picture[];
  /** 加上一个条件以后，还剩几张 */
  readonly steps: readonly { readonly name: string; readonly left: number }[];
  /** 符合条件的图片的编号 */
  readonly matching: ReadonlySet<number>;
}

const MOST = 50; // 接口一次最多给这么多张

/** 没有写关键词时试这几个：图片、合集和标签的名字的前两个字，一个编号，还有在数据库里有特别意思的 % 和 _ */
function sampleWords(online: readonly Picture[]): readonly string[] {
  const names = [
    online.find(({ name }) => name)?.name,
    online.find(({ series }) => series)?.series,
    online.find(({ tag }) => tag.length > 0)?.tag[0],
  ];
  const starts = names.flatMap((name) => (name ? [[...name].slice(0, 2).join('').trim()] : []));
  return [...starts, String(online[0].id), '%', '_'];
}

async function isFound(word: string, online: readonly Picture[]): Promise<boolean> {
  const page = await ask('/memes', { q: word, limit: String(MOST) });
  const expected = online.filter((picture) => matches(picture, word));
  return page.total === expected.length && picturesIn(page, online).every((picture) => expected.includes(picture));
}

export async function testSearch({ text, series, tag }: Filter): Promise<Outcome<Searched>> {
  const online = picturesOnline();
  const term = text.trim();
  const words = term ? [term] : sampleWords(online);
  const [page, ...areFound] = await Promise.all([
    ask('/memes', {
      limit: String(MOST),
      ...(term && { q: term }),
      ...(series !== null && { series }),
      ...(tag !== null && { tag }),
    }),
    ...words.map((word) => isFound(word, online)),
  ]);

  const found = picturesIn(page, online);
  const inSeries = online.filter((picture) => series === null || picture.series === series);
  const withTag = inSeries.filter((picture) => tag === null || picture.tag.includes(tag));
  const expected = withTag.filter((picture) => !term || matches(picture, term));
  return {
    checks: [
      check('每张都符合条件', found.every((picture) => expected.includes(picture))),
      check('数量对得上', page.total === expected.length),
      check('新的在前', isSameList(found, expected.slice(0, MOST))),
      check('关键词搜得对', !areFound.includes(false)),
    ],
    data: {
      online,
      steps: [
        { name: '全部', left: online.length },
        { name: '合集', left: inSeries.length },
        { name: '标签', left: withTag.length },
        { name: '关键词', left: expected.length },
      ],
      matching: new Set(expected.map(({ id }) => id)),
    },
  };
}

export async function testRanking(): Promise<Outcome<readonly Picture[]>> {
  const page = await ask('/memes', { sort: 'likes', limit: '10' });
  const online = picturesOnline();
  const found = picturesIn(page, online);
  const expected = [...online].sort(mostLikedFirst).slice(0, 10);
  return {
    checks: [
      check('点赞从高到低', expected.every(({ likes }, index) => likes === found[index]?.likes)),
      check('同票时新的在前', isSameList(found, expected)),
      check('数量对得上', page.total === online.length),
    ],
    data: found,
  };
}

export interface ListPage {
  readonly pictures: readonly Picture[];
  /** 下一页从哪里开始，最后一页是 null */
  readonly cursor: string | null;
}

const MOST_PAGES = 6;

export async function testPaging(perPage: number): Promise<Outcome<readonly ListPage[]>> {
  const online = picturesOnline();
  const pages: (ListPage & { readonly total: number })[] = [];
  let cursor: string | null = null;
  do {
    const page: FoundPage = await ask('/memes', { limit: String(perPage), ...(cursor && { cursor }) });
    cursor = page.next_cursor;
    pages.push({ pictures: picturesIn(page, online), cursor, total: page.total });
  } while (cursor && pages.length < MOST_PAGES);

  const found = pages.flatMap((page) => page.pictures);
  const expected = online.slice(0, MOST_PAGES * perPage);
  const hasMore = online.length > expected.length;
  const isWholeList = pages.length === Math.ceil(expected.length / perPage) && (cursor !== null) === hasMore;
  return {
    checks: [
      check('没有重复', new Set(found).size === found.length),
      check(hasMore ? `前 ${MOST_PAGES} 页没有漏掉` : '没有漏掉', expected.every((picture) => found.includes(picture))),
      check('新的在前', isInOrder(found, newestFirst)),
      check('数量对得上', isWholeList && pages.every(({ total }) => total === online.length)),
    ],
    data: pages,
  };
}

const STEPS: readonly { readonly step: ImportStep; readonly name: string }[] = [
  { step: 'hash', name: '算指纹' },
  { step: 'lookup', name: '查重' },
  { step: 'decode', name: '解码' },
  { step: 'previews', name: '做缩略图' },
  { step: 'lock', name: '排队' },
  { step: 'labels', name: '写标签' },
  { step: 'files', name: '存文件' },
  { step: 'commit', name: '提交' },
];

export interface TimedStep {
  readonly name: string;
  readonly ms: number;
  readonly state: State;
}

export async function testImport(): Promise<Outcome<readonly TimedStep[]>> {
  const { checks, damaged, steps } = await api.testImport();
  // 硬盘写不进去时，收录停在“存文件”，后面的不会再做
  const stop = checks.disk ? STEPS.length : STEPS.findIndex(({ step }) => step === 'files');
  return {
    checks: [
      ...(checks.disk ? [] : [check('硬盘写不进去', false)]),
      ...damaged.map((id) => check(`${codeOf(id)} 的原图不见了，或者文件坏了`, false)),
      check('重复图片会拦住', checks.duplicate),
      check('320 和 640 都生成了', checks.previews),
      check('失败会退回', checks.undone),
    ],
    data: STEPS.map(({ step, name }, index) => ({
      name,
      ms: steps[step],
      state: index < stop ? 'ok' : index === stop ? 'down' : 'skip',
    })),
  };
}

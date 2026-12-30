// 测网站的接口。请求由后台的服务器去发，浏览器自己发的话，测登录时会换掉你在网站上的登录。
import { useEffect, useEffectEvent, useRef, useState } from 'react';
import type { Answer, Website } from '../../data/api';
import { api } from '../../data/api';
import { readLibrary } from '../../data/library';
import { attempt } from '../../messages';
import type { Call, Options } from './calls';
import { CALLS, pathOf, saveRuns, wayOf } from './calls';

/** 一个接口最后一次的回答 */
export interface KeptAnswer extends Answer {
  /** 问的时候选着什么。用户后来可能又换了一张图片 */
  readonly asked: Options;
}

type Answers = Readonly<Partial<Record<string, KeptAnswer>>>;

export type Round = { readonly id: number } & (
  | { readonly status: 'testing' }
  | { readonly status: 'complete'; readonly at: number }
  | { readonly status: 'interrupted'; readonly isRunning: boolean }
);

/** 打开页面时全部测一轮。website 每换成新的一份，就再测一轮 */
export function useCalls(website: Website, options: Options) {
  const [answers, setAnswers] = useState<Answers>({});
  const [waiting, setWaiting] = useState<readonly string[]>([]); // 这一轮还没有测到的接口
  const [round, setRound] = useState<Round>({ id: 0, status: 'testing' });
  const current = useRef(0);
  const isTesting = useRef(false);
  const isOpen = useRef(false); // 用户还在这个页面上
  const looking = useRef<Promise<boolean> | null>(null);

  const { picture, avatar } = options;
  const wayFor = (call: Call) => wayOf(call, website.writes, avatar);
  const testable = CALLS.filter((call) => wayFor(call) !== 'never');

  function startRound() {
    const id = ++current.current;
    setRound({ id, status: 'testing' });
    setAnswers({});
    looking.current = null;
    return id;
  }

  function isCurrent(id: number) {
    return isOpen.current && id === current.current;
  }

  async function refresh(read: () => Promise<void>) {
    if (isTesting.current) return;
    const id = startRound();
    try {
      await read();
    } catch (error) {
      if (isCurrent(id)) setRound({ id, status: 'interrupted', isRunning: website.running });
      throw error;
    }
  }

  /** 没有回答时，看看是不是整个网站都停了 */
  async function isGone(id: number): Promise<boolean> {
    if ((await api.website()).running) return false;
    if (isCurrent(id)) setRound({ id, status: 'interrupted', isRunning: false });
    return true;
  }

  /** 用测试账号测的，每次都一起测。返回要不要接着测下一个：网站停了，或者用户去了别的页面，就不用了 */
  async function testOne(call: Call, id = round.id): Promise<boolean> {
    try {
      const found =
        wayFor(call) === 'account'
          ? await api.callWithAccount(picture, avatar)
          : { [call.id]: await api.call(pathOf(call, options)) };
      const kept = Object.fromEntries(Object.entries(found).map(([key, answer]) => [
        key, { ...answer, ms: Math.max(1, Math.round(answer.ms)), asked: options },
      ]));
      if (!isCurrent(id)) return false;
      saveRuns(kept);
      setAnswers((now) => ({ ...now, ...kept }));
      const isSilent = Object.values(found).some(({ code }) => code === 0);
      if (isSilent && (await isGone(id))) return false;
    } catch (error) {
      if (isCurrent(id)) throw error;
    }
    return isCurrent(id);
  }

  /** 一个一个地测，不然它们会互相拖慢 */
  async function testInOrder(id: number): Promise<boolean> {
    setWaiting(testable.map(({ id }) => id));
    for (const call of testable.filter((entry) => wayFor(entry) === 'visitor')) {
      if (!(await testOne(call, id))) return false;
      setWaiting((rest) => rest.filter((id) => id !== call.id));
    }
    const withAccount = testable.find((call) => wayFor(call) === 'account');
    return !withAccount || testOne(withAccount, id);
  }

  async function testAll() {
    if (isTesting.current) return; // 上一轮还没有测完
    const id = startRound();
    if (!website.running) {
      setRound({ id, status: 'interrupted', isRunning: false });
      return;
    }
    isTesting.current = true;
    try {
      if (await testInOrder(id)) {
        const at = Date.now();
        setRound((now) => now.id === id && now.status === 'testing' ? { id, status: 'complete', at } : now);
      }
    } catch (error) {
      if (isCurrent(id)) setRound({ id, status: 'interrupted', isRunning: true });
      throw error;
    } finally {
      isTesting.current = false;
      setWaiting([]);
    }
  }

  const testNow = useEffectEvent(testAll);
  useEffect(() => {
    isOpen.current = true;
    void attempt(() => testNow());
    return () => {
      isOpen.current = false;
    };
  }, [website]);

  /** 有算法不对时，看看网站还在不在，再读一次图库。几个算法一起不对时，只做一次。返回能不能再测 */
  function lookAgain(): Promise<boolean> {
    if (!isCurrent(round.id)) return Promise.resolve(false);
    looking.current ??= Promise.all([isGone(round.id), readLibrary()])
      .then(([gone]) => !gone && isCurrent(round.id))
      .finally(() => {
        if (isCurrent(round.id)) looking.current = null;
      });
    return looking.current;
  }

  const isRunning = round.status === 'interrupted' ? round.isRunning : website.running;
  return { answers, isRunning, waiting, total: testable.length, round, testOne, lookAgain, refresh };
}

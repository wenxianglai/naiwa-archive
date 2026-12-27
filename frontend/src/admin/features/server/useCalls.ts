// 测网站的接口。请求由后台的服务器去发，浏览器自己发的话，测登录时会换掉你在网站上的登录。
import { useEffect, useEffectEvent, useRef, useState } from 'react';
import type { Answer, Website } from '../../data/api';
import { api } from '../../data/api';
import { readLibrary } from '../../data/library';
import { attempt } from '../../messages';
import type { Call, Options } from './calls';
import { CALLS, pathOf, saveRuns, saveTime, wayOf } from './calls';

/** 一个接口最后一次的回答 */
export interface KeptAnswer extends Answer {
  /** 问的时候选着什么。用户后来可能又换了一张图片 */
  readonly asked: Options;
}

type Answers = Readonly<Partial<Record<string, KeptAnswer>>>;

/** 测完的一轮。每一轮都是新的一份，算法看到它换了，就再测一次 */
export interface Round {
  /** 测完的时候网站在不在 */
  readonly isRunning: boolean;
}

const NO_ANSWER: Answer = { code: 0, ms: 0, body: null };

/** 打开页面时全部测一轮。website 每换成新的一份，就再测一轮 */
export function useCalls(website: Website, options: Options) {
  const [answers, setAnswers] = useState<Answers>({});
  const [isRunning, setIsRunning] = useState(website.running);
  const [waiting, setWaiting] = useState<readonly string[]>([]); // 这一轮还没有测到的接口
  const [round, setRound] = useState<Round | null>(null); // 还没有测完第一轮时是 null
  const isTesting = useRef(false);
  const isOpen = useRef(false); // 用户还在这个页面上
  const looking = useRef<Promise<boolean> | null>(null);

  const { picture, avatar } = options;
  const wayFor = (call: Call) => wayOf(call, website.writes, avatar);
  const testable = CALLS.filter((call) => wayFor(call) !== 'never');

  function keep(found: Readonly<Record<string, Answer>>) {
    saveRuns(found);
    const kept = Object.entries(found).map(([id, answer]) => [id, { ...answer, asked: options }] as const);
    setAnswers((now) => ({ ...now, ...Object.fromEntries(kept) }));
  }

  /** 网站不在，所以能测的接口都连不上 */
  function giveUp() {
    keep(Object.fromEntries(testable.map(({ id }) => [id, NO_ANSWER])));
    saveTime();
    setIsRunning(false);
    setRound({ isRunning: false });
  }

  /** 没有回答时，看看是不是整个网站都停了 */
  async function isGone(): Promise<boolean> {
    if ((await api.website()).running) return false;
    giveUp();
    return true;
  }

  /** 用测试账号测的，每次都一起测。返回要不要接着测下一个：网站停了，或者用户去了别的页面，就不用了 */
  async function testOne(call: Call): Promise<boolean> {
    try {
      const found =
        wayFor(call) === 'account'
          ? await api.callWithAccount(picture, avatar)
          : { [call.id]: await api.call(pathOf(call, options)) };
      const isSilent = Object.values(found).some(({ code }) => code === 0);
      if (isSilent && (await isGone())) return false;
      keep(found);
    } catch (error) {
      if (isOpen.current) throw error;
    }
    return isOpen.current;
  }

  /** 一个一个地测，不然它们会互相拖慢 */
  async function testInOrder(): Promise<boolean> {
    setWaiting(testable.map(({ id }) => id));
    for (const call of testable.filter((entry) => wayFor(entry) === 'visitor')) {
      if (!(await testOne(call))) return false;
      setWaiting((rest) => rest.filter((id) => id !== call.id));
    }
    saveTime(); // 网站一分钟里只让登录几次，所以下面这一步可能不成
    const withAccount = testable.find((call) => wayFor(call) === 'account');
    return !withAccount || testOne(withAccount);
  }

  async function testAll() {
    if (isTesting.current) return; // 上一轮还没有测完
    if (!website.running) return giveUp();
    isTesting.current = true;
    setIsRunning(true);
    let isDone = true;
    try {
      isDone = await testInOrder();
    } finally {
      isTesting.current = false;
      setWaiting([]);
      if (isDone) setRound({ isRunning: true });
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
    looking.current ??= Promise.all([isGone(), readLibrary()])
      .then(([gone]) => !gone)
      .finally(() => {
        looking.current = null;
      });
    return looking.current;
  }

  return { answers, isRunning, waiting, total: testable.length, round, testOne, lookAgain };
}

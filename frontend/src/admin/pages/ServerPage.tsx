// 服务器：网站的接口通不通，算法有没有做到该做的事。
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { useSearchParams } from 'react-router-dom';
import { revealInPage } from '../../scrollMotion';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { Progress } from '../components/Progress';
import type { Health, Picture } from '../data/api';
import { api } from '../data/api';
import { pictures, readLibrary } from '../data/library';
import type { Filter } from '../features/server/algorithms';
import {
  stateOfChecks,
  testImport,
  testPaging,
  testRanking,
  testRelated,
  testSearch,
  useOutcome,
  useWebsiteOutcome,
} from '../features/server/algorithms';
import { CallPanel } from '../features/server/CallPanel';
import type { Call, Options } from '../features/server/calls';
import { CALLS, stateOf, tests, wayOf } from '../features/server/calls';
import { CallTiles } from '../features/server/CallTiles';
import { HealthPanel } from '../features/server/HealthPanel';
import { GrowthChart } from '../features/server/GrowthChart';
import { ImportSteps, milliseconds, totalOf } from '../features/server/ImportSteps';
import type { State } from '../features/server/Mark';
import { Mark } from '../features/server/Mark';
import { PagingList } from '../features/server/PagingList';
import { RankingChart } from '../features/server/RankingChart';
import { RelatedChart } from '../features/server/RelatedChart';
import { commonNames, SearchForm, SearchFunnel } from '../features/server/SearchFunnel';
import { useCalls } from '../features/server/useCalls';
import { timeOf } from '../format';
import { useTitle } from '../hooks';
import { useCollectionMotion } from '../useCollectionMotion';

const ALGORITHMS = [
  { id: 'related', name: '相关奶蛙' },
  { id: 'search', name: '搜索' },
  { id: 'rank', name: '排行' },
  { id: 'paging', name: '翻页' },
  { id: 'import', name: '入库' },
] as const;

const PAGE_SIZES = [5, 10, 20];

interface ServerData {
  readonly website: Health;
  readonly libraryReady: boolean;
  /** 第一个能选的官方头像，没有时是 null */
  readonly avatar: number | null;
}

async function readServer(): Promise<ServerData> {
  // readLibrary 不返回什么，它读好的图片在 data/library.ts 里
  const [website, [avatars, library]] = await Promise.all([
    api.health(),
    Promise.allSettled([api.avatars(), readLibrary()]),
  ]);
  return {
    website,
    libraryReady: library.status === 'fulfilled',
    avatar: avatars.status === 'fulfilled' ? avatars.value.find(({ active }) => active)?.id ?? null : null,
  };
}

export function ServerPage() {
  useTitle('服务器');
  return <PageData read={readServer} skeleton="server">{(data) => <Server opened={data} />}</PageData>;
}

function Server({ opened }: { readonly opened: ServerData }) {
  const [server, setServer] = useState(opened);
  const online = pictures.use().filter(({ deleted }) => !deleted);
  // 图片和头像可能在别的窗口改过，网站也可能停了或者刚刚启动，所以每一轮都重新读
  const testAll = async () => setServer(await readServer());
  if (server.libraryReady && online.length > 0 && server.website.running) {
    return <ServerTests {...server} online={online} onTestAll={testAll} />;
  }
  const problem = !server.website.running
    ? '公开 API 检查失败'
    : !server.libraryReady
      ? '后台无法读取图库'
      : '图库还没有在架图片';
  const state = server.website.running && server.libraryReady ? 'skip' : 'down';
  return (
    <main className="page page-server">
      <div className="top">
        <h1 className="title-large">服务器</h1>
        <PressButton className="button button-small when" onPress={testAll}>重新检查</PressButton>
      </div>
      <section className="verdict" aria-label="现在的情况" data-state={state}>
        <Mark state={state} />
        <div role="status">
          <h2>{problem}</h2>
          <p className="muted">{state === 'skip' ? '收录图片后即可测试接口和算法' : '已暂停接口和算法测试'}</p>
        </div>
        <div className="summary">
          <div className="states" aria-hidden="true">
            {CALLS.map(({ id }) => <i key={id} data-state="skip" />)}
          </div>
          <p>
            <span><Mark state="skip" />{CALLS.length} 个接口没测</span>
            <span><Mark state="skip" />{ALGORITHMS.length} 个算法没测</span>
          </p>
        </div>
      </section>
      <HealthPanel health={server.website} />
    </main>
  );
}

interface ServerTestsProps extends ServerData {
  /** 展示中的图片，至少有一张 */
  readonly online: readonly Picture[];
  readonly onTestAll: () => Promise<void>;
}

function ServerTests({ website, avatar, online, onTestAll }: ServerTestsProps) {
  const [params, setParams] = useSearchParams();
  const panelRef = useRef<HTMLDivElement>(null);
  const cancelScroll = useRef<(() => void) | null>(null);
  useLayoutEffect(() => () => cancelScroll.current?.(), []);
  const algorithmsRef = useRef<HTMLDivElement>(null);
  const commonSeries = commonNames(online.map(({ series }) => series), 5);
  // 最大的合集里最新的一张。只有自己的合集里，“相关奶蛙”没有东西可以比
  const example = online.find(({ series, tag }) => series === commonSeries[0] && tag.length > 0) ?? online[0];
  const picture = online.find(({ id }) => String(id) === params.get('picture')) ?? example;
  const call = CALLS.find(({ id }) => id === params.get('call')) ?? CALLS[0];
  const cloud = website.environment === 'Production' || website.environment === 'Staging';
  const algorithms = ALGORITHMS.filter((entry) => !cloud || entry.id !== 'import');
  const algorithm = algorithms.find(({ id }) => id === params.get('algorithm')) ?? ALGORITHMS[0];
  const callsRef = useCollectionMotion('.tiles');
  const resultsRef = useCollectionMotion(':scope > div', algorithm.id);

  const [request, setRequest] = useState<Pick<Options, 'size' | 'sort'>>({ size: 640, sort: 'newest' });
  const options: Options = { ...request, picture: picture.id, avatar };
  const calls = useCalls(website, options);
  const { answers, isRunning, waiting, total, round } = calls;
  const testing = round.status === 'testing' || waiting.length > 0;
  const { runs } = tests.use();
  /** 测过的。现在不能测的不算，例如官方头像都停用以后的“头像图片” */
  const runsOf = (entry: Call) => (wayOf(entry, website.writes, avatar) === 'never' ? [] : (runs[entry.id] ?? []));
  const testAll = () => calls.refresh(onTestAll);

  const [filter, setFilter] = useState<Filter>(() => {
    const [series = null] = commonSeries;
    const [tag = null] = commonNames(online.filter((entry) => entry.series === series).flatMap(({ tag }) => tag), 1);
    return { text: '', series, tag };
  });
  const [perPage, setPerPage] = useState(10);
  const outcomes = {
    related: useWebsiteOutcome(() => testRelated(picture.id), calls, picture.id),
    search: useWebsiteOutcome(() => testSearch(filter), calls, filter),
    rank: useWebsiteOutcome(testRanking, calls),
    paging: useWebsiteOutcome(() => testPaging(perPage), calls, perPage),
    import: useOutcome(testImport, cloud ? null : calls.round),
  };
  const outcome = outcomes[algorithm.id];
  const steps = outcomes.import?.data;

  /** 选了什么都写在地址里，刷新以后还在。不留历史，所以按返回是离开这个页面 */
  function show(change: Partial<Record<'call' | 'algorithm' | 'picture', string>>) {
    setParams({ ...Object.fromEntries(params), ...change }, { replace: true });
  }
  function change({ picture: id, ...next }: Partial<Options>) {
    if (id !== undefined) show({ picture: String(id) });
    else setRequest({ ...request, ...next });
  }
  /** 只测选着的接口。刚才连不上网站时，别的回答也旧了，所以全部再测一次 */
  const testCall = () => (isRunning ? calls.testOne(call) : testAll());
  /** 窄屏幕上，回答在所有接口的下面，按一下要能看见它 */
  function showCall({ id }: Call) {
    flushSync(() => show({ call: id }));
    if (panelRef.current) cancelScroll.current = revealInPage(panelRef.current);
  }
  /** 看另一张图片的相关奶蛙。按过的图片已经不在了，所以焦点交给上面的“相关奶蛙” */
  function showRelated(id: number) {
    flushSync(() => show({ algorithm: 'related', picture: String(id) }));
    algorithmsRef.current?.querySelector('button')?.focus({ preventScroll: true });
  }

  const states = CALLS.map((entry) => stateOf(entry, answers[entry.id], website.writes));
  const [broken, slow, fine] = (['down', 'slow', 'ok'] as const).map(
    (wanted) => states.filter((state) => state === wanted).length,
  );
  const results = algorithms.map(({ id }) => stateOfChecks(outcomes[id]));
  const isFailing = results.includes('down');
  const unhealthy = website.checks.filter((entry) => entry.state === 'down').length;
  const warning = website.checks.some((entry) => entry.state === 'slow');
  function summary(): readonly [State, string] {
    if (!isRunning) return ['down', '公开 API 暂时不可用'];
    if (round.status === 'interrupted') return ['down', '接口测试中断，请重试'];
    if (unhealthy) return ['down', `${unhealthy} 项系统检查异常`];
    if (round.status === 'testing') return ['skip', '正在检测接口'];
    if (broken) return ['down', `${broken} 个接口有问题`];
    if (isFailing) return ['down', '算法有问题'];
    if (slow) return ['slow', `${slow} 个接口有点慢`];
    if (warning) return ['slow', '部分系统检查需留意'];
    return ['ok', `${fine} 个接口都正常`];
  }
  const verdict = summary();

  async function retestSlow() {
    const slowCalls = CALLS.filter((_, index) => states[index] === 'slow');
    for (const entry of slowCalls) {
      if (wayOf(entry, website.writes, avatar) === 'visitor' && !(await calls.testOne(entry))) return;
    }
    const account = slowCalls.find((entry) => wayOf(entry, website.writes, avatar) === 'account');
    if (account) await calls.testOne(account);
  }

  return (
    <main className="page page-server">
      <div className="top">
        <h1 className="title-large">服务器</h1>
        <PressButton className="button button-small when" onPress={testAll} disabled={testing}>
          {testing ? '测试中' : '全部测试'}
        </PressButton>
        {waiting.length > 0 && <Progress label="接口测试进度" completed={total - waiting.length} total={total} />}
      </div>

      <section className="verdict" aria-label="现在的情况" data-state={verdict[0]}>
        <Mark state={verdict[0]} />
        <div role="status">
          <h2>{verdict[1]}</h2>
          <p className="muted number">
            {round.status === 'complete' ? <Ago time={round.at} /> : `${Object.keys(answers).length} / ${total}`}
          </p>
        </div>
        <div className="summary">
          <div className="states" aria-hidden="true">
            {states.map((state, index) => <i key={CALLS[index].id} data-state={state} />)}
          </div>
          <p>
            <span><Mark state="ok" />{fine} 个正常</span>
            {slow > 0 && <span><Mark state="slow" />{slow} 个有点慢</span>}
            {broken > 0 && <span><Mark state="down" />{broken} 个有问题</span>}
            <span><Mark state="skip" />{states.length - fine - slow - broken} 个没测</span>
            <span>{results.filter((state) => state === 'ok').length} 个算法通过</span>
          </p>
        </div>
        {slow > 0 && round.status === 'complete' && (
          <PressButton className="button button-small" onPress={retestSlow}>重测慢的</PressButton>
        )}
      </section>

      <section className="call-board">
        <h2 className="title">接口</h2>
        {cloud && <p className="muted">仅检查只读接口，已停用账号写入和入库测试。</p>}
        <div className="cols" ref={callsRef}>
          <CallTiles
            answers={answers}
            avatar={avatar}
            runsOf={runsOf}
            waiting={waiting}
            writes={website.writes}
            chosen={call}
            onChoose={showCall}
          />
          <CallPanel
            ref={panelRef}
            call={call}
            writes={website.writes}
            problem={isRunning ? null : `${website.website} 的公开 API 暂时不可用，请重新检查`}
            options={options}
            online={online}
            runs={runsOf(call)}
            answer={answers[call.id]}
            onChange={change}
            onTest={testCall}
          />
        </div>
      </section>

      <section>
        <div className="algorithm-head">
          <h2 className="title">算法</h2>
          <div className="algorithms tabs" role="tablist" aria-label="看哪个算法" ref={algorithmsRef}>
            {algorithms.map((entry) => (
              <button
                key={entry.id}
                type="button"
                role="tab"
                aria-selected={entry === algorithm}
                onClick={() => show({ algorithm: entry.id })}
              >
                <Mark state={stateOfChecks(outcomes[entry.id])} isNamed />
                {entry.name}
              </button>
            ))}
          </div>
        </div>
        <div className="cols algorithm-result" ref={resultsRef}>
          <div>
            {algorithm.id === 'related' && outcomes.related?.data && (
              <RelatedChart related={outcomes.related.data} onChoose={showRelated} />
            )}
            {algorithm.id === 'search' && (
              <SearchForm
                filter={filter}
                series={commonSeries}
                tags={commonNames(online.flatMap(({ tag }) => tag), 7)}
                onChange={setFilter}
              />
            )}
            {algorithm.id === 'search' && outcomes.search?.data && <SearchFunnel searched={outcomes.search.data} />}
            {algorithm.id === 'rank' && outcomes.rank?.data && (
              <RankingChart ranking={outcomes.rank.data} onChoose={showRelated} />
            )}
            {algorithm.id === 'paging' && (
              <div className="row">
                {PAGE_SIZES.map((size) => (
                  <button
                    key={size}
                    className="option"
                    type="button"
                    aria-pressed={size === perPage}
                    onClick={() => setPerPage(size)}
                  >
                    每页 {size} 张
                  </button>
                ))}
              </div>
            )}
            {algorithm.id === 'paging' && outcomes.paging?.data && <PagingList pages={outcomes.paging.data} />}
            {algorithm.id === 'import' && steps && <ImportSteps steps={steps} />}
          </div>
          <div>
            <ul className="checks">
              {round.status !== 'interrupted' && !outcome && (
                <li className="loading-label">
                  <span className="loading-mark" aria-hidden="true" />
                  正在检查算法…
                </li>
              )}
              {outcome?.checks.map(({ text, state }) => (
                <li key={text}>
                  <Mark state={state} isNamed />
                  {text}
                </li>
              ))}
            </ul>
            {algorithm.id === 'import' && steps && (
              <>
                <p className="muted">每张图片</p>
                <p className="total">{milliseconds(totalOf(steps))}</p>
                <p className="note">用最新的几张图片，在临时图库里试的</p>
              </>
            )}
          </div>
        </div>
      </section>
      <GrowthChart />
      <HealthPanel health={website} />
    </main>
  );
}

/** 多久以前测的。页面一直开着时，它自己会变 */
function Ago({ time }: { time: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(timer);
  }, []);

  const minutes = Math.floor((now - time) / 60_000);
  if (minutes < 1) return '刚刚测过';
  return minutes < 60 ? `${minutes} 分钟前测过` : `${timeOf(new Date(time).toISOString())} 测过`;
}

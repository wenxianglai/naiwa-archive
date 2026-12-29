// 服务器：网站的接口通不通，算法有没有做到该做的事。
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { useSearchParams } from 'react-router-dom';
import { revealInPage } from '../../scrollMotion';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { Progress } from '../components/Progress';
import type { Picture, Website } from '../data/api';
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
  readonly website: Website;
  /** 第一个能选的官方头像，没有时是 null */
  readonly avatar: number | null;
}

async function readServer(): Promise<ServerData> {
  // readLibrary 不返回什么，它读好的图片在 data/library.ts 里
  const [website, avatars] = await Promise.all([api.website(), api.avatars(), readLibrary()]);
  return { website, avatar: avatars.find(({ active }) => active)?.id ?? null };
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
  if (online.length > 0) return <ServerTests {...server} online={online} onTestAll={testAll} />;
  return (
    <main className="page page-server">
      <section className="empty">
        <h1 className="title-large">还没有图片</h1>
        <p>接口和算法都要用图片来测，所以先收录一张。</p>
      </section>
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
  const algorithm = ALGORITHMS.find(({ id }) => id === params.get('algorithm')) ?? ALGORITHMS[0];
  const callsRef = useCollectionMotion('.tiles');
  const resultsRef = useCollectionMotion(':scope > div', algorithm.id);

  const [request, setRequest] = useState<Pick<Options, 'size' | 'sort'>>({ size: 640, sort: 'newest' });
  const options: Options = { ...request, picture: picture.id, avatar };
  const calls = useCalls(website, options);
  const { answers, isRunning, waiting, total } = calls;
  const { at, runs } = tests.use();
  /** 测过的。现在不能测的不算，例如官方头像都停用以后的“头像图片” */
  const runsOf = (entry: Call) => (wayOf(entry, website.writes, avatar) === 'never' ? [] : (runs[entry.id] ?? []));
  const lastRuns = Object.fromEntries(CALLS.map((entry) => [entry.id, runsOf(entry).at(-1)]));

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
    import: useOutcome(testImport, calls.round),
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
  const testCall = () => (isRunning ? calls.testOne(call) : onTestAll());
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

  const states = CALLS.map((entry) => stateOf(entry, lastRuns[entry.id], website.writes));
  const [broken, slow, fine] = (['down', 'slow', 'ok'] as const).map(
    (wanted) => states.filter((state) => state === wanted).length,
  );
  const isFailing = Object.values(outcomes).some((entry) => stateOfChecks(entry) === 'down');
  const verdict: readonly [State, string] | null = !isRunning
    ? ['down', '连不上网站']
    : broken > 0
      ? ['down', `${broken} 个接口有问题`]
      : isFailing
        ? ['down', '算法有问题']
        : slow > 0
          ? ['slow', `${slow} 个接口有点慢`]
          : at > 0
            ? ['ok', `${fine} 个接口都正常`]
            : null; // 第一次还没有测完

  return (
    <main className="page page-server">
      <div className="top">
        <h1 className="title-large">服务器</h1>
        <p className="verdict" role="status" data-state={verdict?.[0]}>
          {verdict && (
            <>
              <Mark state={verdict[0]} />
              <span className={waiting.length ? undefined : 'notice-text'} key={verdict[1]}>
                {verdict[1]}
              </span>
            </>
          )}
        </p>
        <span className="when muted number">
          {waiting.length > 0 ? `${total - waiting.length} / ${total}` : at > 0 && <Ago time={at} />}
        </span>
        <PressButton className="button button-small" onPress={onTestAll}>
          {waiting.length > 0 ? '测试中' : '全部测试'}
        </PressButton>
        {waiting.length > 0 && <Progress label="接口测试进度" completed={total - waiting.length} total={total} />}
      </div>

      <section>
        <h2 className="title">接口</h2>
        <div className="cols" ref={callsRef}>
          <CallTiles
            lastRuns={lastRuns}
            waiting={waiting}
            writes={website.writes}
            chosen={call}
            onChoose={showCall}
          />
          <CallPanel
            ref={panelRef}
            call={call}
            writes={website.writes}
            problem={isRunning ? null : `${website.website} 上没有网站，看看它有没有启动`}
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
        <h2 className="title">算法</h2>
        <div className="algorithms" role="tablist" aria-label="看哪个算法" ref={algorithmsRef}>
          {ALGORITHMS.map((entry) => (
            <button
              key={entry.id}
              className="option"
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
        <div className="cols" ref={resultsRef}>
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
              {calls.round && !outcome && (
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
            {algorithm.id !== 'import' && <GrowthChart key={algorithm.id} algorithm={algorithm.id} />}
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

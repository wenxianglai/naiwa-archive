// 选着的那个接口：换一张图片或者换个排序再测，看它回答了什么。
import type { Ref } from 'react';
import { useEffect, useEffectEvent } from 'react';
import { Icon } from '../../../components/Icon';
import { PressButton } from '../../components/PressButton';
import type { Picture } from '../../data/api';
import { thumbOf } from '../../data/library';
import { attempt } from '../../messages';
import { CallAnswer } from './CallAnswer';
import type { Call, Options, Run } from './calls';
import { codeText, isFine, KEPT_RUNS, pathOf, reasonOf, shareOf, slowestOf, stateOf, wayOf } from './calls';
import { Mark } from './Mark';
import type { KeptAnswer } from './useCalls';

const SIZES = [
  { size: 320, name: '320' },
  { size: 640, name: '640' },
  { size: 'original', name: '原图' },
] as const;

const SORTS = [
  { sort: 'newest', name: '最新' },
  { sort: 'oldest', name: '最早' },
  { sort: 'likes', name: '最热' },
] as const;

interface CallPanelProps {
  readonly ref: Ref<HTMLDivElement>;
  readonly call: Call;
  readonly writes: boolean;
  /** 网站不在时，说去哪里看看 */
  readonly problem: string | null;
  readonly options: Options;
  readonly online: readonly Picture[];
  /** 最近测的几次，新的在最后 */
  readonly runs: readonly Run[];
  readonly answer: KeptAnswer | undefined;
  readonly onChange: (change: Partial<Options>) => void;
  readonly onTest: () => Promise<unknown>;
}

export function CallPanel(props: CallPanelProps) {
  const { ref, call, writes, problem, options, online, runs, answer, onChange, onTest } = props;
  const path = pathOf(call, options);
  const way = wayOf(call, writes, options.avatar);
  const run = runs.at(-1);
  const failure = run && !isFine(call, run, writes)
    ? problem ?? reasonOf(path, { ...run, body: answer?.body })
    : null;

  // 换了图片、大小或者排序，手上的回答就是别的地址的，所以再测一次。
  // 用测试账号的不会，网站一分钟里只让登录几次
  const testAgain = useEffectEvent(() => {
    if (way === 'visitor' && answer && pathOf(call, answer.asked) !== path) void attempt(onTest);
  });
  useEffect(() => testAgain(), [path, answer]);

  function step(by: 1 | -1) {
    const index = online.findIndex(({ id }) => id === options.picture);
    onChange({ picture: online[(index + by + online.length) % online.length].id });
  }

  return (
    <div className="panel" ref={ref}>
      <div>
        <h3>{call.name}</h3>
        <p className="path">
          {call.method} {path}
        </p>
      </div>
      {call.path.startsWith('/memes/{id}') && (
        <div className="picker">
          <button className="icon-button" type="button" aria-label="上一张" onClick={() => step(-1)}>
            <Icon name="chevron-left" />
          </button>
          <img src={thumbOf(options.picture)} alt="" />
          <b>#{options.picture}</b>
          <button className="icon-button" type="button" aria-label="下一张" onClick={() => step(1)}>
            <Icon name="chevron-right" />
          </button>
        </div>
      )}
      {call.id === 'image' && (
        <div className="row">
          {SIZES.map(({ size, name }) => (
            <button
              key={size}
              className="option"
              type="button"
              aria-pressed={size === options.size}
              onClick={() => onChange({ size })}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      {call.id === 'list' && (
        <div className="row">
          {SORTS.map(({ sort, name }) => (
            <button
              key={sort}
              className="option"
              type="button"
              aria-pressed={sort === options.sort}
              onClick={() => onChange({ sort })}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      <div className="row">
        {/* 每个接口一个自己的按钮，慢的那个还没有回答时，也可以测别的 */}
        <PressButton
          key={call.id}
          className="button button-small button-quiet"
          disabled={way === 'never'}
          onPress={onTest}
        >
          测试
        </PressButton>
        <span className="muted">{noteOf(call, way, writes)}</span>
      </div>
      {run && (
        <>
          <p className="code notice-enter" key={`code-${run.code}`} data-state={stateOf(call, run, writes)}>
            <Mark state={stateOf(call, run, writes)} />
            <b>{codeText(run)}</b>
            {run.code > 0 && <span>{run.ms} ms</span>}
          </p>
          <PastRuns call={call} runs={runs} writes={writes} />
          {failure && <p className="problem notice-enter" key={failure}>{failure}</p>}
          {answer?.code === 200 && <CallAnswer call={call} answer={answer} />}
        </>
      )}
    </div>
  );
}

function noteOf(call: Call, way: ReturnType<typeof wayOf>, writes: boolean): string {
  if (way === 'account') return '用测试账号，测完就注销';
  if (way === 'never') return call.id === 'avatar' ? '还没有官方头像' : '会改数据，正式图库里不测';
  if (call.path.startsWith('/users/')) return '检查 1 号用户，未公开或不存在时返回 404';
  return call.needsLogin && !writes ? '没有登录，401 就是正常' : '';
}

/** 最近的 20 次用了多久。还没有测够时，左边空着 */
function PastRuns({ call, runs, writes }: { call: Call; runs: readonly Run[]; writes: boolean }) {
  const slowest = slowestOf(runs);
  return (
    <div className="past" role="img" aria-label={`最近 ${runs.length} 次`}>
      {Array.from({ length: KEPT_RUNS }, (_, index) => runs[index - KEPT_RUNS + runs.length]).map((run, index) =>
        run ? (
          <i
            key={index}
            data-fine={isFine(call, run, writes)}
            title={run.code > 0 ? `${run.code} · ${run.ms} ms` : codeText(run)}
            style={{ height: shareOf(run, slowest) }}
          />
        ) : (
          <i key={index} />
        ),
      )}
    </div>
  );
}

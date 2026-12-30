// 每个接口一块，显示状态和耗时。
import type { Call, Run } from './calls';
import { CALLS, codeText, shareOf, slowestOf, stateOf } from './calls';
import { Mark, STATE_NAMES } from './Mark';

interface CallTilesProps {
  /** 每个接口最后一次测的，没有测过的不在里面 */
  readonly lastRuns: Readonly<Partial<Record<string, Run>>>;
  /** 正在测，还没有轮到的 */
  readonly waiting: readonly string[];
  readonly writes: boolean;
  readonly chosen: Call;
  readonly onChoose: (call: Call) => void;
}

export function CallTiles({ lastRuns, waiting, writes, chosen, onChoose }: CallTilesProps) {
  const slowest = slowestOf(Object.values(lastRuns).flatMap((run) => run ?? []));

  return (
    <div>
      {(['图片', '点赞', '账号'] as const).map((group) => (
        <div className="group" key={group}>
          <h3>{group}</h3>
          <div className="tiles">
            {CALLS.filter((call) => call.group === group).map((call) => {
              const run = lastRuns[call.id];
              const state = stateOf(call, run, writes);
              const skipped = !writes && call.method !== 'GET' ? '只读模式' : STATE_NAMES[state];
              const result = !run ? '' : state === 'down' ? codeText(run) : `${run.ms} ms`;
              return (
                <button
                  key={call.id}
                  className="tile"
                  type="button"
                  data-state={state}
                  data-waiting={waiting.includes(call.id)}
                  aria-pressed={call === chosen}
                  aria-label={[call.name, skipped, result].filter(Boolean).join('，')}
                  onClick={() => onChoose(call)}
                >
                  <b>{call.name}</b>
                  <Mark state={state} />
                  <small>
                    {call.method} {call.path}
                  </small>
                  <em>{result || skipped}</em>
                  <span className="tile-bar">{run && <i style={{ width: shareOf(run, slowest) }} />}</span>
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

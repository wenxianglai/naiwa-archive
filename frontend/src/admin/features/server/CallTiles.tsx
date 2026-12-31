import { PastRuns } from './CallPanel';
import type { Call, Run } from './calls';
import { CALLS, codeText, stateOf, wayOf } from './calls';
import { Mark, STATE_NAMES } from './Mark';

interface CallTilesProps {
  readonly answers: Readonly<Partial<Record<string, Run>>>;
  readonly waiting: readonly string[];
  readonly writes: boolean;
  readonly avatar: number | null;
  readonly runsOf: (call: Call) => readonly Run[];
  readonly chosen: Call;
  readonly onChoose: (call: Call) => void;
}

export function CallTiles({ answers, waiting, writes, avatar, runsOf, chosen, onChoose }: CallTilesProps) {
  const skipped = CALLS.filter((call) => wayOf(call, writes, avatar) === 'never');
  const active = CALLS.filter((call) => !skipped.includes(call));

  return (
    <div>
      <div className="call-groups">
        {(['图片', '点赞', '账号'] as const).map((group) => (
          <div className="group" key={group}>
            <h3>{group}</h3>
            <div className="tiles">
              {active.filter((call) => call.group === group).map((call) => {
                const run = answers[call.id];
                const state = stateOf(call, run, writes);
                const result = !run ? '' : state === 'down' ? codeText(run) : `${run.ms} ms`;
                return (
                  <button
                    key={call.id}
                    className="tile"
                    type="button"
                    data-state={state}
                    data-waiting={waiting.includes(call.id)}
                    aria-pressed={call === chosen}
                    aria-label={[call.name, STATE_NAMES[state], result].filter(Boolean).join('，')}
                    onClick={() => onChoose(call)}
                  >
                    <b>{call.name}</b>
                    <PastRuns call={call} runs={runsOf(call)} writes={writes} />
                    <em>{result || STATE_NAMES[state]}</em>
                    <Mark state={state} />
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      {skipped.length > 0 && (
        <details className="skipped" open={skipped.includes(chosen)}>
          <summary>没测的 · {skipped.length} 个</summary>
          <div className="row">
            {skipped.map((call) => (
              <button key={call.id} type="button" className="option" aria-pressed={call === chosen} onClick={() => onChoose(call)}>
                {call.name}
              </button>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

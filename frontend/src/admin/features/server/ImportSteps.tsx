// 入库：收录一张图片要走八步，每一步从什么时候开始，用了多久。
import type { TimedStep } from './algorithms';

export const milliseconds = (ms: number) => (ms < 0.1 ? '< 0.1 ms' : `${ms.toFixed(1)} ms`);
export const totalOf = (steps: readonly TimedStep[]) => steps.reduce((sum, { ms }) => sum + ms, 0);

export function ImportSteps({ steps }: { steps: readonly TimedStep[] }) {
  const total = totalOf(steps);
  return (
    <ol className="steps">
      {steps.map(({ name, ms, state }, index) => {
        const start = totalOf(steps.slice(0, index)) / total;
        return (
          <li key={name} data-state={state}>
            <span>{name}</span>
            <div>
              {state !== 'skip' && (
                <>
                  <i style={{ left: `${start * 100}%`, width: `${(ms / total) * 100}%` }} />
                  <small style={{ left: `${(start + ms / total) * 100}%` }}>
                    {state === 'down' ? '写不进去' : milliseconds(ms)}
                  </small>
                </>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

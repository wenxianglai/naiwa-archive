import type { Health } from '../../data/api';
import { Mark } from './Mark';

export function HealthPanel({ health }: { readonly health: Health }) {
  const when = new Date(health.checked_at).toLocaleTimeString('zh-CN', { hour12: false });
  return (
    <section aria-label="系统状态" className="health">
      <div className="health-heading">
        <h2 className="title">系统状态</h2>
        <span className="environment">{health.environment}</span>
        <span className="muted">{health.website}</span>
        <span className="muted number">
          {health.commit && <code>{health.commit} · </code>}
          {health.deployed_at && `部署于 ${new Date(health.deployed_at).toLocaleString('zh-CN')} · `}
          {when} 检查
        </span>
      </div>
      <ul className="health-grid">
        {health.checks.map(({ name, state, detail, ms }) => (
          <li key={name} data-state={state}>
            <div>
              <Mark state={state} isNamed />
              <b>{name}</b>
              {ms !== null && <span className="number">{Math.round(ms)} ms</span>}
            </div>
            <p>{detail}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

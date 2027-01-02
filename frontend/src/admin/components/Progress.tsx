interface ProgressProps {
  readonly label: string;
  readonly completed: number;
  readonly total: number;
  /** 当前正在处理那一项的真实子进度（0 到 1）。 */
  readonly inProgress?: number;
  /** 正在运行时叠加当前槽位和实时子进度条。 */
  readonly active?: boolean;
}

/** 原生进度条保留真实读数；进行中时叠加已完成、子步骤实时进度与当前槽位三层视觉。 */
export function Progress({ label, completed, total, inProgress = 0, active = false }: ProgressProps) {
  if (total <= 0) return null;
  const doneRatio = Math.min(1, Math.max(0, completed / total));
  const clampedSub = active && completed < total ? Math.min(0.96, Math.max(0, inProgress)) : 0;
  const liveRatio = Math.min(1, Math.max(doneRatio, (completed + clampedSub) / total));
  const slotRatio = active && completed < total ? Math.min(1, (completed + 1) / total) : liveRatio;
  return (
    <span className="task-progress loading-label" data-active={active || undefined}>
      <progress aria-label={label} value={Number((liveRatio * total).toFixed(2))} max={total} />
      {active && completed < total && (
        <span className="task-progress-slot" aria-hidden="true" style={{ transform: `scaleX(${slotRatio})` }} />
      )}
      {active && liveRatio > doneRatio && (
        <span className="task-progress-live" aria-hidden="true" style={{ transform: `scaleX(${liveRatio})` }} />
      )}
      <span className="task-progress-done" aria-hidden="true" style={{ transform: `scaleX(${doneRatio})` }} />
    </span>
  );
}

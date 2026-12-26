interface ProgressProps {
  readonly label: string;
  readonly completed: number;
  readonly total: number;
}

/** 原生进度条保留真实计数，只有色条在两次更新之间平滑移动。 */
export function Progress({ label, completed, total }: ProgressProps) {
  if (total <= 0) return null;
  return (
    <span className="task-progress loading-label">
      <progress aria-label={label} value={completed} max={total} />
      <span aria-hidden="true" style={{ transform: `scaleX(${completed / total})` }} />
    </span>
  );
}

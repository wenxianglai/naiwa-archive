import { useEffect, useState } from 'react';
import { PressButton } from '../../components/PressButton';
import { Progress } from '../../components/Progress';
import type { RestoreJob, RestoreScene, RestoreStage } from '../../data/api';
import { api } from '../../data/api';
import { canRestore } from '../../data/status';
import { count } from '../../format';
import { batchEntries, desk, refreshAfterRestore } from './desk';

const active = (job: RestoreJob) => job.state === 'running' || job.state === 'stopping';
const titles = {
  idle: '自动修复',
  running: '正在检测与修复',
  stopping: '正在停止',
  stopped: '已停止',
  done: '已完成',
  failed: '任务失败',
};
const stageLabels: Record<RestoreStage, string> = {
  loading: '加载模型',
  detecting: '检测水印与清晰度',
  enhancing: '高清放大',
  saving: '保存结果',
};
const sceneLabels: Record<RestoreScene, string> = {
  keep: '无需修复',
  erase: '去水印',
  enhance: '高清',
  both: '去水印+高清',
  failed: '失败',
};

export function useRestoreJob() {
  const enabled = canRestore.use();
  const [job, setJob] = useState<RestoreJob>();
  const [problem, setProblem] = useState('');
  const [sending, setSending] = useState(false);

  async function receive(next: RestoreJob) {
    if (!active(next) && next.state !== 'idle') await refreshAfterRestore();
    setJob(next);
  }

  useEffect(() => {
    if (!enabled || sending || problem || (job && !active(job))) return;
    let closed = false;
    const timer = window.setTimeout(async () => {
      try {
        const next = await api.restoreJob();
        if (!closed) await receive(next);
      } catch (error) {
        if (!closed) setProblem((error as Error).message);
      }
    }, job ? 500 : 0);
    return () => {
      closed = true;
      window.clearTimeout(timer);
    };
  }, [enabled, job, sending, problem]);

  async function dispatch() {
    setSending(true);
    try {
      if (job && active(job)) await receive(await api.stopRestore(job.id));
      else await receive(await api.startRestore(batchEntries().map((entry) => entry.digest)));
    } catch (error) {
      setJob(undefined);
      throw error;
    } finally {
      setSending(false);
    }
  }

  return {
    job: enabled ? job : undefined,
    problem: enabled ? problem : '',
    dispatch,
    retry: () => setProblem(''),
  };
}

export function RestoreBatch({ job, problem, dispatch, retry }: ReturnType<typeof useRestoreJob>) {
  const stateNow = desk.use();
  const { accepting } = stateNow;
  const list = batchEntries(stateNow);
  if (problem) {
    return (
      <div className="restore-batch">
        <p className="notice-enter" key={problem} role="alert">无法读取修复进度。{problem}</p>
        <button className="text-button" type="button" onClick={retry}>重新读取</button>
      </div>
    );
  }
  if (!job || (job.state === 'idle' && !list.length)) return null;
  const { state, counts, completed, total, failed, current, stage, last, error } = job;
  const isActive = active(job);
  const stageProgress = isActive ? (job.stage_progress ?? 0) : 0;
  const percent = total > 0 ? Math.min(100, Math.round(((completed + stageProgress) / total) * 100)) : 0;
  const statItems = ([
    { key: 'keep', value: counts.keep },
    { key: 'erase', value: counts.erase },
    { key: 'enhance', value: counts.enhance },
    { key: 'both', value: counts.both },
    { key: 'failed', value: failed },
  ] as ReadonlyArray<{ key: RestoreScene; value: number }>).filter((item) => item.value > 0);
  const heading = state === 'done' && failed > 0 ? '已完成（有失败）' : titles[state];
  return (
    <section className="restore-batch" aria-label="批量自动修复">
      <div>
        <p className="restore-status" role="status">
          {isActive && <span className="loading-mark" aria-hidden="true" />}
          <b className={state === 'idle' ? undefined : 'notice-text'} key={heading}>{heading}</b>
          {state !== 'idle' && <span className="number"> {count(completed)} / {count(total)}</span>}
          {state !== 'idle' && total > 0 && <span className="restore-percent number">{percent}%</span>}
          {isActive && current && <span className="restore-file">· {current}</span>}
          {isActive && stage && <span className="restore-stage notice-text" key={`${current}-${stage}`}>· {stageLabels[stage]}</span>}
        </p>
        {(isActive || (state === 'done' && total > 0)) && (
          <Progress key={job.id} label="修复进度" completed={completed} total={total} inProgress={stageProgress} active={isActive} />
        )}
        {state === 'idle' ? (
          <p className="muted">逐张检测水印和清晰度，按需生成修复图。审核通过后才会发布。</p>
        ) : (
          <div className="restore-meta">
            {statItems.length > 0 && (
              <p className="muted restore-counts">
                {statItems.map(({ key, value }) => (
                  <span key={key} data-recent={isActive && last?.scene === key || undefined}>
                    {sceneLabels[key]}{' '}
                    <b className="restore-count-num number" key={`${key}-${value}`}>{count(value)}</b>
                  </span>
                ))}
              </p>
            )}
            {isActive && last && (
              <p className="restore-last notice-text" key={`${completed}-${last.name}`} data-scene={last.scene}>
                刚处理 {last.name} · {sceneLabels[last.scene]}
              </p>
            )}
          </div>
        )}
        {error && <p className="problem notice-enter" key={error} role="alert">{error}</p>}
      </div>
      {isActive ? (
        <PressButton
          className="button button-quiet button-small"
          id="stop-restore"
          disabled={state === 'stopping'}
          onPress={dispatch}
        >
          {state === 'stopping' ? '即将停止' : '处理完这张就停'}
        </PressButton>
      ) : list.length > 0 && (
        <PressButton
          className="button button-small"
          id="start-restore"
          disabled={accepting.size > 0}
          onPress={dispatch}
        >
          {state === 'idle' ? '检测并修复' : '重新检测'}本组（{count(list.length)} 张）
        </PressButton>
      )}
    </section>
  );
}

import { useEffect, useState } from 'react';
import { PressButton } from '../../components/PressButton';
import type { RestoreJob } from '../../data/api';
import { api } from '../../data/api';
import { canRestore } from '../../data/status';
import { count } from '../../format';
import { batchEntries, desk, refreshAfterRestore } from './desk';

const active = (job: RestoreJob) => job.state === 'running' || job.state === 'stopping';
const titles = {
  idle: '自动修复',
  running: '正在修复',
  stopping: '正在收尾',
  stopped: '已停止',
  done: '修复任务已完成',
  failed: '修复任务失败',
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
    }, job ? 1500 : 0);
    return () => {
      closed = true;
      window.clearTimeout(timer);
    };
  }, [enabled, job, sending, problem]);

  async function dispatch() {
    setSending(true);
    try {
      if (job && active(job)) await receive(await api.stopRestore(job.id));
      else {
        const selected = batchEntries().filter((entry) => entry.media_type !== 'gif');
        if (selected.length) await receive(await api.startRestore(selected.map((entry) => entry.digest)));
      }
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
  const entries = batchEntries(stateNow);
  const list = entries.filter((entry) => entry.media_type !== 'gif');
  if (problem) {
    return (
      <div className="restore-batch">
        <p role="alert">无法读取修复进度。{problem}</p>
        <button className="text-button" type="button" onClick={retry}>重新读取</button>
      </div>
    );
  }
  if (!job || (job.state === 'idle' && !list.length)) return null;
  const { state, counts, completed, total, failed, current, error } = job;
  return (
    <section className="restore-batch" aria-label="批量自动修复">
      <div>
        <p role="status">
          <b>{titles[state]}</b>
          {state !== 'idle' && <span className="number"> {count(completed)} / {count(total)}</span>}
          {active(job) && current && <span> · {current}</span>}
        </p>
        {active(job) && <progress aria-label="修复进度" value={completed} max={total} />}
        {state === 'idle' ? (
          <p className="muted">逐张检测水印和清晰度，按需生成修复图。审核通过后才会发布。</p>
        ) : (
          <p className="muted restore-counts">
            <span>保留原图 {count(counts.keep)}</span>
            <span>仅去水印 {count(counts.erase)}</span>
            <span>仅高清 {count(counts.enhance)}</span>
            <span>先去水印再高清 {count(counts.both)}</span>
            <span>失败 {count(failed)}</span>
          </p>
        )}
        {error && <p className="problem" role="alert">{error}</p>}
        {entries.length > list.length && <p className="muted">自动修复跳过 GIF，仅处理静态图。</p>}
      </div>
      {active(job) ? (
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
          自动修复当前 {count(list.length)} 张
        </PressButton>
      )}
    </section>
  );
}

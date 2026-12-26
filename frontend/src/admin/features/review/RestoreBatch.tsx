import { useEffect, useState } from 'react';
import { PressButton } from '../../components/PressButton';
import { Progress } from '../../components/Progress';
import type { RestoreJob } from '../../data/api';
import { api } from '../../data/api';
import { count } from '../../format';
import { desk, refreshAfterRestore } from './desk';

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
  const [job, setJob] = useState<RestoreJob>();
  const [problem, setProblem] = useState('');
  const [sending, setSending] = useState(false);

  async function receive(next: RestoreJob) {
    if (!active(next) && next.state !== 'idle') await refreshAfterRestore();
    setJob(next);
  }

  useEffect(() => {
    if (sending || problem || (job && !active(job))) return;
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
  }, [job, sending, problem]);

  async function dispatch() {
    setSending(true);
    try {
      if (job && active(job)) await receive(await api.stopRestore(job.id));
      else await receive(await api.startRestore(desk.get().list.map((entry) => entry.digest)));
    } catch (error) {
      setJob(undefined);
      throw error;
    } finally {
      setSending(false);
    }
  }

  return { job, problem, dispatch, retry: () => setProblem(''), blocked: sending || !job || active(job) || !!problem };
}

export function RestoreBatch({ job, problem, dispatch, retry }: ReturnType<typeof useRestoreJob>) {
  const { list, accepting } = desk.use();
  if (problem) {
    return (
      <div className="restore-batch">
        <p className="notice-enter" key={problem} role="alert">无法读取修复进度。{problem}</p>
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
          <b className={state === 'idle' ? undefined : 'notice-text'} key={state}>{titles[state]}</b>
          {state !== 'idle' && <span className="number"> {count(completed)} / {count(total)}</span>}
          {active(job) && current && <span> · {current}</span>}
        </p>
        {active(job) && <Progress key={job.id} label="修复进度" completed={completed} total={total} />}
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
        {error && <p className="problem notice-enter" key={error} role="alert">{error}</p>}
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

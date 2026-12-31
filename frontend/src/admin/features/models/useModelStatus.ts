import { useEffect, useEffectEvent, useRef, useState } from 'react';
import { api, type Inbox, type ModelReview } from '../../data/api';
import { waiting } from '../../data/status';

/** 待审图片增减时才重读队列。手动刷新和轮询共用同一个请求。 */
export function useModelInbox(initial: Inbox) {
  const [entries, setEntries] = useState(initial.pictures);
  const [error, setError] = useState('');
  const latest = useRef(initial.inbox_revision);
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => {
    pending.current?.abort();
    pending.current = null;
  }, []);

  async function refresh() {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    try {
      const next = await api.inbox(controller.signal);
      if (controller.signal.aborted) return;
      latest.current = next.inbox_revision;
      setEntries(next.pictures);
      setError('');
      waiting.set(next.pictures.filter((entry) => entry.state === 'waiting').length);
    } catch (error) {
      if (!controller.signal.aborted) setError((error as Error).message);
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  function sync({ inbox_revision }: ModelReview) {
    if (inbox_revision !== undefined && inbox_revision !== latest.current) void refresh();
  }

  return { entries, error, refresh, sync };
}

/** 只读进度和已回传的建议。审核台已有首屏结果，等下一轮再读。 */
export function useModelStatus(
  enabled: boolean,
  onStatus: (status: ModelReview) => void,
  onError?: (error: Error) => void,
  defer = false,
) {
  const [revision, setRevision] = useState(0);
  const receive = useEffectEvent(onStatus);
  const fail = useEffectEvent((error: Error) => onError?.(error));

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const { signal } = controller;
    const interval = 8000;
    let timer: number;
    async function read() {
      try {
        const status = await api.modelReview(signal);
        if (!signal.aborted) receive(status);
      } catch (error) {
        if (!signal.aborted) fail(error as Error);
      }
      if (!signal.aborted) timer = window.setTimeout(read, interval);
    }

    if (defer) timer = window.setTimeout(read, interval);
    else void read();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [enabled, defer, revision]);

  return () => setRevision((n) => n + 1);
}

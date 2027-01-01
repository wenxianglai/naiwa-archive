import { useEffect, useEffectEvent, useState } from 'react';
import { api, type Inbox, type ModelReview } from '../../data/api';
import { inboxChanges, loadInbox, showWaiting, useInboxRefresh } from '../../data/status';

/** 待审图片增减时才重读队列。 */
export function useModelInbox(initial: Inbox & { localVersion?: number }) {
  const [inbox, setInbox] = useState(() => ({ localVersion: inboxChanges.get(), ...initial }));
  const [error, setError] = useState('');
  const refresh = useInboxRefresh(true, inbox.localVersion, async (signal) => {
    const next = await loadInbox(signal);
    if (signal.aborted) return;
    setInbox(next);
    setError('');
    showWaiting(next.pictures.filter((entry) => entry.state === 'waiting').length);
  }, (error) => setError(error.message));

  function sync({ inbox_revision }: ModelReview) {
    if (inbox_revision !== undefined && inbox_revision !== inbox.inbox_revision) void refresh();
  }

  return { entries: inbox.pictures, error, refresh, sync };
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

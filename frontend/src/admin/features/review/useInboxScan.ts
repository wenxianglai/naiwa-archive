import { useEffect } from 'react';
import { api, NoConnection } from '../../data/api';
import { applyScan, desk } from './desk';

export function useInboxScan(active: boolean) {
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer = window.setTimeout(check, 0);

    async function check() {
      let delay = 4_000;
      if (!document.hidden) {
        const { entries } = desk.get();
        try {
          const scan = await api.inboxScan(signal);
          if (signal.aborted || !scan.answers || (!scan.version && !scan.unavailable)) return;
          // 按下和松开之间不要把另一张图片移到指针下。
          if (!document.querySelector('.page-review :is(:active, [data-press])')) {
            applyScan(entries, scan);
            if (scan.unavailable) delay = 15_000;
            else if (desk.get().entries.every((entry) =>
              entry.state !== 'waiting' || entry.media_type === 'gif' || entry.model)) delay = 30_000;
          }
        } catch (error) {
          if (!(error instanceof NoConnection)) return;
          delay = 15_000;
        }
      }
      if (!signal.aborted) timer = window.setTimeout(check, delay);
    }

    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [active]);
}

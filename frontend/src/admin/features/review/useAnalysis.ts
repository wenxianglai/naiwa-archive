import { useEffect, useState } from 'react';
import { api } from '../../data/api';
import { useModelStatus } from '../models/useModelStatus';
import { applyAnalysis, applySuggestions, desk } from './desk';

export function useSuggestions(enabled: boolean) {
  useModelStatus(enabled, applySuggestions, undefined, true);
}

/** 只问正在审核的这一张，上一次请求结束后才安排下一次。 */
export function useAnalysis(digest: string) {
  const { allowLocalAnalysis } = desk.use();
  const [notice, setNotice] = useState<{ digest: string; text: string }>();

  useEffect(() => {
    if (!allowLocalAnalysis) return;
    const controller = new AbortController();
    const { signal } = controller;
    let delay = 800;
    let timer = window.setTimeout(check, 150); // 连按方向键时略过中间的图片

    async function check() {
      try {
        const result = await api.analyze(digest, signal);
        if (signal.aborted) return;
        if (result.status === 'pending') {
          setNotice({ digest, text: '正在识别奶蛙、比对图片…' });
          timer = window.setTimeout(check, delay);
          delay = Math.min(delay * 2, 5000);
        } else if (result.status === 'ready') {
          await applyAnalysis(digest, result, signal);
          if (signal.aborted) return;
          setNotice({ digest, text: result.indexing ? '正在比对更多图片…' : '' });
          if (result.indexing) timer = window.setTimeout(check, 15_000);
        } else {
          setNotice({ digest, text: result.message || '模型暂不可用，可以手动审核' });
        }
      } catch {
        if (!signal.aborted) setNotice({ digest, text: '自动识别失败，可以手动审核' });
      }
    }

    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [digest, allowLocalAnalysis]);

  return allowLocalAnalysis && notice?.digest === digest ? notice.text : '';
}

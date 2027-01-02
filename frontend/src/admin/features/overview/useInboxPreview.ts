import { useEffect, useState } from 'react';
import { api, type InboxPreview } from '../../data/api';

/** 预览和查重都不阻塞统计图。旧后台已经随列表返回了相似提示。 */
export function useInboxPreview() {
  const [preview, setPreview] = useState<InboxPreview>();
  const [problem, setProblem] = useState('');
  const [round, setRound] = useState(0);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    async function load() {
      const data = await api.inboxPreview(controller);
      if (!active) return;
      setPreview(data);
      if (!data.pictures.some((entry) => entry.similar === undefined)) return;
      const matches = await api.previewMatches(controller);
      if (!active) return;
      // 查重期间其他窗口可能已处理了图片，只更新同一张图的提示。
      const similar = new Map(matches.pictures.map((entry) => [entry.digest, entry.similar]));
      const pictures = data.pictures.map((entry) => ({ ...entry, similar: similar.get(entry.digest) }));
      setPreview({ ...data, pictures });
    }
    load().catch((error: Error) => {
      if (active) setProblem(error.message);
    });
    return () => {
      active = false;
      controller.abort();
    };
  }, [round]);

  function retry() {
    setProblem('');
    setRound(round + 1);
  }

  return { preview, problem, retry };
}

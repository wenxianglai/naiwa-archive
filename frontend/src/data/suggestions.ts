// 打字时猜访客想搜什么。词是后端给的：开着搜索模型时，没打完的词和拼音都能猜，不然只有标签和系列
import { useEffect, useState } from 'react';
import { api } from './api';

const NOTHING: readonly string[] = [];
const WAIT = 80; // 毫秒。打得很快时，不用每个字母都问
const LONGEST = 80; // 接口最多收这么多字

const known = new Map<string, readonly string[]>(); // 问过的不再问，删掉一个字时马上就有

export function useSuggestions(text: string): readonly string[] {
  const typed = [...text.trim()].slice(0, LONGEST).join('');
  const [shown, setShown] = useState<{ typed: string; words: readonly string[] }>();

  useEffect(() => {
    if (!typed || known.has(typed)) return;
    let isCurrent = true;
    const timer = window.setTimeout(() => {
      api
        .suggestions(typed)
        .then(({ data }) => {
          // 删回同一个词时，先发出的请求可能最后才到，不能覆盖新的缓存。
          if (isCurrent) known.set(typed, data);
          return data;
        })
        .catch(() => NOTHING) // 没有提示也能搜索
        .then((words) => {
          if (isCurrent) setShown({ typed, words });
        });
    }, WAIT);
    return () => {
      isCurrent = false;
      window.clearTimeout(timer);
    };
  }, [typed]);

  // 新的提示返回前，不能让回车或点击提交上一个词的候选项。
  return known.get(typed) ?? (shown?.typed === typed ? shown.words : NOTHING);
}

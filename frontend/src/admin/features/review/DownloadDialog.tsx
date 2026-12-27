import type { FormEvent } from 'react';
import { useRef, useState } from 'react';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import type { DownloadItem } from '../../data/api';
import { api } from '../../data/api';
import { count, weightOf } from '../../format';
import { takeDownloads } from './desk';

export function DownloadDialog({ onClosed }: { readonly onClosed: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [reading, setReading] = useState(false);
  const [problem, setProblem] = useState('');
  const [items, setItems] = useState<readonly DownloadItem[]>([]);

  function clearPreview() {
    setItems([]);
    setProblem('');
  }

  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (reading || items.length) return;
    const data = new FormData(event.currentTarget);
    const source = String(data.get('source')).trim();
    if (!source) {
      setProblem('请输入奶蛙 Hub 链接或关键词');
      return;
    }
    setProblem('');
    setReading(true);
    try {
      const result = await api.previewDownloads(source, Number(data.get('limit')));
      setItems(result.items);
      if (!result.items.length) setProblem('没有新的静态 JPG 或 PNG。已在审核队列、已退回和已入库的图片会跳过。');
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setReading(false);
    }
  }

  function download() {
    dialogRef.current?.close();
    return takeDownloads(items);
  }

  return (
    <Dialog
      className="dialog dialog-download"
      aria-labelledby="download-title"
      ref={dialogRef}
      onClosed={onClosed}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <div className="dialog-head">
        <h2 id="download-title">从奶蛙 Hub 下载</h2>
        <CloseButton />
      </div>
      <form className="dialog-body" onSubmit={preview} onChange={clearPreview}>
        <fieldset disabled={reading}>
          <label>
            <span className="label">页面链接或关键词</span>
            <input
              className="input"
              name="source"
              placeholder="https://naiwahub.com/…"
              aria-describedby="download-hint"
              required
              autoFocus
            />
          </label>
          <p className="muted" id="download-hint">也可以输入“系列=奶蛙”“心情=开心”或“标签=经典表情”。</p>
          <label className="download-limit">
            下载上限（1 至 100 张）
            <input className="input number" name="limit" type="number" min="1" max="100" defaultValue="10" required />
          </label>
        </fieldset>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {items.length > 0 && (
          <>
            <p role="status">找到 {count(items.length)} 张，审核通过后才会发布。</p>
            <ul aria-label="下载预览">
              {items.map(({ token, title, bytes }) => (
                <li key={token}>
                  <span>{title}</span>
                  <span className="muted number">{weightOf(bytes)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="dialog-foot">
          {items.length ? (
            <PressButton className="button" onPress={download}>
              下载 {count(items.length)} 张到待审核
            </PressButton>
          ) : (
            <button className="button" type="submit" disabled={reading}>
              {reading ? '正在查找…' : '预览下载列表'}
            </button>
          )}
        </div>
      </form>
    </Dialog>
  );
}

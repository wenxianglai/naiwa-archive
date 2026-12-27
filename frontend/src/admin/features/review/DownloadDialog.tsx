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
  const [expandable, setExpandable] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const chosen = items.filter(item => selected.includes(item.token));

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
      const result = await api.previewDownloads(
        source, Number(data.get('limit')), Number(data.get('edge')), data.has('collections'),
      );
      setItems(result.items);
      setSelected(result.items.filter(item => !item.related).map(item => item.token));
      if (!result.items.length) setProblem('没有符合条件的新图片。试试降低短边要求或更换关键词。');
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setReading(false);
    }
  }

  function download() {
    dialogRef.current?.close();
    return takeDownloads(chosen);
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
        <h2 id="download-title">爬虫</h2>
        <CloseButton />
      </div>
      <form className="dialog-body" onSubmit={preview}>
        <fieldset disabled={reading} onChange={clearPreview}>
          <label>
            <span className="label">奶蛙 Hub 页面链接或关键词</span>
            <input
              className="input"
              name="source"
              placeholder="奶龙、奶蛙或页面链接"
              onChange={event => setExpandable(event.target.value.split(/\s+/).includes('奶龙'))}
              aria-describedby="download-hint"
              required
              autoFocus
            />
          </label>
          <p className="muted" id="download-hint">也可以输入“系列=奶蛙”“心情=开心”或“标签=经典表情”。</p>
          {expandable && (
            <label className="download-choice">
              <input type="checkbox" name="collections" />
              同时查找 Nailong 合集（含奶蛙，排在最后，建议将上限调至 100 张）
            </label>
          )}
          <label className="download-limit">
            图片短边
            <select className="input" name="edge" defaultValue="0">
              <option value="0">不限，大图优先</option>
              {[480, 720, 1080].map(edge => <option key={edge} value={edge}>至少 {edge} 像素</option>)}
            </select>
          </label>
          <label className="download-limit">
            下载上限（1 至 100 张）
            <input className="input number" name="limit" type="number" min="1" max="100" defaultValue="10" required />
          </label>
        </fieldset>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {items.length > 0 && (
          <>
            <p role="status">找到 {count(items.length)} 张，审核通过后才会发布。
              {items.some(item => item.related) && '合集图片需手动勾选。'}
            </p>
            <ul aria-label="下载预览">
              {items.map(({ token, title, bytes, width, height, related, page }) => (
                <li key={token}>
                  <label className="download-choice">
                    <input type="checkbox" checked={selected.includes(token)} onChange={event =>
                      setSelected(event.target.checked ? [...selected, token] : selected.filter(id => id !== token))
                    } />
                    <span>{related && '合集 · '}{title}</span>
                  </label>
                  <span className="muted number">
                    {width ? `${width}×${height}` : '尺寸未知'}<br />
                    {weightOf(bytes)} · <a href={page} target="_blank" rel="noreferrer">原页</a>
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="dialog-foot">
          {items.length ? (
            <PressButton className="button" disabled={!chosen.length} onPress={download}>
              下载 {count(chosen.length)} 张到待审核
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

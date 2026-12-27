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
  const [range, setRange] = useState({ offset: 0, total: 0, limit: 0 });
  const [selected, setSelected] = useState<string[]>([]);
  const chosen = items.filter(item => selected.includes(item.token));

  function clearPreview() {
    setItems([]);
    setProblem('');
  }

  async function preview(form: HTMLFormElement, offset = 0) {
    if (reading) return;
    const data = new FormData(form);
    const source = String(data.get('source')).trim();
    if (!source) {
      setProblem('请输入奶蛙 Hub 链接或关键词');
      return;
    }
    setProblem('');
    setReading(true);
    try {
      const limit = Number(data.get('limit'));
      const result = await api.previewDownloads({
        source, limit, offset, catalog: String(data.get('catalog')),
        min_short_edge: Number(data.get('edge')), include_collections: data.has('collections'),
      });
      setRange({ total: result.total, offset, limit });
      setItems(result.items);
      dialogRef.current?.querySelector('ul')?.scrollTo(0, 0);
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
      <form className="dialog-body" onSubmit={event => {
        event.preventDefault();
        if (!items.length) void preview(event.currentTarget);
      }}>
        <fieldset disabled={reading} onChange={clearPreview}>
          <label>
            <span className="label">关键词或奶蛙 Hub 页面链接</span>
            <input
              className="input"
              name="source"
              placeholder="奶蛙、奶蛙 壁纸、奶蛙 大笑"
              onChange={event => setExpandable(event.target.value.split(/\s+/).includes('奶龙'))}
              aria-describedby="download-hint"
              required
              autoFocus
            />
          </label>
          <p className="muted" id="download-hint">支持“系列=奶蛙”“标签=经典表情”。链接只查对应页面，静态 WebP 转为 PNG。</p>
          <label className="download-limit">
            关键词来源
            <select className="input" name="catalog" defaultValue="all">
              <option value="all">全部图源</option>
              <option value="hub">奶蛙 Hub</option>
              <option value="wallpapers">奶蛙壁纸库</option>
            </select>
          </label>
          {expandable && (
            <label className="download-choice">
              <input type="checkbox" name="collections" />
              同时查找 Nailong 合集（含奶蛙，排在最后）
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
            每页张数（1 至 100）
            <input className="input number" name="limit" type="number" min="1" max="100" defaultValue="10" required />
          </label>
        </fieldset>
        {problem && <p className="problem" role="alert">{problem}</p>}
        {items.length > 0 && (
          <>
            <div className="download-limit">
              <button className="button button-small button-quiet" type="button" disabled={reading || !range.offset}
                onClick={event => preview(event.currentTarget.form!, Math.max(0, range.offset - range.limit))}>
                上一页
              </button>
              <span role="status">{reading ? '正在查找…' :
                `${range.offset + 1}–${range.offset + items.length} / ${count(range.total)} 张`}</span>
              <button className="button button-small button-quiet" type="button" disabled={reading || range.offset + items.length >= range.total}
                onClick={event => preview(event.currentTarget.form!, range.offset + range.limit)}>
                下一页
              </button>
            </div>
            <p className="muted">仅下载本页所选图片，翻页后重置勾选。
              {items.some(item => item.related) && '合集图片需手动勾选。'}
            </p>
            <ul aria-label="下载预览">
              {items.map(({ token, title, bytes, width, height, related, page }) => (
                <li key={token}>
                  <label className="download-choice">
                    <input type="checkbox" disabled={reading} checked={selected.includes(token)} onChange={event =>
                      setSelected(event.target.checked ? [...selected, token] : selected.filter(id => id !== token))
                    } />
                    <span>{page.startsWith('https://github.com/') && '壁纸库 · '}{related && '合集 · '}{title}</span>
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
            <PressButton className="button" disabled={reading || !chosen.length} onPress={download}>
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

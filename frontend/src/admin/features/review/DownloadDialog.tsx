import { useEffect, useRef, useState } from 'react';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import type { CrawlStatus, DownloadItem, LargerCandidate } from '../../data/api';
import { api, crawlThumbnail } from '../../data/api';
import { count, weightOf } from '../../format';
import { dismiss, message } from '../../messages';
import { takeDownloads } from './desk';
import type { ChooseLarger } from './intake';

export function DownloadDialog({ onClosed }: { readonly onClosed: () => void }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [reading, setReading] = useState(false);
  const [problem, setProblem] = useState('');
  const [warnings, setWarnings] = useState<readonly string[]>([]);
  const [choice, setChoice] = useState<{ title: string; match: LargerCandidate }>();
  const pending = useRef<((answer: 'keep' | 'skip' | null) => void) | null>(null);
  useEffect(() => () => pending.current?.(null), []);
  const [items, setItems] = useState<readonly DownloadItem[]>([]);
  const [expandable, setExpandable] = useState(false);
  const [web, setWeb] = useState(false);
  const [newSites, setNewSites] = useState(false);
  const [job, setJob] = useState<CrawlStatus>();
  const [jobError, setJobError] = useState('');
  const [changing, setChanging] = useState(false);
  useEffect(() => {
    if (!web || changing) return;
    let active = true;
    let timer: number | undefined;
    async function refresh() {
      try {
        const next = await api.crawlStatus();
        if (!active) return;
        setJobError('');
        setJob(next);
        if (next.running) timer = window.setTimeout(refresh, 2500);
      } catch (error) {
        if (!active) return;
        setJobError((error as Error).message);
        timer = window.setTimeout(refresh, 5000);
      }
    }
    void refresh();
    return () => { active = false; window.clearTimeout(timer); };
  }, [web, changing]);

  async function toggleJob() {
    setChanging(true);
    setProblem('');
    try {
      setJob(await api.setCrawling(!job?.running, newSites));
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setChanging(false);
    }
  }
  const [range, setRange] = useState({ offset: 0, total: 0, limit: 0 });
  const [selected, setSelected] = useState<string[]>([]);
  const chosen = items.filter(item => selected.includes(item.token));

  function clearPreview() {
    setItems([]);
    setWarnings([]);
    setProblem('');
  }

  async function preview(form: HTMLFormElement, offset = 0) {
    if (reading) return;
    const data = new FormData(form);
    const source = String(data.get('source')).trim() || (web ? '奶蛙' : '');
    if (!source) {
      setProblem('请输入奶蛙 Hub 链接或关键词');
      return;
    }
    setProblem('');
    setWarnings([]);
    setReading(true);
    try {
      const limit = Number(data.get('limit'));
      const result = await api.previewDownloads({
        source, limit, offset, catalog: String(data.get('catalog')),
        min_short_edge: Number(data.get('edge')), include_collections: data.has('collections'),
      });
      setRange({ total: result.total, offset, limit });
      setItems(result.items);
      setWarnings(result.warnings ?? []);
      dialogRef.current?.querySelector('ul')?.scrollTo(0, 0);
      setSelected(result.items.filter(item => !item.related && !item.web).map(item => item.token));
      if (!result.items.length) setProblem('没有符合条件的新图片。试试降低短边要求或更换关键词。');
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setReading(false);
    }
  }

  const choose: ChooseLarger = ({ title }, match) => new Promise(resolve => {
    if (!dialogRef.current?.open) return resolve(null);
    if (message.get()?.isProgress) dismiss();
    pending.current = resolve;
    setChoice({ title, match });
  });

  function answer(decision: 'keep' | 'skip') {
    pending.current?.(decision);
    pending.current = null;
    setChoice(undefined);
  }

  async function download() {
    setReading(true);
    try {
      await takeDownloads(chosen, choose);
    } finally {
      dialogRef.current?.close();
    }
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
        <h2 id="download-title">{choice ? '发现更大的相似图' : '爬虫'}</h2>
        <CloseButton />
      </div>
      {choice ? (
        <div className="dialog-body" role="status">
          <p>{choice.title} · {choice.match.width}×{choice.match.height}</p>
          <p>已有相似图 {choice.match.existing.width}×{choice.match.existing.height}。
            保留会把大图另加到待审核，原图不变。跳过后，只要原图还在，就不再推荐这张大图。</p>
          <div className="dialog-foot">
            <PressButton className="button button-quiet" onPress={() => answer('skip')}>跳过大图</PressButton>
            <PressButton className="button" onPress={() => answer('keep')}>保留大图</PressButton>
          </div>
        </div>
      ) : (
      <form className="dialog-body" onSubmit={event => {
        event.preventDefault();
        if (!items.length) void preview(event.currentTarget);
      }}>
        <fieldset disabled={reading} onChange={clearPreview}>
          <label>
            <span className="label">{web ? '筛选跨站候选（留空查看全部）' : '关键词或奶蛙 Hub 页面链接'}</span>
            <input
              className="input"
              name="source"
              placeholder="奶蛙、奶蛙 壁纸、奶蛙 大笑"
              onChange={event => setExpandable(event.target.value.split(/\s+/).includes('奶龙'))}
              aria-describedby="download-hint"
              required={!web}
              autoFocus
            />
          </label>
          <p className="muted" id="download-hint">{web
            ? '按标题、作者或域名筛选。采集每轮最多检查 30 张原图，保留短边至少 1024 像素的候选。'
            : '支持“系列=奶蛙”“标签=经典表情”。链接只查对应页面，静态 WebP 转为 PNG。'}</p>
          <label className="download-limit">
            关键词来源
            <select className="input" name="catalog" defaultValue="all"
              onChange={event => setWeb(event.target.value === 'web')}>
              <option value="all">全部图源</option>
              <option value="hub">奶蛙 Hub</option>
              <option value="wallpapers">奶蛙壁纸库</option>
              <option value="web">跨站采集</option>
            </select>
          </label>
          {web && (
            <div className="crawl-status">
              <div className="download-limit">
                <span>B 站、梗图网、奶蛙导航站等 11 个图源</span>
                <PressButton className="button button-small button-quiet" disabled={changing || !job || !!jobError}
                  onPress={toggleJob}>{job?.running ? '停止采集' : '采集一轮'}</PressButton>
              </div>
              <label className="download-choice">
                <input type="checkbox" checked={newSites} disabled={changing || job?.running}
                  onChange={event => { event.stopPropagation(); setNewSites(event.target.checked); }} />
                只采集新站点（预览仍显示全部缓存）
              </label>
              {jobError && <p className="problem" role="alert">{jobError}，5 秒后重试。</p>}
              {job && !jobError && <p className="muted" role="status">
                缓存 {count(job.ready)} 张 · 待抓取 {count(job.pending)} · 失败 {count(job.failed)}
                <br />重复 {count(job.duplicate)} · 尺寸不足 {count(job.small)} · 不支持 {count(job.unsupported)}
                {job.issue && <><br />最近失败 · {job.issue}</>}
                {job.message && <><br />{job.message}</>}
              </p>}
            </div>
          )}
          {expandable && !web && (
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
        {warnings.map(warning => <p key={warning} className="muted" role="status">{warning}</p>)}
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
              {items.some(item => item.web) && '跨站图片需手动勾选，请核对原页和授权。'}
            </p>
            <ul aria-label="下载预览">
              {items.map(({ token, title, bytes, width, height, related, page, web: cached, credit }) => (
                <li key={token}>
                  <label className="download-choice">
                    <input type="checkbox" disabled={reading} checked={selected.includes(token)} onChange={event =>
                      setSelected(event.target.checked ? [...selected, token] : selected.filter(id => id !== token))
                    } />
                    {cached && <img loading="lazy" src={crawlThumbnail(token)} alt="" />}
                    <span>{!cached && page.startsWith('https://github.com/') && '壁纸库 · '}{related && '合集 · '}{title}
                      {cached && <small>{[new URL(page).hostname, credit].filter(Boolean).join(' · ')}</small>}
                    </span>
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
      )}
    </Dialog>
  );
}

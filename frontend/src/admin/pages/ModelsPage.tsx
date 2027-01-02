// 审核与跑模型共用待审队列。只有按下开始按钮才会创建任务。
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { api, waitingImageOf, type Entry, type Inbox, type ModelReview } from '../data/api';
import { loadInbox } from '../data/status';
import { filterRows, PAGE_SIZE, queueFor, states, type Filter, type Row } from '../features/models/queue';
import { useModelInbox, useModelStatus } from '../features/models/useModelStatus';
import { assessment } from '../features/review/opinion';
import { count, weightOf } from '../format';
import { useTitle } from '../hooks';
import { say } from '../messages';

export function ModelsPage() {
  useTitle('跑模型');
  return <PageData read={loadInbox}>{(inbox) => <Models inbox={inbox} />}</PageData>;
}

function Models({ inbox }: { inbox: Inbox }) {
  const queue = useModelInbox(inbox);
  const [status, setStatus] = useState<ModelReview>();
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const pollNow = useModelStatus(!busy, (next) => {
    queue.sync(next);
    setStatus(next);
    setProblem('');
  }, (error) => {
    setProblem(error.message);
    setStatus((last) => last && { ...last, connected: false, operator: false });
  });

  function refresh() {
    pollNow();
    return queue.refresh();
  }

  async function start(digests: readonly string[]) {
    if (!status?.operator || !status.connected || busy || !digests.length || digests.length > PAGE_SIZE) return;
    setBusy(true);
    try {
      const { queued, skipped } = await api.startModelReview(digests);
      if (skipped) say(`已提交 ${count(queued)} 张，跳过 ${count(skipped)} 张 GIF，请人工审核`);
      else say(queued ? `已提交 ${count(queued)} 张图片，完成后结果会回传到云端` : '所选图片已在模型队列中');
    } finally {
      // 失败也重新确认权限和任务状态。未读到最新状态前禁止再次提交。
      setStatus(undefined);
      setBusy(false);
      pollNow();
    }
  }

  return (
    <main className="page page-models">
      <div className="tools">
        <h1 className="title-large">跑模型</h1>
        <PressButton className="button button-small button-quiet" disabled={busy} onPress={refresh}>
          刷新队列
        </PressButton>
        <Link className="button button-small" to="/review">去审核</Link>
      </div>
      {queue.error && <p className="problem" role="alert">队列刷新失败，仍显示上次的图片。{queue.error}</p>}
      <ModelQueue entries={queue.entries} status={status} problem={problem} busy={busy} start={start} />
    </main>
  );
}

interface QueueProps {
  entries: readonly Entry[];
  status?: ModelReview;
  problem: string;
  busy: boolean;
  start: (digests: readonly string[]) => Promise<void>;
}

export function ModelQueue({ entries, status, problem, busy, start }: QueueProps) {
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const all = useMemo(() => queueFor(entries, status), [entries, status]);
  const matching = filterRows(all, filter, query);
  const pages = Math.ceil(matching.length / PAGE_SIZE);
  const page = Math.max(0, Math.min(index, pages - 1));
  const rows = matching.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const eligible = rows.filter((row) => row.selectable).map(({ entry }) => entry.digest);
  const chosen = eligible.filter((digest) => selected.has(digest));
  if (chosen.length !== selected.size) setSelected(new Set(chosen));
  const canRun = status?.operator && status.connected;

  function changePage(next = 0) {
    setSelected(new Set());
    setIndex(next);
  }

  function toggle(digest: string) {
    const next = new Set(selected);
    if (!next.delete(digest)) next.add(digest);
    setSelected(next);
  }

  const connection = problem ? '连接状态未知' : !status ? '正在读取状态…' :
    status.connected ? '模型电脑已连接' : '模型电脑未连接';
  const help = problem || !status ? problem :
    !status.operator ? '仅可查看。只有指定管理员能启动模型。' :
    !status.connected ? '请先在模型电脑上启动工作程序。' :
    `勾选待审图片，每次最多 ${PAGE_SIZE} 张。再次运行会更新模型建议。`;

  return (
    <>
      <div className="connection" aria-label="模型连接" role="status">
        <b data-connected={status?.connected}>{connection}</b>
        <div>
          {help && <p className={problem ? 'problem' : undefined}>{help}</p>}
          <p className="muted">模型只提供建议，随时可以手动通过或退回。</p>
        </div>
      </div>

      {all.length === 0 ? (
        <section className="empty">
          <h2 className="title">没有待审核图片</h2>
          <p>在审核页或图片页上传后，图片就会出现在这里。</p>
          <Link className="button button-small" to="/review">前往审核页</Link>
        </section>
      ) : (
        <>
          <div className="tools">
            <div className="picks" role="group" aria-label="模型运行状态">
              {(Object.keys(states) as Filter[]).map((key) => {
                const total = key === 'all' ? all.length : all.filter(({ state }) => state === key).length;
                if (key === 'manual' && !total && key !== filter) return null;
                return (
                  <button key={key} className="pick" type="button" aria-pressed={filter === key}
                    onClick={() => { setFilter(key); changePage(); }}>
                    {states[key]}<small>{count(total)}</small>
                  </button>
                );
              })}
            </div>
            <label className="search">
              <Icon name="search" />
              <input type="search" aria-label="搜索待审图片" placeholder="搜索文件名、名称、合集或标签"
                value={query} onChange={(event) => { setQuery(event.target.value); changePage(); }} />
            </label>
          </div>
          <div className="model-actions">
            <h2 className="title-small">待审核图片 <span className="badge">{count(matching.length)}</span></h2>
            {canRun && (
              <>
                <button type="button" className="text-button" disabled={busy || !eligible.length}
                  onClick={() => setSelected(new Set(chosen.length === eligible.length ? [] : eligible))}>
                  {chosen.length && chosen.length === eligible.length ? '取消全选' : '全选本页'}
                </button>
                <span className="number" aria-live="polite">已选 {chosen.length} 张</span>
                <PressButton className="button button-small" disabled={busy || !chosen.length}
                  onPress={() => start(chosen)}>
                  {busy ? '正在提交…' : '开始运行并回传'}
                </PressButton>
              </>
            )}
          </div>
          {rows.length ? (
            <ul className="model-queue" aria-label="待审核图片">
              {rows.map((row) => (
                <QueueItem key={row.entry.digest} row={row} busy={busy}
                  checked={selected.has(row.entry.digest)} toggle={() => toggle(row.entry.digest)} />
              ))}
            </ul>
          ) : (
            <section className="empty">
              <h2 className="title">没有符合条件的图片</h2>
              <button className="button button-small" type="button"
                onClick={() => { setQuery(''); setFilter('all'); changePage(); }}>清除搜索和筛选</button>
            </section>
          )}
          {pages > 1 && (
            <nav className="model-pages" aria-label="待审核图片翻页">
              <button className="button button-small button-quiet" type="button"
                disabled={page === 0} onClick={() => changePage(page - 1)}>上一页</button>
              <span aria-live="polite">第 {page + 1} / {pages} 页</span>
              <button className="button button-small button-quiet" type="button"
                disabled={page + 1 === pages} onClick={() => changePage(page + 1)}>下一页</button>
            </nav>
          )}
        </>
      )}
    </>
  );
}

function QueueItem({ row, checked, busy, toggle }: { row: Row; checked: boolean; busy: boolean; toggle: () => void }) {
  const { entry, job, state, result, selectable } = row;
  const status = job === 'queued' ? '排队中' : job === 'running' ? '运行中' : states[state];
  const link = '/review/' + entry.digest;
  const content = (
    <>
      <img key={entry.name} width="80" height="80" loading="lazy" decoding="async" alt="" src={waitingImageOf(entry.digest) + '?thumbnail=1'} />
      <span>
        <b title={entry.name}>{entry.name}</b>
        <small>{entry.width && entry.height ? `${entry.width}×${entry.height} · ` : ''}{weightOf(entry.bytes)}</small>
      </span>
    </>
  );
  return (
    <li data-selected={checked}>
      {selectable ? (
        <label className="row-button">
          <input type="checkbox" aria-label={`选择 ${entry.name}`} checked={checked} disabled={busy} onChange={toggle} />
          {content}
        </label>
      ) : <Link className="row-button" to={link}>{content}</Link>}
      <div className="model-state">
        <b data-state={state}>{status}</b>
        {row.manual && <small>{row.manual}</small>}
        {result && <small>{job && '上次结果 · '}{result.version}</small>}
      </div>
      {result ? (
        <dl className="model-result">
          <dt>判断</dt><dd>{assessment[result.answer]}</dd>
          <dt>名称</dt><dd>{result.name || '无建议'}</dd>
          <dt>合集</dt><dd>{result.series || '无建议'}</dd>
          <dt>标签</dt><dd>{result.tag.join('、') || '无建议'}</dd>
        </dl>
      ) : (
        <p className="muted">{job === 'failed' ? (selectable ? '未收到结果，可重试或手动审核' : '未收到结果，仍可手动审核') :
          state === 'active' ? '等待结果回传' : '暂无模型建议'}</p>
      )}
      <Link className="text-button" to={link} aria-label={`审核 ${entry.name}`}>审核</Link>
    </li>
  );
}

import { NavIcon } from '../components/NavIcon';
import { useQueueResize } from '../features/review/useQueueResize';
import { useConfirmation } from '../components/useConfirmation';
// 标签页。预览当前图片，批量修改只作用于勾选项。
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { SeriesPicker, TagPicker } from '../components/LabelEditor';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import type { Entry } from '../data/api';
import { waitingImageOf } from '../data/api';
import { decidePlan, preview, renamePlan, savePlan, type Plan, type TagMode, type Undo } from '../features/review/batch';
import { BatchPreview, type Preview } from '../features/review/BatchPreview';
import { defaults, filterEntries } from '../features/review/filters';
import { QueueSteps } from '../features/review/QueueControls';
import { QueueDropdown } from '../features/review/QueueDropdown';
import { ReviewStage } from '../features/review/ReviewStage';
import { ReviewFilters, ReviewOrder, useReviewOptions } from '../features/review/ReviewFilters';
import { useReviewRefresh, loadPreviewPair, readInbox, type StageImages } from '../features/review/desk';
import { observeThumbnail } from '../features/review/thumbnail';
import { labelsFor, numberedSize, useEntryLabels } from '../features/review/opinion';
import { useSuggestions } from '../features/review/useSuggestions';
import { count, weightOf } from '../format';
import { useTitle } from '../hooks';
import type { SeriesChoice, TagChoice } from '../labels';
import { isEnter, LONGEST_NAME, seriesIn, tagsIn } from '../labels';
import { say, tell } from '../messages';

const MODES = {
  add: { label: '添加标签', hint: '保留原有标签，再加上你选的标签。', placeholder: '输入要添加的标签' },
  remove: { label: '移除标签', hint: '只移除你选的标签，其他标签保持不变。', placeholder: '输入要移除的标签' },
  replace: { label: '替换全部标签', hint: '每张图片都将只保留这次选中的标签。', placeholder: '输入替换后的完整标签列表' },
} as const;
const NO_SERIES: SeriesChoice = { chosen: undefined, text: '' };
const NO_TAGS: TagChoice = { chosen: [], text: '' };
const batchQueueWidth = () => window.matchMedia('(max-width: 1180px)').matches ? 240 : 272;

export function BatchReviewPage() {
  useTitle('标签');
  return <PageData read={readInbox} skeleton="batch-review">{() => <BatchReview />}</PageData>;
}

function BatchReview() {
  const { ask, confirmation } = useConfirmation();
  const [dialog, setDialog] = useState<Preview | null>(null);
  const [saving, setSaving] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const queue = useReviewRefresh(!saving && !dialog && !renaming, 'batch');
  const { entries, accepting } = queue.state;
  useSuggestions(queue);
  const pending = useMemo(
    () => entries.filter(({ digest, state }) => state === 'waiting' && !accepting.has(digest)),
    [entries, accepting],
  );
  const options = useReviewOptions(pending);
  const { choices: allNames, version } = options;
  const [query, setQuery] = useState('');
  const [undo, setUndo] = useState<{ run: Undo; count: number; text: string } | null>(null);
  const [filters, setFilters] = useState(defaults);
  const [focused, setFocused] = useState<string>();
  const [editing, setEditing] = useState<'series' | 'tags' | null>(null);
  const [showTop, setShowTop] = useState(false);
  const queueRef = useRef<HTMLDivElement>(null);
  const { deskRef, style: queueStyle, divider } = useQueueResize(
    queueRef, 'batch-queue', '调整待标注图片队列宽度', undefined, batchQueueWidth,
  );
  const waiting = useMemo(() => filterEntries(pending, filters, query), [pending, filters, query, version]);
  const [mode, setMode] = useState<TagMode>('add');
  const [series, setSeries] = useState(NO_SERIES);
  const [tags, setTags] = useState(NO_TAGS);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const anchor = useRef<string | null>(null);
  const chosen = waiting.filter((entry) => selected.has(entry.digest));
  const index = Math.max(0, waiting.findIndex((entry) => entry.digest === focused));
  const current = waiting[index];
  const currentLabels = current && (!chosen.length || (chosen.length === 1 && selected.has(current.digest)))
    ? labelsFor(current) : null;
  const edits = tagsIn(tags);
  const collection = seriesIn(series);
  const flagged = chosen.filter((entry) => entry.restore_issues?.length).length;
  const unsaved = !!edits.length || collection !== undefined;
  const { tagged, grouped, duplicates } = options.stats;
  const tabs = [
    ['all', '全部', pending.length],
    ['untagged', '未标', pending.length - tagged],
    ['tagged', '已标', tagged],
    ['loose', '未设合集', pending.length - grouped],
    ['duplicate', '疑似重复', duplicates],
  ] as const;

  function clearEdits() {
    setTags(NO_TAGS);
    setSeries(NO_SERIES);
    setMode('add');
    setEditing(null);
  }

  const toggle = useCallback((digest: string, checked: boolean, shift: boolean) => {
    const start = shift ? waiting.findIndex((entry) => entry.digest === anchor.current) : -1;
    const end = waiting.findIndex((entry) => entry.digest === digest);
    const range = start < 0
      ? [digest]
      : waiting.slice(Math.min(start, end), Math.max(start, end) + 1).map((entry) => entry.digest);
    anchor.current = digest;
    setFocused(digest);
    setSelected((before) => {
      const next = new Set(before);
      for (const id of range) {
        if (checked) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }, [waiting]);

  function selectAll(all: boolean) {
    anchor.current = null;
    if (!all) setEditing(null);
    setSelected(new Set(all ? waiting.map((entry) => entry.digest) : []));
  }

  function filter(next: typeof filters, text = query) {
    selectAll(false);
    setFocused(undefined);
    queueRef.current?.scrollTo({ top: 0 });
    setFilters(next);
    setQuery(text);
  }

  async function perform({ kind, plan }: Preview, reason: string | null) {
    setDialog(null);
    setSaving(true);
    anchor.current = null;
    try {
      if (kind !== 'edit') {
        const result = await decidePlan(plan, reason);
        setSelected(result.left);
        if (result.changed) setUndo({ run: result.undo, count: result.changed, text: reason ? '重新送审' : '下架' });
        await readInbox();
        const text = `已${reason ? '退回' : '通过'} ${count(result.changed)} 张`;
        if (result.left.size) tell(`${text}，${count(result.left.size)} 张未处理。${result.problem}`, { isProblem: true });
        else say(text);
        return;
      }
      const { changed, skipped, failed, current, undo } = await savePlan(plan);
      if (changed) setUndo({ run: undo, count: changed, text: '还原草稿' });
      const note = skipped ? `，跳过 ${count(skipped)} 张已离开队列的图片` : '';
      if (failed.size) {
        setSelected(failed);
        tell(`${count(failed.size)} 张草稿已改变或保存失败，请核对后重试${note}`, { isProblem: true });
        return;
      }
      setSelected(new Set(filterEntries(current, filters, query).map(({ digest }) => digest)));
      clearEdits();
      say((changed ? `已更新 ${count(changed)} 张待审草稿` : '没有需要更改的草稿') + note);
    } finally {
      setSaving(false);
    }
  }

  const rename = useCallback(async (row: Plan) => {
    if (row.before.name === row.after.name && !row.explicitClear) return;
    setSaving(true);
    try {
      const { skipped, failed, changed, undo } = await savePlan([row]);
      if (skipped) tell('图片已离开待审队列，未修改名称', { isProblem: true });
      else if (failed.size) tell('草稿已改变或无法保存，请核对后重试', { isProblem: true });
      else if (changed) {
        setUndo({ run: undo, count: 1, text: '还原草稿' });
        say(row.after.name ? '已修改名称' : '已清空名称');
      }
    } catch (error) {
      tell((error as Error).message, { isProblem: true });
    } finally {
      setSaving(false);
    }
  }, []);

  function apply() {
    const plan = preview(chosen, { mode: edits.length ? mode : 'add', tags: edits, series: collection });
    setDialog({ title: '修改草稿', plan, kind: 'edit' });
  }

  async function revert() {
    if (!undo || !await ask({
      icon: 'tags', title: undo.text, action: undo.text,
      message: `要${undo.text} ${count(undo.count)} 张吗？已改变的图片会跳过。`,
    })) return;
    setSaving(true);
    try {
      const done = await undo.run();
      setUndo(null);
      await readInbox();
      say(`已${undo.text} ${count(done)} 张，跳过 ${count(undo.count - done)} 张`);
    } finally {
      setSaving(false);
    }
  }

  function move(step: -1 | 1) {
    const next = waiting[index + step];
    if (!next || saving) return;
    setFocused(next.digest);
    const queue = queueRef.current;
    const tile = queue?.children[index + step] as HTMLElement | undefined;
    if (!tile || !queue) return;
    if (queue.contains(document.activeElement)) {
      tile.querySelector('input')?.focus({ preventScroll: true });
    }
    const top = tile.offsetTop - queue.offsetTop;
    if (top < queue.scrollTop) queue.scrollTop = top;
    else if (top + tile.offsetHeight > queue.scrollTop + queue.clientHeight) {
      queue.scrollTop = top + tile.offsetHeight - queue.clientHeight;
    }
  }

  function edit(field: 'series' | 'tags') {
    if (!current) return;
    if (editing !== field && !chosen.length) toggle(current.digest, true, false);
    setEditing(editing === field ? null : field);
  }

  return (
    <main className="page page-batch-review" aria-label="标签">
      {confirmation}
      <div className="batch-workspace page-review" ref={deskRef} style={queueStyle}>
        <aside className="queue-column" aria-label="待审图片队列">
          <div className="batch-options">
            <div className="queue-filters">
              <QueueDropdown name="整理状态" prefix={<span className="queue-filter-label">状态</span>}
                choices={tabs.map(([value, text, total]) => ({ value, label: text + ' ' + count(total) }))}
                value={filters.state} change={(state) => filter({ ...filters, state })} disabled={saving} />
              <ReviewOrder value={filters} change={filter} disabled={saving} />
            </div>
            <label className="search"><Icon name="search" />
              <input type="search" placeholder="搜索待审图片" aria-label="搜索待审图片" value={query}
                disabled={saving} onChange={(e) => filter(filters, e.target.value)} />
            </label>
            <ReviewFilters initial={defaults} options={options} visible={waiting.length} value={filters} disabled={saving} compact
              change={filter} />
            <div className="batch-selection">
              <label>
                <input type="checkbox" checked={!!waiting.length && chosen.length === waiting.length}
                  ref={(box) => { if (box) box.indeterminate = !!chosen.length && chosen.length < waiting.length; }}
                  disabled={saving || !waiting.length} onChange={(event) => selectAll(event.target.checked)} />
                全选 {count(waiting.length)} 张
              </label>
              {chosen.length ? (
                <button type="button" className="text-button" disabled={saving} onClick={() => selectAll(false)}>
                  清空选择
                </button>
              ) : null}
            </div>
          </div>
          <div className="queue-scroll">
            <div className="queue batch-grid" id="batch-queue" role="group" aria-label="待审核图片"
              ref={queueRef} tabIndex={-1} inert={saving}
              onKeyDown={(event) => {
                if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
                if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
                event.preventDefault();
                move(event.key === 'ArrowLeft' ? -1 : 1);
              }}
              onScroll={(event) => setShowTop(event.currentTarget.scrollTop >= 400)}>
              <BatchTiles entries={waiting} current={current?.digest} selected={selected} toggle={toggle} />
            </div>
            {showTop && <button className="queue-back-top" type="button" aria-controls="batch-queue" onClick={() => {
              queueRef.current?.focus({ preventScroll: true });
              queueRef.current?.scrollTo({ top: 0, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
            }}><Icon name="chevron-down" />跳转上方</button>}
          </div>
        </aside>
        {current && divider}
        <section className="batch-focus" aria-label="图片预览与批量编辑">
          {current ? (
            <>
              <div className="review-stage">
                <BatchStage key={current.digest} entry={current} />
                <QueueSteps index={index} total={waiting.length} move={move} disabled={saving || !!dialog} />
              </div>
              <fieldset className="label-editor queue-labels" disabled={saving}>
                <BatchName key={current.digest} entry={current} onRename={rename} onEditing={setRenaming} />
                <button type="button" aria-expanded={editing === 'series'} onClick={() => edit('series')}>
                  合集<span>{collection === null ? '清空合集' : collection || currentLabels?.series || '选择合集'}</span>
                </button>
                <button type="button" aria-expanded={editing === 'tags'} onClick={() => edit('tags')}>
                  标签<span>{edits.length ? MODES[mode].label + ' · ' + edits.join('、') : currentLabels?.tag.join('、') || '选择标签'}</span>
                </button>
                {editing === 'series' && <SeriesPicker names={allNames} choice={series} onChange={setSeries}
                  extra={[['不变', undefined], ['清空', null]]} />}
                {editing === 'tags' && <div role="group" className="batch-tags" aria-label="编辑标签">
                  <div className="tabs" role="group" aria-label="标签操作">
                    {(Object.keys(MODES) as TagMode[]).map((key) => (
                      <button type="button" key={key} aria-pressed={key === mode}
                        onClick={() => setMode(key)}>
                        <NavIcon name={key} />{MODES[key].label}
                      </button>
                    ))}
                  </div>
                  <p className="tag-mode-hint muted" aria-live="polite">{MODES[mode].hint}</p>
                  <TagPicker names={allNames} choice={tags} onChange={setTags} hideLabel placeholder={MODES[mode].placeholder} />
                </div>}
              </fieldset>
            </>
          ) : <div className="empty"><h2 className="title-large">
            {pending.length ? '没有符合条件的待审图片' : '没有待审核的图片'}
          </h2></div>}
          <div className="batch-actions">
            {undo && <PressButton className="text-button" disabled={saving} onPress={revert}>
              撤销上次操作 · {undo.text} {count(undo.count)} 张
            </PressButton>}
            {current && <>
              <div className="batch-count" aria-live="polite">
                <span>已选 {count(chosen.length)} 张</span>
                {!!current.restore_issues?.length && <span className="muted">待修复</span>}
              </div>
              {flagged > 0 && <div className="batch-warning" role="status">
                已选 {count(flagged)} 张疑似有水印或清晰度问题，批量通过将收录原图。
              </div>}
              <div className="batch-buttons">
                {unsaved && <button type="button" className="text-button" disabled={saving} onClick={clearEdits}>
                  清空编辑内容
                </button>}
                <button className="button" type="button" disabled={saving || !chosen.length || !unsaved} onClick={apply}>
                  预览修改
                </button>
                <button className="button button-quiet" type="button" disabled={saving || !chosen.length || unsaved}
                  onClick={() => setDialog({ title: '退回', plan: preview(chosen), kind: 'reject' })}>批量退回</button>
                <button className="button button-quiet" type="button" disabled={saving || !chosen.length || unsaved}
                  onClick={() => setDialog({ title: '通过', plan: preview(chosen), kind: 'accept' })}>批量通过</button>
              </div>
            </>}
          </div>
        </section>
      </div>
      {dialog && <BatchPreview preview={dialog} close={() => setDialog(null)} confirm={(reason) => perform(dialog, reason)} />}
    </main>
  );
}

function BatchStage({ entry }: { entry: Entry }) {
  const [images, setImages] = useState<StageImages>();
  useEffect(() => {
    let active = true;
    const pair = loadPreviewPair(entry);
    Promise.allSettled([pair.original.decode(), pair.restored?.decode()]).then(() => {
      if (active) setImages(pair);
    });
    return () => { active = false; };
  }, [entry]);
  if (!images) return <div className="batch-loading" role="status" aria-label="正在加载预览" />;
  return (
    <ReviewStage entry={entry} images={images} restoreControl={
      <Link className="button button-small stage-restore-button" to={'/review/' + entry.digest} target="_blank"
        rel="noopener" title="在新标签页中单独审核">单独审核</Link>
    } />
  );
}

type Toggle = (digest: string, checked: boolean, shift: boolean) => void;

const BatchTiles = memo(function BatchTiles({ entries, current, selected, toggle }: {
  entries: readonly Entry[];
  current?: string;
  selected: ReadonlySet<string>;
  toggle: Toggle;
}) {
  return entries.map((entry) => (
    <Tile key={entry.digest} entry={entry} active={entry.digest === current}
      checked={selected.has(entry.digest)} onToggle={toggle} />
  ));
});

const Tile = memo(function Tile({ entry, active, checked, onToggle }: {
  entry: Entry;
  active: boolean;
  checked: boolean;
  onToggle: Toggle;
}) {
  const { name, tag, series } = useEntryLabels(entry);
  const details = [series, tag.join('、')].filter(Boolean).join(' · ');
  const scan = entry.restore_issues?.length ? '待修复' : '';
  return (
    <label className="batch-tile queue-tile" aria-current={active || undefined}
      title={[name || entry.name, numberedSize(entry) || weightOf(entry.bytes), details, scan].filter(Boolean).join('\n')}>
      <img ref={observeThumbnail} data-src={waitingImageOf(entry.digest)} alt="" decoding="async" />
      <input type="checkbox" checked={checked} tabIndex={active ? 0 : -1} aria-label={name || entry.name}
        onChange={({ target, nativeEvent }) =>
          onToggle(entry.digest, target.checked, nativeEvent instanceof MouseEvent && nativeEvent.shiftKey)} />
    </label>
  );
});

function BatchName({ entry, onRename, onEditing }: { entry: Entry; onEditing: (value: boolean) => void; onRename: (row: Plan) => Promise<void> }) {
  const labels = useEntryLabels(entry);
  const before = useRef(labels);
  const [value, setValue] = useState<string>();
  return (
    <label title="仅修改当前预览图片的名称">
      名称
      <input id="picture-name" placeholder="未命名" autoComplete="off" maxLength={LONGEST_NAME}
        aria-label="图片名称" value={value ?? labels.name ?? ''}
        onFocus={() => { onEditing(true); before.current = labels; }}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
          if (event.key === 'Escape') { setValue(undefined); return; }
          if (!isEnter(event)) return;
          event.preventDefault();
          event.currentTarget.blur();
        }}
        onBlur={(event) => {
          onEditing(false);
          const text = event.currentTarget.value;
          setValue(undefined);
          if (value !== undefined) void onRename(renamePlan(entry, before.current, text));
        }} />
    </label>
  );
}

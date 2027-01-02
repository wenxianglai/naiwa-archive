// 待审网格。整理草稿和正式审核是独立操作。
import { memo, useCallback, useMemo, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { SeriesPicker, TagPicker } from '../components/LabelEditor';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import type { Entry } from '../data/api';
import { waitingThumbnailOf } from '../data/api';
import { decidePlan, preview, renamePlan, savePlan, type Plan, type TagMode, type Undo } from '../features/review/batch';
import { BatchPreview, type Preview } from '../features/review/BatchPreview';
import { defaults, filterEntries } from '../features/review/filters';
import { ReviewFilters, useReviewOptions } from '../features/review/ReviewFilters';
import { readInbox, useReviewRefresh } from '../features/review/desk';
import { numberedSize, useEntryLabels } from '../features/review/opinion';
import { useSuggestions } from '../features/review/useSuggestions';
import { count, weightOf } from '../format';
import { useTitle } from '../hooks';
import type { SeriesChoice, TagChoice } from '../labels';
import { isEnter, LONGEST_NAME, seriesIn, tagsIn } from '../labels';
import { say, tell } from '../messages';

const NO_TAGS: TagChoice = { chosen: [], text: '' };
const KEEP_SERIES: SeriesChoice = { chosen: undefined, text: '' };

export function BatchReviewPage() {
  useTitle('批量加标签');
  return <PageData read={readInbox}>{() => <BatchReview />}</PageData>;
}

function BatchReview() {
  const { state } = useLocation();
  const [dialog, setDialog] = useState<Preview | null>(null);
  const [saving, setSaving] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const queue = useReviewRefresh(!saving && !dialog && !renaming, 'batch');
  const { entries, accepting } = queue.state;
  const pending = useMemo(
    () => entries.filter(({ digest, state }) => state === 'waiting' && !accepting.has(digest)),
    [entries, accepting],
  );
  const options = useReviewOptions(pending);
  const { choices: allNames, version } = options;
  const [filters, setFilters] = useState(defaults);
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState<TagMode>('add');
  const [undo, setUndo] = useState<{ run: Undo; count: number; text: string } | null>(null);
  const waiting = useMemo(() => filterEntries(pending, filters, query), [pending, filters, query, version]);
  const [expanded, setExpanded] = useState(false);
  const [tags, setTags] = useState(NO_TAGS);
  const [series, setSeries] = useState(KEEP_SERIES);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const anchor = useRef<string | null>(null);
  useSuggestions(queue);
  const chosen = waiting.filter((entry) => selected.has(entry.digest));
  const flagged = chosen.filter((entry) => entry.restore_issues?.length).length;
  const additions = tagsIn(tags);
  const collection = seriesIn(series);
  const action = mode === 'remove' ? '移除标签' : mode === 'replace' ? '替换全部标签'
    : additions.length || collection === undefined ? '添加标签' : collection === null ? '清除合集' : '设置合集';
  const unsaved = !!additions.length || collection !== undefined;
  const incomplete = mode !== 'add' && !additions.length;
  const actionLabel = additions.length && collection !== undefined
    ? action + (collection === null ? '并清除合集' : '并设置合集') : action;

  const toggle = useCallback((digest: string, checked: boolean, shift: boolean) => {
    const start = shift ? waiting.findIndex((entry) => entry.digest === anchor.current) : -1;
    const end = waiting.findIndex((entry) => entry.digest === digest);
    const range = start < 0
      ? [digest]
      : waiting.slice(Math.min(start, end), Math.max(start, end) + 1).map((entry) => entry.digest);
    anchor.current = digest;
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
    setSelected(new Set(all ? waiting.map((entry) => entry.digest) : []));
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
      setTags(NO_TAGS);
      setSeries(KEEP_SERIES);
      setMode('add');
      setExpanded(false);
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
    const plan = preview(chosen, { mode, tags: additions, series: collection });
    const change: Preview = { title: actionLabel, plan, kind: 'edit' };
    if (mode !== 'add' || collection === null || plan.some(({ before, after }) => before.series && before.series !== after.series)) {
      setDialog(change);
    } else return perform(change, null);
  }

  async function revert() {
    if (!undo || !window.confirm(`要${undo.text} ${count(undo.count)} 张吗？已改变的图片会跳过。`)) return;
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

  return (
    <main className="page page-batch-review">
      <div className="tools">
        <h1 className="title">批量加标签</h1>
        <Link className="button button-quiet button-small" to={state?.digest ? `/review/${state.digest}` : '/review'}>
          <Icon name="chevron-left" />返回审核
        </Link>
        <p className="muted">草稿保存在当前浏览器。添加标签后仍可继续选图，确认通过才会收录。</p>
      </div>
      {undo && <PressButton className="text-button batch-undo" disabled={saving} onPress={revert}>
        撤销上次操作 · {undo.text} {count(undo.count)} 张
      </PressButton>}
      {pending.length === 0 ? (
        <section className="empty"><h2 className="title-large">没有待审核的图片</h2></section>
      ) : (
        <>
          <ReviewFilters initial={defaults} options={options} visible={waiting.length} value={filters} disabled={saving}
            change={(next) => { selectAll(false); setFilters(next); }} />
          <div className="batch-controls" data-expanded={expanded || unsaved}>
            <button className="batch-expand text-button" type="button" hidden={unsaved} aria-expanded={expanded}
              onClick={() => setExpanded(!expanded)}>{expanded ? '收起编辑' : '编辑标签和合集'}</button>
            <div className="batch-mode">
              <div className="tabs">
                {(['add', 'remove', 'replace'] as const).map((key, i) => (
                  <button type="button" key={key} aria-pressed={key === mode} disabled={saving}
                    onClick={() => setMode(key)}>{['追加', '移除', '替换全部'][i]}</button>
                ))}
              </div>
              <label className="search"><Icon name="search" />
                <input type="search" placeholder="搜索待审图片" aria-label="搜索待审图片" value={query}
                  disabled={saving} onChange={(e) => { selectAll(false); setQuery(e.target.value); }} />
              </label>
            </div>
            <fieldset className="label-editor" disabled={saving}>
              <TagPicker names={allNames} choice={tags} onChange={setTags} />
              <SeriesPicker
                names={allNames}
                choice={series}
                onChange={setSeries}
                extra={[['不改合集', undefined], ['清除合集', null]]}
              />
            </fieldset>
            <div className="batch-actions">
              <span className="title-small">待审核 <span className="badge">{count(waiting.length)}</span></span>
              <button
                className="text-button"
                type="button"
                disabled={saving || chosen.length === waiting.length}
                onClick={() => selectAll(true)}
              >
                全选
              </button>
              <button
                className="text-button"
                type="button"
                disabled={saving || !chosen.length}
                onClick={() => selectAll(false)}
              >
                清空选择
              </button>
              <button className="text-button" type="button" disabled={saving || !waiting.length}
                onClick={() => {
                  anchor.current = null;
                  setSelected(new Set(waiting.filter((row) => !selected.has(row.digest)).map((row) => row.digest)));
                }}>反选</button>
              <span className="muted range-tip">Shift 连选</span>
              <span className="selection-count" aria-live="polite">已选 {count(chosen.length)} 张</span>
              <button className="button button-small button-quiet" type="button" disabled={saving || !chosen.length || unsaved}
                onClick={() => setDialog({ title: '退回', plan: preview(chosen), kind: 'reject' })}>批量退回</button>
              <button className="button button-small button-quiet" type="button" disabled={saving || !chosen.length || unsaved}
                onClick={() => setDialog({ title: '通过', plan: preview(chosen), kind: 'accept' })}>批量通过</button>
              <PressButton
                className="button button-small"
                onPress={apply}
                disabled={saving || !chosen.length || !unsaved || incomplete}
              >
                {saving ? '处理中…' : actionLabel}
              </PressButton>
            </div>
          </div>
          {unsaved && <p className="muted">请先应用或清空编辑内容，再通过或退回图片。</p>}
          {flagged > 0 && (
            <p className="muted" role="status">
              已选图片中有 {count(flagged)} 张疑似有水印或清晰度问题。批量通过将收录原图。
            </p>
          )}
          {waiting.length === 0 && <p className="muted">没有符合条件的待审图片，请调整筛选或搜索。</p>}
          <div className="batch-grid" role="group" aria-label="待审核图片" inert={saving}>
            {waiting.map((entry) => (
              <Tile key={entry.digest} entry={entry} checked={selected.has(entry.digest)} onToggle={toggle}
                onRename={rename} onEditing={setRenaming} />
            ))}
          </div>
        </>
      )}
      {dialog && <BatchPreview preview={dialog} close={() => setDialog(null)} confirm={(reason) => perform(dialog, reason)} />}
    </main>
  );
}

interface TileProps {
  readonly entry: Entry;
  readonly checked: boolean;
  readonly onRename: (row: Plan) => Promise<void>;
  readonly onEditing: (editing: boolean) => void;
  readonly onToggle: (digest: string, checked: boolean, shift: boolean) => void;
}

const Tile = memo(function Tile({ entry, checked, onToggle, onRename, onEditing }: TileProps) {
  const labels = useEntryLabels(entry);
  const { name, tag, series } = labels;
  const [editing, setEditing] = useState<Pick<Plan, 'entry' | 'before'> | null>(null);
  const changed = useRef(false);
  const id = 'choose-' + entry.digest;
  const fileInfo = numberedSize(entry);
  const details = [series, tag.join('、')].filter(Boolean).join(' · ');
  return (
    <div className="batch-tile" title={[entry.name, details].filter(Boolean).join('\n')}>
      <label htmlFor={id}>
        <img key={entry.name} src={waitingThumbnailOf(entry)} alt="" loading="lazy" decoding="async" />
      </label>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        aria-label={entry.name}
        onChange={({ target, nativeEvent }) =>
          onToggle(entry.digest, target.checked, nativeEvent instanceof MouseEvent && nativeEvent.shiftKey)}
      />
      <div className="tile-name">
        {editing ? (
          <input type="text" autoFocus autoComplete="off" aria-label="图片名称" placeholder="未命名"
            defaultValue={editing.before.name ?? ''} maxLength={LONGEST_NAME}
            onFocus={(event) => event.currentTarget.select()}
            onChange={() => { changed.current = true; }}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
              if (event.key === 'Escape') changed.current = false;
              else if (!isEnter(event)) return;
              event.preventDefault();
              event.currentTarget.blur();
            }}
            onBlur={(event) => {
              onEditing(false);
              setEditing(null);
              if (changed.current) void onRename(renamePlan(editing.entry, editing.before, event.currentTarget.value));
            }}
          />
        ) : (
          <>
            <label htmlFor={id} title={name ?? '未命名'}><b>{name ?? '未命名'}</b></label>
            <button type="button" title="修改名称" aria-label={`修改名称，${name ?? entry.name}`}
              onClick={() => { changed.current = false; onEditing(true); setEditing({ entry, before: labels }); }}>
              <Icon name="pencil" />
            </button>
          </>
        )}
      </div>
      <label htmlFor={id}>
        <small>{entry.media_type === 'gif' && 'GIF · '}{fileInfo || weightOf(entry.bytes)}{entry.width ? ` · ${entry.width}×${entry.height}` : ''}</small>
        <small>{details || '暂无标签和合集'}</small>
      </label>
    </div>
  );
});

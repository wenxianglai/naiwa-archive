// 批量整理待审草稿。通过、退回仍在原来的审核台。
import { memo, useCallback, useMemo, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { SeriesPicker, TagPicker } from '../components/LabelEditor';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import type { Entry } from '../data/api';
import { waitingImageOf } from '../data/api';
import { names } from '../data/library';
import { applyLabels } from '../features/review/batch';
import { desk, readInbox } from '../features/review/desk';
import { labelsFor, numberedSize, reviewName, useEntryLabels } from '../features/review/opinion';
import { count } from '../format';
import { useTitle } from '../hooks';
import type { SeriesChoice, TagChoice } from '../labels';
import { seriesIn, tagsIn } from '../labels';
import { say, tell } from '../messages';

const NO_TAGS: TagChoice = { chosen: [], text: '' };
const KEEP_SERIES: SeriesChoice = { chosen: undefined, text: '' };

export function BatchReviewPage() {
  useTitle('批量加标签');
  return <PageData read={readInbox}>{() => <BatchReview />}</PageData>;
}

function BatchReview() {
  const { state } = useLocation();
  const { entries, accepting } = desk.use();
  const waiting = useMemo(
    () => entries.filter(({ digest, state }) => state === 'waiting' && !accepting.has(digest)),
    [entries, accepting],
  );
  const allNames = names.use();
  const [tags, setTags] = useState(NO_TAGS);
  const [series, setSeries] = useState(KEEP_SERIES);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [saving, setSaving] = useState(false);
  const anchor = useRef<string | null>(null);
  const chosen = waiting.filter((entry) => selected.has(entry.digest));
  const additions = tagsIn(tags);
  const collection = seriesIn(series);
  const action = collection ? (additions.length ? '添加标签并设置合集' : '设置合集') : '添加标签';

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

  async function apply() {
    if (collection) {
      const conflicts = chosen.filter((entry) => {
        const current = labelsFor(entry).series;
        return current && current !== collection;
      });
      if (conflicts.length) {
        const question = `有 ${count(conflicts.length)} 张已有其他合集。要改为「${collection}」吗？`;
        if (!window.confirm(question)) return;
      }
    }
    setSaving(true);
    const { changed, failed, current, skipped } = await applyLabels(chosen, additions, collection)
      .finally(() => setSaving(false));
    const note = skipped ? `已跳过 ${count(skipped)} 张已离开待审队列的图片` : '';
    if (failed.size) {
      setSelected(failed);
      anchor.current = null;
      const problem = `有 ${count(failed.size)} 张草稿保存失败，已选中。请检查浏览器存储空间后重试`;
      tell([note, problem].filter(Boolean).join('。'), { isProblem: true });
      return;
    }
    if (skipped) {
      setSelected(new Set(current.map(({ digest }) => digest)));
      anchor.current = null;
      if (!current.length) return say(note);
    }
    setTags(NO_TAGS);
    setSeries(KEEP_SERIES);
    const result = changed ? `已更新 ${count(changed)} 张待审草稿` : '选中的图片已有这些标签和合集';
    say([result, note].filter(Boolean).join('，'));
  }

  return (
    <main className="page page-batch-review">
      <div className="tools">
        <h1 className="title">批量加标签</h1>
        <Link className="button button-quiet button-small" to={state?.digest ? `/review/${state.digest}` : '/review'}>
          <Icon name="chevron-left" />返回审核
        </Link>
        <p className="muted">保留已有标签。草稿保存在当前浏览器，图片仍需审核。</p>
      </div>
      {waiting.length === 0 ? (
        <section className="empty"><h2 className="title-large">没有待审核的图片</h2></section>
      ) : (
        <>
          <div className="batch-controls">
            <fieldset className="label-editor" disabled={saving}>
              <TagPicker names={allNames} choice={tags} onChange={setTags} />
              <SeriesPicker
                names={allNames}
                choice={series}
                onChange={setSeries}
                extra={[['不改合集', undefined]]}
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
              <span className="muted range-tip">按住 Shift 点击可连选</span>
              <span className="selection-count" aria-live="polite">已选 {count(chosen.length)} 张</span>
              <PressButton
                className="button button-small"
                onPress={apply}
                disabled={saving || !chosen.length || (!additions.length && !collection)}
              >
                {saving ? '正在核对待审状态…' : action}
              </PressButton>
            </div>
          </div>
          <div className="batch-grid" role="group" aria-label="待审核图片" inert={saving}>
            {waiting.map((entry) => (
              <Tile key={entry.digest} entry={entry} checked={selected.has(entry.digest)} onToggle={toggle} />
            ))}
          </div>
        </>
      )}
    </main>
  );
}

interface TileProps {
  readonly entry: Entry;
  readonly checked: boolean;
  readonly onToggle: (digest: string, checked: boolean, shift: boolean) => void;
}

const Tile = memo(function Tile({ entry, checked, onToggle }: TileProps) {
  const { name, tag, series } = useEntryLabels(entry);
  const fileInfo = numberedSize(entry);
  const details = [series, tag.join('、')].filter(Boolean).join(' · ');
  return (
    <label className="batch-tile" title={[entry.name, details].filter(Boolean).join('\n')}>
      <img src={waitingImageOf(entry.digest)} alt="" loading="lazy" decoding="async" />
      <input
        type="checkbox"
        checked={checked}
        aria-label={entry.name}
        onChange={({ target, nativeEvent }) =>
          onToggle(entry.digest, target.checked, nativeEvent instanceof MouseEvent && nativeEvent.shiftKey)}
      />
      <b>{name ?? (fileInfo ? reviewName(entry.name) : entry.name)}</b>
      {fileInfo && <small>{fileInfo}</small>}
      <small>{details || '暂无标签和合集'}</small>
    </label>
  );
});

import { useState } from 'react';
import { Icon } from '../../../components/Icon';
import { SeriesPicker, TagPicker } from '../../components/LabelEditor';
import type { Names } from '../../data/api';
import { useKeys } from '../../hooks';
import { labelsIn, LONGEST_NAME, type LabelField, type LabelForm } from '../../labels';

interface Props {
  names: Names;
  form: LabelForm;
  disabled?: boolean;
  autoFocus?: LabelField | null;
  onChange: (form: LabelForm) => void;
}

export function QueueLabels({ form, names, disabled, autoFocus, onChange }: Props) {
  const [editing, setEditing] = useState<'series' | 'tags' | null>(autoFocus === 'tags' ? 'tags' : null);
  const { series, tag } = labelsIn(form);
  return (
    <fieldset className="label-editor queue-labels" disabled={disabled}>
      <label>
        名称
        <input id="picture-name" placeholder="给它起个名字" autoComplete="off" maxLength={LONGEST_NAME}
          value={form.name} autoFocus={autoFocus === 'name'}
          onChange={(event) => onChange({ ...form, name: event.target.value })} />
      </label>
      <button type="button" aria-expanded={editing === 'series'}
        onClick={() => setEditing(editing === 'series' ? null : 'series')}>
        合集<span>{series || '选择合集'}</span>
      </button>
      <button type="button" aria-expanded={editing === 'tags'}
        onClick={() => setEditing(editing === 'tags' ? null : 'tags')}>
        标签<span>{tag.join('、') || '选择标签'}</span>
      </button>
      {editing === 'series' && <SeriesPicker names={names} choice={form.series} hideLabel
        onChange={(series) => onChange({ ...form, series })} />}
      {editing === 'tags' && <TagPicker names={names} choice={form.tags} hideLabel autoFocus={autoFocus === 'tags'}
        onChange={(tags) => onChange({ ...form, tags })} />}
    </fieldset>
  );
}

export function revealSelection(node: HTMLButtonElement | null) {
  node?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

interface Steps {
  index: number;
  total: number;
  move: (step: -1 | 1) => void;
  disabled?: boolean;
}

export function QueueSteps({ index, total, move, disabled }: Steps) {
  useKeys((event) => {
    if (event.defaultPrevented || disabled || event.altKey || event.metaKey || event.ctrlKey || event.isComposing ||
        !(event.target instanceof HTMLElement) || event.target.closest('select, input, textarea, dialog, [contenteditable], [role=tab]')) return;
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const step = event.key === 'ArrowLeft' ? -1 : 1;
    if (index + step >= 0 && index + step < total) move(step);
  });
  return (
    <div className="queue-steps">
      <button type="button" className="icon-button" aria-label="上一项" disabled={disabled || index <= 0}
        onClick={() => move(-1)}><Icon name="chevron-left" /></button>
      <button type="button" className="icon-button" aria-label="下一项" disabled={disabled || index >= total - 1}
        onClick={() => move(1)}><Icon name="chevron-right" /></button>
    </div>
  );
}

// 写名称、选合集和标签的控件。审核页和图片页的编辑弹窗用整个，批量修改只用后两个。内容的样子见 labels.ts。
import type { ComponentPropsWithoutRef, KeyboardEvent, ReactNode } from 'react';
import { useState } from 'react';
import type { Names } from '../data/api';
import type { LabelField, LabelForm, SeriesChoice, TagChoice } from '../labels';
import { isEnter, LONGEST_NAME, tagsIn } from '../labels';

// 默认只显示前 12 个常用标签，点击「更多标签」再展开其余标签。
const INITIAL_TAGS = 12;

/** 上面写着 label 的一组控件 */
export function Group({ label, hideLabel, children }: { label: string; hideLabel?: boolean; children: ReactNode }) {
  return (
    <div role="group" aria-label={label}>
      {!hideLabel && <span className="label">{label}</span>}
      {children}
    </div>
  );
}

interface PickProps {
  readonly isChosen: boolean;
  readonly autoFocus?: boolean;
  readonly disabled?: boolean;
  readonly onClick: () => void;
  readonly children: ReactNode;
}

/** 一个可以选中的名字 */
export function Pick({ isChosen, ...props }: PickProps) {
  return <button className="pick" type="button" aria-pressed={isChosen} {...props} />;
}

interface NameInputProps extends Omit<ComponentPropsWithoutRef<'input'>, 'onChange'> {
  readonly placeholder: string;
  readonly onText: (text: string) => void;
}

/** 写新合集、新标签的小输入框 */
function NameInput({ onText, ...props }: NameInputProps) {
  return (
    <input
      className="small-input"
      type="text"
      autoComplete="off"
      aria-label={`${props.placeholder}，按回车添加`}
      {...props}
      onChange={(event) => onText(event.target.value)}
    />
  );
}

interface SeriesPickerProps {
  readonly names: Names;
  readonly choice: SeriesChoice;
  readonly hideLabel?: boolean;
  /** 排在最前面、不是合集的选项。再按一次选好的，就变回第一个。没有的话，就变回不放进合集 */
  readonly extra?: readonly (readonly [label: string, value: null | undefined])[];
  readonly onChange: (choice: SeriesChoice) => void;
}

/** 选一个合集，或者写一个新的 */
export function SeriesPicker({ names, choice: { chosen, text }, hideLabel, extra = [], onChange }: SeriesPickerProps) {
  // 还没有图片在用的新合集，不在 names 里。不选它了也留着，还能再选回来
  const [written, setWritten] = useState(chosen ? [chosen] : []);
  const [expanded, setExpanded] = useState(false);
  // 模型可能在控件打开后才选好，保留新选项，不重置正在输入的控件。
  if (chosen && !written.includes(chosen)) setWritten([...written, chosen]);
  const series = [...new Set([...written, ...names.series.map(({ name }) => name), ...(chosen ? [chosen] : [])])];
  const options = [...extra, ...series.map((name) => [name, name] as const)];
  const initialCount = Math.max(INITIAL_TAGS, extra.length + written.length);
  const shown = expanded ? options : options.slice(0, initialCount);
  const hasMore = options.length > initialCount;
  const nothing = extra[0] ? extra[0][1] : null;

  function handleKeyDown(event: KeyboardEvent) {
    if (!isEnter(event)) return;
    event.preventDefault();
    const name = text.trim();
    if (!name) return;
    setWritten([name, ...written.filter((value) => value !== name)]);
    onChange({ chosen: name, text: '' });
  }

  return (
    <Group label="合集" hideLabel={hideLabel}>
      <NameInput
        placeholder="新合集"
        maxLength={LONGEST_NAME}
        value={text}
        onText={(next) => onChange({ chosen, text: next })}
        onKeyDown={handleKeyDown}
      />
      <div className="picks">
        {shown.map(([label, value]) => (
          <Pick
            key={typeof value === 'string' ? 'series:' + value : String(value)}
            isChosen={value === chosen}
            onClick={() => onChange({ chosen: value === chosen ? nothing : value, text: '' })}
          >
            {label}
          </Pick>
        ))}
        {hasMore && (
          <button
            className="pick"
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? '收起合集' : '更多合集'}
          </button>
        )}
      </div>
    </Group>
  );
}

interface TagPickerProps {
  readonly names: Names;
  readonly choice: TagChoice;
  readonly placeholder?: string;
  readonly label?: string;
  readonly hideLabel?: boolean;
  readonly autoFocus?: boolean;
  readonly onChange: (choice: TagChoice) => void;
}

/** 选几个标签，或者写新的，一次可以写几个，用逗号分开。选好的都在下面的一排里，再按一下去掉 */
export function TagPicker({ names, choice, label = '标签', placeholder = '加一个标签', hideLabel, autoFocus, onChange }: TagPickerProps) {
  const { chosen, text } = choice;
  // 初始选中项靠前。滚动点选时保持按钮位置，图库、草稿和新输入的标签按名称去重。
  const [written, setWritten] = useState<readonly string[]>(chosen);
  const [expanded, setExpanded] = useState(false);
  const popular = [...names.tag].sort((a, b) => b.count - a.count).map(({ name }) => name);
  const ideas = [...new Set([...written, ...popular, ...chosen])];
  const initialCount = Math.max(INITIAL_TAGS, new Set([...written, ...chosen]).size);
  const shown = expanded ? ideas : ideas.slice(0, initialCount);
  const hasMore = ideas.length > initialCount;

  function choose(tags: readonly string[]) {
    const added = tags.filter((tag) => !chosen.includes(tag));
    if (added.length) {
      setWritten([...new Set([...added, ...written])]);
    }
    onChange({ chosen: tags, text: '' });
  }
  function handleKeyDown(event: KeyboardEvent) {
    if (!isEnter(event)) return;
    event.preventDefault();
    choose(tagsIn(choice));
  }

  return (
    <Group label={label} hideLabel={hideLabel}>
      <NameInput
        placeholder={placeholder}
        autoFocus={autoFocus}
        value={text}
        onText={(next) => onChange({ chosen, text: next })}
        onKeyDown={handleKeyDown}
      />
      {ideas.length > 0 && (
        <div className="picks picks-small">
          {shown.map((name) => (
            <Pick
              key={name}
              isChosen={chosen.includes(name)}
              onClick={() =>
                onChange({ chosen: chosen.includes(name) ? chosen.filter((other) => other !== name) : [...chosen, name], text })
              }
            >
              {name}
            </Pick>
          ))}
          {hasMore && (
            <button
              className="pick"
              type="button"
              aria-expanded={expanded}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? '收起标签' : '更多标签'}
            </button>
          )}
        </div>
      )}
    </Group>
  );
}

interface LabelEditorProps {
  readonly names: Names;
  readonly form: LabelForm;
  readonly disabled?: boolean;
  /** 刚才正在写上一张图片的哪一格，就接着在这里写那一格 */
  readonly autoFocus?: LabelField | null;
  readonly onChange: (form: LabelForm) => void;
}

/** 改一张图片的名称、合集和标签。换到别的图片时给它一个新的 key，不然上一张写过的新合集和新标签还在 */
export function LabelEditor({ names, form, disabled, autoFocus, onChange }: LabelEditorProps) {
  return (
    <fieldset className="label-editor" disabled={disabled}>
      <div className="field">
        <label className="label" htmlFor="picture-name">
          名称
        </label>
        <input
          className="input"
          id="picture-name"
          type="text"
          autoComplete="off"
          placeholder="给它起个名字"
          maxLength={LONGEST_NAME}
          autoFocus={autoFocus === 'name'}
          value={form.name}
          onChange={(event) => onChange({ ...form, name: event.target.value })}
        />
      </div>
      <SeriesPicker names={names} choice={form.series} onChange={(series) => onChange({ ...form, series })} />
      <TagPicker
        names={names}
        choice={form.tags}
        autoFocus={autoFocus === 'tags'}
        onChange={(tags) => onChange({ ...form, tags })}
      />
    </fieldset>
  );
}

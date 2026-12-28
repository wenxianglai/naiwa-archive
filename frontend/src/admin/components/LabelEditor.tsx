// 写名称、选合集和标签的控件。审核页和图片页的编辑弹窗用整个，批量修改只用后两个。内容的样子见 labels.ts。
import type { ComponentPropsWithoutRef, KeyboardEvent, ReactNode } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import type { Names } from '../data/api';
import { useMenu } from '../hooks';
import type { LabelField, LabelForm, SeriesChoice, TagChoice } from '../labels';
import { isEnter, LONGEST_NAME, tagsIn } from '../labels';

// 保留原来 12 个常用标签排版后的高度，额外的行在控件内滚动。
const INITIAL_TAGS = 12;

function useTagViewport(options: readonly string[]) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) return;
    function measure() {
      if (!list) return;
      const edge = list.children[INITIAL_TAGS - 1];
      if (edge && list.clientWidth) {
        const height = edge.getBoundingClientRect().bottom - list.children[0].getBoundingClientRect().top;
        list.style.setProperty('--tag-rows', Math.ceil(height) + 'px');
      } else list.style.removeProperty('--tag-rows');
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, [options.join('\0')]);
  return ref;
}

/** 上面写着 label 的一组控件 */
export function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label}>
      <span className="label">{label}</span>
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
  /** 排在最前面、不是合集的选项。再按一次选好的，就变回第一个。没有的话，就变回不放进合集 */
  readonly extra?: readonly (readonly [label: string, value: null | undefined])[];
  readonly onChange: (choice: SeriesChoice) => void;
}

/** 选一个合集，或者写一个新的 */
export function SeriesPicker({ names, choice: { chosen, text }, extra = [], onChange }: SeriesPickerProps) {
  // 还没有图片在用的新合集，不在 names 里。不选它了也留着，还能再选回来
  const [written, setWritten] = useState(chosen ? [chosen] : []);
  const series = [...new Set([...written, ...names.series.map(({ name }) => name), ...(chosen ? [chosen] : [])])];
  const options = [...extra, ...series.map((name) => [name, name] as const)];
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
    <Group label="合集">
      <NameInput
        placeholder="新合集"
        maxLength={LONGEST_NAME}
        value={text}
        onText={(next) => onChange({ chosen, text: next })}
        onKeyDown={handleKeyDown}
      />
      <div className="picks">
        {options.map(([label, value]) => (
          <Pick
            key={typeof value === 'string' ? 'series:' + value : String(value)}
            isChosen={value === chosen}
            onClick={() => onChange({ chosen: value === chosen ? nothing : value, text: '' })}
          >
            {label}
          </Pick>
        ))}
      </div>
    </Group>
  );
}

interface TagPickerProps {
  readonly names: Names;
  readonly choice: TagChoice;
  readonly label?: string;
  readonly autoFocus?: boolean;
  readonly onChange: (choice: TagChoice) => void;
}

/** 选几个标签，或者写新的，一次可以写几个，用逗号分开。选好的都在下面的一排里，再按一下去掉 */
export function TagPicker({ names, choice, label = '标签', autoFocus, onChange }: TagPickerProps) {
  const { chosen, text } = choice;
  // 初始选中项靠前。滚动点选时保持按钮位置，图库、草稿和新输入的标签按名称去重。
  const [written, setWritten] = useState<readonly string[]>(chosen);
  const popular = [...names.tag].sort((a, b) => b.count - a.count).map(({ name }) => name);
  const ideas = [...new Set([...written, ...popular, ...chosen])];
  const viewport = useTagViewport(ideas);
  const words = text.trim().toLowerCase();
  const matches = ideas.filter((name) => !chosen.includes(name) && name.toLowerCase().includes(words));
  const menu = useMenu(matches, (name) => choose([...chosen, name]));

  function choose(tags: readonly string[]) {
    const added = tags.filter((tag) => !chosen.includes(tag));
    if (added.length) {
      setWritten([...new Set([...added, ...written])]);
      if (viewport.current) viewport.current.scrollTop = 0;
    }
    onChange({ chosen: tags, text: '' });
  }
  function handleText(next: string) {
    menu.setOpen(true);
    onChange({ chosen, text: next });
  }
  function handleKeyDown(event: KeyboardEvent) {
    menu.handleKeyDown(event);
    if (event.defaultPrevented || !isEnter(event)) return;
    event.preventDefault();
    menu.setOpen(false);
    choose(tagsIn(choice));
  }

  return (
    <Group label={label}>
      <div className="tag-list">
        <div className="tag-input-wrap">
          <NameInput
            placeholder="加一个标签"
            role="combobox"
            autoFocus={autoFocus}
            value={text}
            onText={handleText}
            onFocus={() => menu.setOpen(true)}
            onBlur={() => menu.setOpen(false)}
            onKeyDown={handleKeyDown}
            {...menu.trigger}
          />
          {menu.isOpen && (
            <ul className="tag-menu" aria-label="已经有的标签" {...menu.list}>
              {matches.map((name, index) => (
                <li key={name} aria-selected={false} {...menu.optionAt(index)}>
                  {name}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {ideas.length > 0 && (
        <div ref={viewport} className="picks picks-small">
          {ideas.map((name) => (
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

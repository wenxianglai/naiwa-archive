// 写名称、选合集和标签的控件。审核页和图片页的编辑弹窗用整个，批量修改只用后两个。内容的样子见 labels.ts。
import type { ComponentPropsWithoutRef, KeyboardEvent, ReactNode } from 'react';
import { useState } from 'react';
import { OptionList } from '../../components/OptionList';
import type { Names } from '../data/api';
import { useMenu } from '../hooks';
import type { LabelField, LabelForm, SeriesChoice, TagChoice } from '../labels';
import { isEnter, LONGEST_NAME, tagsIn } from '../labels';

const MOST_USED = 12;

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
  const series = [...new Set([...names.series.map(({ name }) => name), ...written])];
  const options = [...extra, ...series.map((name) => [name, name] as const)];
  const nothing = extra[0] ? extra[0][1] : null;

  function handleKeyDown(event: KeyboardEvent) {
    if (!isEnter(event)) return;
    event.preventDefault();
    const name = text.trim();
    if (!name) return;
    setWritten([...written, name]);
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
            key={label}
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

const mostUsedOf = (names: Names) =>
  names.tag
    .filter(({ count }) => count > 0)
    .sort((a, b) => b.count - a.count)
    .slice(0, MOST_USED)
    .map(({ name }) => name);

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
  // 最常用的，后面是选过的。去掉以后也留着，还能再选回来
  const [ideas, setIdeas] = useState(() => [...new Set([...mostUsedOf(names), ...chosen])]);
  const words = text.trim().toLowerCase();
  const matches = names.tag
    .map(({ name }) => name)
    .filter((name) => !chosen.includes(name) && name.toLowerCase().includes(words));
  const menu = useMenu(matches, (name) => choose([...chosen, name]));

  function choose(tags: readonly string[]) {
    setIdeas([...new Set([...ideas, ...tags])]);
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
          {matches.length > 0 && (
            <OptionList className="tag-menu" aria-label="已经有的标签" {...menu.list}>
              {menu.isOpen && matches.map((name, index) => (
                <li key={name} aria-selected={false} {...menu.optionAt(index)}>
                  {name}
                </li>
              ))}
            </OptionList>
          )}
        </div>
      </div>
      {ideas.length > 0 && (
        <div className="picks picks-small">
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

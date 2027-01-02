import type { ReactNode } from 'react';
import { Icon } from '../../../components/Icon';
import { OptionList } from '../../../components/OptionList';
import { useMenu } from '../../hooks';

interface QueueChoice<Value extends string> {
  readonly value: Value;
  readonly label: string;
  readonly disabled?: boolean;
  readonly title?: string;
}

export function QueueDropdown<Value extends string>({ name, prefix, choices, value, change, disabled }: {
  readonly name: string;
  readonly prefix: ReactNode;
  readonly choices: readonly QueueChoice<Value>[];
  readonly value: Value;
  readonly change: (value: Value) => void;
  readonly disabled?: boolean;
}) {
  const available = disabled ? [] : choices.filter((choice) => !choice.disabled);
  const selected = choices.find((choice) => choice.value === value);
  const menu = useMenu(available, (choice) => change(choice.value), available.findIndex((choice) => choice.value === value));
  const active = menu.list.active === null ? -1 : choices.indexOf(available[menu.list.active]);

  return (
    <div className="queue-filter">
      <button
        className="queue-filter-trigger dropdown-trigger"
        type="button"
        role="combobox"
        aria-label={`${name}：${selected?.label ?? value}`}
        aria-haspopup="listbox"
        title={selected?.title ?? selected?.label}
        disabled={disabled}
        onClick={(event) => { event.currentTarget.focus(); menu.setOpen(!menu.isOpen); }}
        onBlur={() => menu.setOpen(false)}
        onKeyDown={menu.handleKeyDown}
        {...menu.trigger}
      >
        {prefix}
        <span className="queue-filter-value">{selected?.label ?? value}</span>
        <Icon name="chevron-down" />
      </button>
      <OptionList className="tag-menu queue-filter-menu" aria-label={name} data-fit-inline
        id={menu.list.id} active={active < 0 ? null : active}>
        {menu.isOpen && choices.map((choice) => (
          <li key={choice.value} title={choice.title} aria-selected={choice.value === value}
            {...(choice.disabled ? { role: 'option', 'aria-disabled': true } : menu.optionAt(available.indexOf(choice)))}>
            <span>{choice.label}</span>
            {choice.value === value && <Icon name="check" />}
          </li>
        ))}
      </OptionList>
    </div>
  );
}

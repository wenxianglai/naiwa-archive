import type { KeyboardEvent } from 'react';
import { useEffect, useId, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { isEnter } from '../labels';
import { CloseButton, Dialog, DialogOption } from './Dialog';
import { NavIcon, type NavIconName } from './NavIcon';

interface SearchAction {
  readonly to: string;
  readonly icon: NavIconName;
  readonly label: string;
  readonly description: string;
}

const searchActions: readonly SearchAction[] = [
  { to: '/pictures', icon: 'pictures', label: '搜索图片', description: '按名称或图片编号查找' },
  { to: '/users', icon: 'users', label: '搜索用户', description: '按昵称或用户编号查找' },
];

const shortcuts: readonly SearchAction[] = [
  { to: '/', icon: 'overview', label: '概览', description: '查看图库动态' },
  { to: '/review', icon: 'review', label: '图片审核', description: '查看待审核图片' },
  { to: '/tags', icon: 'tags', label: '标签', description: '管理图库标签' },
  { to: '/categories', icon: 'series', label: '合集', description: '管理图片合集' },
];

export function SearchPalette({ onClosed }: { readonly onClosed: () => void }) {
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const activeRow = useRef<HTMLDivElement>(null);
  const listId = useId();
  const [query, setQuery] = useState('');
  const [selected, select] = useState(0);
  const words = query.trim();
  const actions = words ? searchActions : [...searchActions, ...shortcuts];

  useEffect(() => {
    activeRow.current?.scrollIntoView({ block: 'nearest' });
  }, [selected]);

  function open(index: number) {
    const action = actions[index];
    const search = words ? '?' + new URLSearchParams({ q: words }) : '';
    dialog.current?.close();
    navigate({ pathname: action.to, search });
  }

  function handleKeys(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      select((index) => (index + step + actions.length) % actions.length);
    } else if (isEnter(event)) {
      event.preventDefault();
      open(selected);
    }
  }

  function rows(group: readonly SearchAction[], start: number) {
    return group.map(({ to, icon, label, description }, offset) => {
      const index = start + offset;
      const current = index === selected;
      return (
        <div key={to} id={`${listId}-${index}`} ref={current ? activeRow : undefined}
          className="dialog-option" role="option" aria-selected={current}
          onPointerMove={(event) => { if (event.pointerType === 'mouse') select(index); }}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => open(index)}>
          <DialogOption icon={icon} label={label} description={description} />
          {current && (
            <span className="palette-enter" aria-hidden="true">
              {words ? '搜索' : '打开'}
              <kbd>
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor"
                  strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M13 3v5a2 2 0 0 1-2 2H3m3.5-3.5L3 10l3.5 3.5" />
                </svg>
              </kbd>
            </span>
          )}
        </div>
      );
    });
  }

  return (
    <Dialog className="dialog nav-dialog nav-palette" ref={dialog} onClosed={onClosed}
      aria-label="搜索或跳转" onKeyDown={(event) => event.stopPropagation()}>
      <div className="dialog-head palette-input">
        <NavIcon name="search" />
        <input autoFocus autoComplete="off" enterKeyHint="search" type="text" role="combobox" aria-label="搜索图片或用户"
          aria-expanded="true" aria-controls={listId} aria-activedescendant={`${listId}-${selected}`}
          placeholder="输入名称、昵称或编号…" value={query} onKeyDown={handleKeys}
          onChange={(event) => { setQuery(event.target.value); select(0); }} />
        <CloseButton />
      </div>
      <div className="palette-results" id={listId} role="listbox" aria-label="搜索和跳转选项">
        <div className="palette-group" role="group" aria-labelledby={`${listId}-search`}>
          <div className="palette-group-label" id={`${listId}-search`}>搜索范围</div>
          {rows(searchActions, 0)}
        </div>
        {!words && <div className="palette-group" role="group" aria-labelledby={`${listId}-shortcuts`}>
          <div className="palette-group-label" id={`${listId}-shortcuts`}>常用页面</div>
          {rows(shortcuts, searchActions.length)}
        </div>}
      </div>
    </Dialog>
  );
}

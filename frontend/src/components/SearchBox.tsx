import type { FormEvent, KeyboardEvent } from 'react';
import { useEffect, useId, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useSuggestions } from '../data/suggestions';
import { Icon } from './Icon';
import { OptionList } from './OptionList';

export interface SearchScope {
  readonly label: string;
  readonly coverSrc?: string;
  readonly onClear: () => void;
}

interface SearchBoxProps {
  placeholder: string;
  label: string;
  /** 页面正在搜索的词 */
  value: string;
  /** 边打字边搜的页面才有。没有的页面，按回车以后去探索页搜索 */
  onChange?: (value: string, submitted?: boolean) => void;
  /** 打字时要不要猜访客想搜什么 */
  suggests: boolean;
  /** 限定搜索范围的标签，例如某个分类合集 */
  scope?: SearchScope;
  /** 当输入框显示页面默认词时，点击清空触发的回调 */
  onClear?: () => void;
}

export function SearchBox({ placeholder, label, value, onChange, suggests, scope, onClear }: SearchBoxProps) {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listId = useId();
  const [coverFailed, setCoverFailed] = useState(false);

  useEffect(() => {
    setCoverFailed(false);
  }, [scope?.coverSrc]);

  // 搜索框里的文字。用拼音还没选好字时，它和正在搜索的词不一样
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);

  const [phase, setPhase] = useState<'idle' | 'typing' | 'refining'>('idle');
  const [active, setActive] = useState(-1); // 用方向键选中的提示。-1 是没有选
  const suggestions = useSuggestions(suggests && phase !== 'idle' ? text : '');
  const isOpen = suggestions.length > 0;
  useEffect(() => setActive(-1), [suggestions]);

  function close() {
    setPhase('idle');
    setActive(-1);
  }

  function search(words: string) {
    inputRef.current?.blur(); // 收起手机键盘，露出图片
    close();
    setText(words);
    if (onChange) {
      // 即使网址已经是这个词，回车也要把预览切换为完整搜索。
      if (suggests || words !== value) onChange(words, true);
      return;
    }
    const q = words.trim();
    navigate(q ? `/explore?${new URLSearchParams({ q })}` : '/explore');
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    search(suggestions[active] ?? text);
  }

  function handleInput(words: string, isComposing: boolean) {
    setActive(-1);
    setText(words);
    // 拼音打到一半又删掉时，词没有变。再写一次同样的网址，页面会跳回顶部
    if (!isComposing && words !== value) onChange?.(words);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    // 正在用拼音选字时，这些键是给输入法的
    if (!isOpen || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const places = suggestions.length + 1; // 多出来的一个是搜索框自己
      const step = event.key === 'ArrowDown' ? 1 : -1;
      setActive((now) => ((now + 1 + step + places) % places) - 1);
    } else if (event.key === 'Escape') {
      event.preventDefault(); // 只收起提示，不清空文字
      event.stopPropagation();
      close();
    }
  }

  function handleClear() {
    close();
    if (onClear && text === value) {
      onClear();
      return;
    }
    handleInput('', false);
    inputRef.current?.focus();
  }

  return (
    <form className="search" data-scoped={scope ? 'true' : undefined} action="/explore" role="search" onSubmit={handleSubmit}>
      {scope ? (
        <span className="search-scope">
          {scope.coverSrc && !coverFailed ? (
            <img
              className="search-scope-cover"
              src={scope.coverSrc}
              alt=""
              decoding="async"
              onError={() => setCoverFailed(true)}
            />
          ) : (
            <span className="search-scope-cover" aria-hidden="true" />
          )}
          <span className="search-scope-label">{scope.label}</span>
          <button
            className="search-scope-clear"
            type="button"
            aria-label={`退出${scope.label}`}
            onClick={scope.onClear}
          >
            <Icon name="close" />
          </button>
        </span>
      ) : (
        <Icon name="search" />
      )}
      <input
        ref={inputRef}
        type="search"
        name="q"
        enterKeyHint="search"
        autoComplete="off"
        aria-label={label}
        placeholder={placeholder}
        value={text}
        {...(suggests && {
          role: 'combobox',
          'aria-autocomplete': 'list',
          'aria-expanded': isOpen,
          'aria-controls': isOpen ? listId : undefined,
          'aria-activedescendant': suggestions[active] !== undefined ? `${listId}-${active}` : undefined,
        })}
        onChange={(event) => {
          const words = event.target.value;
          if (!words.trim()) setPhase('idle');
          else if (isOpen) setPhase('refining');
          else if (phase === 'idle') setPhase('typing');
          handleInput(words, (event.nativeEvent as InputEvent).isComposing);
        }}
        onCompositionEnd={(event) => handleInput(event.currentTarget.value, false)}
        onKeyDown={handleKeyDown}
        onBlur={close}
      />
      {text !== '' && (
        <button className="search-clear" type="button" aria-label="清空搜索" onClick={handleClear}>
          <Icon name="close" />
        </button>
      )}
      {/* 继续输入时立即撤掉旧词，只有主动收起时才淡出。 */}
      {(isOpen || phase === 'idle') && (
        <OptionList
          className="suggestions"
          id={listId}
          active={active}
          aria-label="搜索提示"
          data-enter={phase === 'typing'}
        >
          {isOpen && suggestions.map((words, index) => (
            <li
              key={words}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              onClick={() => search(words)}
            >
              <Icon name="search" />
              <Suggestion words={words} typed={text.trim()} />
            </li>
          ))}
        </OptionList>
      )}
    </form>
  );
}

/** 已经打出来的字是灰色的，猜出来的字是黑色的 */
function Suggestion({ words, typed }: { words: string; typed: string }) {
  const isStart = words.toLowerCase().startsWith(typed.toLowerCase());
  return (
    <span>
      {isStart && <span className="typed">{words.slice(0, typed.length)}</span>}
      {isStart ? words.slice(typed.length) : words}
    </span>
  );
}

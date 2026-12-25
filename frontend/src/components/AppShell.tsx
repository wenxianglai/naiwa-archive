import type { FormEvent, ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { avatarOf, useAccount } from '../data/account';
import { Icon } from './Icon';

export type NavSection = 'explore' | 'categories' | 'ranking' | 'profile';

interface AppShellProps {
  activeNav: NavSection;
  pageClassName?: string;
  backgroundSlot?: ReactNode;
  searchPlaceholder?: string;
  searchAriaLabel?: string;
  /** 页面正在搜索的词 */
  searchValue?: string;
  /** 边打字边搜的页面才有。没有的页面，按回车以后去探索页搜索 */
  onSearchChange?: (value: string) => void;
  children: ReactNode;
}

export function AppShell({
  activeNav,
  pageClassName = '',
  backgroundSlot,
  searchPlaceholder = '搜索奶蛙、标签或编号',
  searchAriaLabel = '搜索奶蛙',
  searchValue = '',
  onSearchChange,
  children,
}: AppShellProps) {
  const account = useAccount();
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement | null>(null);

  // 搜索框里的文字。用拼音还没选好字时，它和正在搜索的词不一样
  const [text, setText] = useState(searchValue);
  useEffect(() => setText(searchValue), [searchValue]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    inputRef.current?.blur(); // 收起手机键盘，露出图片
    if (onSearchChange) return; // 图片已经跟着文字变了
    const q = text.trim();
    navigate(q ? `/explore?${new URLSearchParams({ q })}` : '/explore');
  }

  function handleInput(value: string, isComposing: boolean) {
    setText(value);
    // 拼音打到一半又删掉时，词没有变。再写一次同样的网址，页面会跳回顶部
    if (!isComposing && value !== searchValue) onSearchChange?.(value);
  }

  function handleClear() {
    handleInput('', false);
    inputRef.current?.focus();
  }

  return (
    <div className={`page ${pageClassName}`.trim()}>
      {backgroundSlot}

      <header className="header">
        <div className="bar">
          <div className="brand">
            <Link className="logo" to="/explore" aria-label="奶蛙档案馆">
              <img src="/images/logo.svg" alt="奶蛙档案馆" />
            </Link>
            <nav className="nav label-lg" aria-label="主导航">
              <Link to="/explore" aria-current={activeNav === 'explore' ? 'page' : undefined}>
                探索
              </Link>
              <Link to="/categories" aria-current={activeNav === 'categories' ? 'page' : undefined}>
                分类
              </Link>
              <Link to="/ranking" aria-current={activeNav === 'ranking' ? 'page' : undefined}>
                排行
              </Link>
            </nav>
          </div>

          <form className="search" action="/explore" role="search" onSubmit={handleSubmit}>
            <Icon name="search" />
            <input
              ref={inputRef}
              type="search"
              name="q"
              enterKeyHint="search"
              autoComplete="off"
              aria-label={searchAriaLabel}
              placeholder={searchPlaceholder}
              value={text}
              onChange={(event) => handleInput(event.target.value, (event.nativeEvent as InputEvent).isComposing)}
              onCompositionEnd={(event) => handleInput(event.currentTarget.value, false)}
            />
            {onSearchChange && text !== '' && (
              <button className="search-clear" type="button" aria-label="清空搜索" onClick={handleClear}>
                <Icon name="close" />
              </button>
            )}
          </form>

          <div className="account">
            <Link
              to={account === null ? '/login' : '/profile'}
              aria-label={account ? `${account.display_name}的个人主页` : undefined}
              aria-current={activeNav === 'profile' ? 'page' : undefined}
            >
              <img className="avatar" src={avatarOf(account)} alt="" />
              <span className="account-name">{account === null ? '登录' : (account?.display_name ?? '我的')}</span>
            </Link>
          </div>
        </div>
      </header>

      <main className="content">{children}</main>

      <div className="tabbar">
        <nav aria-label="主导航">
          <Link to="/explore" aria-current={activeNav === 'explore' ? 'page' : undefined}>
            <Icon name={activeNav === 'explore' ? 'explore-filled' : 'explore'} />
            探索
          </Link>
          <Link to="/categories" aria-current={activeNav === 'categories' ? 'page' : undefined}>
            <Icon name={activeNav === 'categories' ? 'categories-filled' : 'categories'} />
            分类
          </Link>
          <Link to="/ranking" aria-current={activeNav === 'ranking' ? 'page' : undefined}>
            <Icon name={activeNav === 'ranking' ? 'ranking-filled' : 'ranking'} />
            排行
          </Link>
          <Link to="/profile" aria-current={activeNav === 'profile' ? 'page' : undefined}>
            <img className="avatar" src={avatarOf(account)} alt="" />
            我的
          </Link>
        </nav>
      </div>
    </div>
  );
}

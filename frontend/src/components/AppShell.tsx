import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { avatarOf, useAccount } from '../data/account';
import { Icon } from './Icon';
import { SearchBox } from './SearchBox';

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
  onSearchChange?: (value: string, submitted?: boolean) => void;
  /** 打字时要不要猜访客想搜什么。只在自己的图片里找的页面不用 */
  searchSuggests?: boolean;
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
  searchSuggests = true,
  children,
}: AppShellProps) {
  const account = useAccount();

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

          <SearchBox
            placeholder={searchPlaceholder}
            label={searchAriaLabel}
            value={searchValue}
            onChange={onSearchChange}
            suggests={searchSuggests}
          />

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

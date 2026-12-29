import type { ReactNode } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigationType } from 'react-router-dom';
import { avatarOf, useAccount } from '../data/account';
import { scrollToTop } from '../scrollMotion';
import { Icon } from './Icon';
import { SearchBox } from './SearchBox';

const LONG_PAGE_VIEWPORTS = 1.5; // 内容至少超出视口 1.5 屏（共 2.5 屏）才显示“跳转上方”
const LONG_PAGE_MIN_EXCESS = 900; // 矮窗口下也至少超出 900px

const sections = [
  { id: 'explore', label: '探索' },
  { id: 'categories', label: '分类' },
  { id: 'ranking', label: '排行' },
  { id: 'profile', label: '我的' },
] as const;

export type NavSection = (typeof sections)[number]['id'];

export function sectionIndex(pathname: string) {
  const path = pathname.replace(/\.html$/, '');
  return sections.findIndex(({ id }) => path === `/${id}`);
}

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
  /** 点底部“跳转上方”到达顶部后执行的回调，默认聚焦主标题 */
  onBackToTop?: () => void;
  /** 页面底部已有主操作按钮（如“查看剩下”）时隐藏“跳转上方”，避免两个按钮叠在一起 */
  hideBackToTop?: boolean;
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
  onBackToTop,
  hideBackToTop = false,
  children,
}: AppShellProps) {
  const account = useAccount();
  const location = useLocation();
  // 刷新、返回或中途关掉“减少动态效果”时，都不补播入场。
  const navigationType = useNavigationType();
  const [isArriving, setIsArriving] = useState(
    () => navigationType === 'PUSH' && !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  );
  const [showBackToTop, setShowBackToTop] = useState(false);
  const mainRef = useRef<HTMLElement | null>(null);
  const backTopRef = useRef<HTMLButtonElement | null>(null);
  const cancelScrollRef = useRef<(() => void) | null>(null);
  const onBackToTopRef = useRef(onBackToTop);
  onBackToTopRef.current = onBackToTop;

  // 页面高度扣除底部按钮本身占位后再判断，避免显示/隐藏来回抖动。
  useEffect(() => {
    const main = mainRef.current;
    if (!main) return;
    const measure = () => {
      const footer = backTopRef.current;
      const gap = parseFloat(getComputedStyle(main).rowGap) || 0;
      const marginTop = footer ? parseFloat(getComputedStyle(footer).marginTop) || 0 : 0;
      const marginBottom = footer ? parseFloat(getComputedStyle(footer).marginBottom) || 0 : 0;
      const footerSpace = footer ? footer.offsetHeight + marginTop + marginBottom + gap : 0;
      const excess = document.documentElement.scrollHeight - footerSpace - window.innerHeight;
      const isLong = excess >= Math.max(window.innerHeight * LONG_PAGE_VIEWPORTS, LONG_PAGE_MIN_EXCESS);
      setShowBackToTop((prev) => (prev === isLong ? prev : isLong));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(main);
    observer.observe(document.body);
    window.addEventListener('resize', measure);
    window.visualViewport?.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
      window.visualViewport?.removeEventListener('resize', measure);
    };
  }, [location.pathname, location.search, hideBackToTop]);

  useEffect(() => () => cancelScrollRef.current?.(), [location.pathname, location.search]);

  function handleBackToTop() {
    cancelScrollRef.current = scrollToTop(() => {
      if (onBackToTopRef.current) onBackToTopRef.current();
      else mainRef.current?.querySelector<HTMLElement>('h1[tabindex]')?.focus({ preventScroll: true });
    });
  }

  // 访客一动就结束，这样往下滚、搜索或者选话题时，新的图片不会动
  useEffect(() => {
    if (!isArriving) return;
    const listeners = new AbortController();
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (motion.matches) {
      setIsArriving(false);
      return;
    }
    motion.addEventListener('change', () => setIsArriving(false), { signal: listeners.signal });
    async function handleAction(event: Event) {
      if (event.type === 'scroll' && window.scrollY === 0) return; // 换页时回到顶部，不是访客滚的
      listeners.abort();
      // 正在入场的先播完，不然会一下子跳到位
      const animations = mainRef.current!.getAnimations({ subtree: true }) as CSSAnimation[];
      await Promise.allSettled(animations.filter(({ animationName }) => animationName === 'arrive').map(({ finished }) => finished));
      setIsArriving(false);
    }
    for (const type of ['scroll', 'pointerdown', 'keydown']) {
      window.addEventListener(type, handleAction, { passive: true, signal: listeners.signal });
    }
    return () => listeners.abort();
  }, [isArriving]);

  function navigation(phone: boolean) {
    return sections.map(({ id, label }) => {
      if (!phone && id === 'profile') return null;
      const current = activeNav === id;
      return (
        <Link key={id} to={`/${id}`} aria-current={current ? 'page' : undefined}>
          {current && <span className="nav-indicator" aria-hidden="true" />}
          {phone && (id === 'profile'
            ? <img className="avatar" src={avatarOf(account)} alt="" />
            : <Icon name={current ? `${id}-filled` : id} />)}
          <span className="nav-label">{label}</span>
        </Link>
      );
    });
  }

  return (
    <div className={`page ${pageClassName}`.trim()}>
      {backgroundSlot}

      <header className="header">
        <div className="bar">
          <div className="brand">
            <Link className="logo" to="/explore" aria-label="奶蛙档案馆">
              <span aria-hidden="true" />
            </Link>
            <nav className="nav label-lg" aria-label="主导航">
              {navigation(false)}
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
              className="account-link"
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

      <main ref={mainRef} className="content" data-arriving={isArriving}>
        {children}
        {!hideBackToTop && showBackToTop && (
          <button ref={backTopRef} className="back-top label-lg" type="button" onClick={handleBackToTop}>
            跳转上方
            <Icon name="chevron-down" />
          </button>
        )}
      </main>

      <div className="tabbar">
        <nav aria-label="主导航">{navigation(true)}</nav>
      </div>
    </div>
  );
}

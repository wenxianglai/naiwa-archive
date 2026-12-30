import { useLayoutEffect, useRef } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { activityName, pendingComments, waiting } from '../data/status';
import { count } from '../format';
import logo from '../images/logo.svg';

const SITE = window.location.hostname === 'admin.naiwa-archive.com'
  ? 'https://naiwa-archive.com/'
  : 'http://127.0.0.1:5173/';

const LINKS = [
  { to: '/', text: '概览' },
  { to: '/review', text: '图片审核' },
  { to: '/comments', text: '评论审核' },
  { to: '/tags', text: '标签' },
  { to: '/pictures', text: '图片' },
  { to: '/categories', text: '合集' },
  { to: '/duplicates', text: '查重' },
  { to: '/trends', text: '趋势' },
  { to: '/users', text: '用户' },
  { to: '/activity', text: null }, // 叫什么要看是哪个图库，见 data/status.ts
  { to: '/server', text: '服务器' },
];

export function linkIndex(pathname: string) {
  return LINKS.findIndex(({ to }) => to === pathname || pathname.startsWith(to + '/'));
}

export function Header() {
  const waitingCount = waiting.use();
  const commentCount = pendingComments.use();
  const activityText = activityName.use();
  const { pathname } = useLocation();
  const linksRef = useRef<HTMLElement>(null);

  // 手机上这一排放不下时，把现在的页面移到看得到的地方。旁边的数字来了以后，它又会被挤出去
  useLayoutEffect(() => {
    const links = linksRef.current!;
    const active = links.querySelector('a:focus-visible') ?? links.querySelector('[aria-current]');
    if (!active || links.scrollWidth <= links.clientWidth) return;
    const rail = links.getBoundingClientRect();
    const tab = active.getBoundingClientRect();
    // 只移动导航本身，避免返回时把正文也滚回顶部。
    if (tab.left < rail.left) links.scrollLeft += tab.left - rail.left;
    else if (tab.right > rail.right) links.scrollLeft += tab.right - rail.right;
  }, [pathname, waitingCount, commentCount, activityText]);

  // replace 是 false 时，按已经打开的页面也会重新打开它
  return (
    <header className="header">
      <Link className="home" to="/" replace={false}>
        <img src={logo} alt="奶蛙档案馆" />
        后台
      </Link>
      <nav className="links" aria-label="后台导航" ref={linksRef}>
        {LINKS.map(({ to, text }) => (
          <NavLink key={to} to={to} end={to === '/'} replace={false}>
            {text ?? activityText}
            {to === '/review' && waitingCount > 0 && (
              <span className="badge" id="waiting">
                {count(waitingCount)}
              </span>
            )}
            {to === '/comments' && commentCount > 0 && (
              <span className="badge" id="waiting-comments">
                {count(commentCount)}
              </span>
            )}
          </NavLink>
        ))}
      </nav>
      <a className="out" href={SITE}>
        查看网站
        <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
          <path
            d="M8 16L16.5 7.5M9 7h8v8"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </a>
    </header>
  );
}

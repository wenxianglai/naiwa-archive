import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { createSavedStore } from '../data/savedStore';
import { activityName, libraryName, pendingComments, pendingSubmissions, waiting } from '../data/status';
import { count } from '../format';
import { useKeys } from '../hooks';
import logo from '../images/logo.webp';
import { message, pressMessageButton } from '../messages';
import { CloseButton, Dialog } from './Dialog';
import { NavIcon, type NavIconName } from './NavIcon';

export const SITE = window.location.hostname === 'admin.naiwa-archive.com'
  ? 'https://naiwa-archive.com/'
  : 'http://127.0.0.1:5173/';

interface Section {
  to: string;
  icon: NavIconName;
  text?: string;
  group?: string;
}

const links: Section[] = [
  { to: '/', icon: 'overview', text: '概览' },
  { to: '/review', icon: 'review', text: '图片审核', group: '审核' },
  { to: '/review/submissions', icon: 'submissions', text: '用户投稿' },
  { to: '/comments', icon: 'comments', text: '评论审核' },
  { to: '/tags', icon: 'tags', text: '标签' },
  { to: '/duplicates', icon: 'duplicates', text: '查重' },
  { to: '/pictures', icon: 'pictures', text: '图片', group: '图库' },
  { to: '/categories', icon: 'series', text: '合集' },
  { to: '/trends', icon: 'trends', text: '趋势' },
  { to: '/users', icon: 'users', text: '用户', group: '社区' },
  { to: '/activity', icon: 'activity' },
  { to: '/server', icon: 'server', text: '服务器', group: '系统' },
  { to: '/models', icon: 'models', text: '跑模型' },
];

export function linkIndex(pathname: string) {
  const exact = links.findIndex(({ to }) => pathname === to);
  return exact >= 0 ? exact : links.findIndex(({ to }) => pathname.startsWith(to + '/'));
}

const contrast = createSavedStore('naiwa-admin-contrast', (value) =>
  typeof value === 'boolean' ? value : matchMedia('(prefers-contrast: more)').matches);
const letterKeys = createSavedStore('naiwa-admin-letter-keys', (value) => value !== false);
const mod = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl+';

function Search() {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [scope, setScope] = useState('/pictures');
  useEffect(() => input.current?.focus(), []);
  return (
    <form className="nav-search" onSubmit={(event) => {
      event.preventDefault();
      const q = input.current!.value.trim();
      event.currentTarget.closest('dialog')!.close();
      navigate({ pathname: scope, search: q ? '?' + new URLSearchParams({ q }) : '' });
    }}>
      <label className="search">
        <NavIcon name="search" />
        <input ref={input} aria-label="搜索内容" placeholder="输入名称或编号" />
      </label>
      <div className="picks">
        <button type="button" className="pick" aria-pressed={scope === '/pictures'} onClick={() => setScope('/pictures')}>图片</button>
        <button type="button" className="pick" aria-pressed={scope === '/users'} onClick={() => setScope('/users')}>用户</button>
        <button type="submit" className="button button-small">搜索</button>
      </div>
    </form>
  );
}

function KeyHelp() {
  const enabled = letterKeys.use();
  const shortcuts = [
    ['搜索图片或用户', mod + 'K'], ['撤销提示中的操作', mod + 'Z'], ['切换标签页', '← →'],
    ['关闭弹窗', 'Esc'], ['键盘快捷键', '?'], ['通过或退回', 'A / R'], ['合并或标为不同', 'M / N'],
  ];
  return (
    <div className="nav-keys">
      {shortcuts.map(([label, key]) => <p key={key}>{label}<kbd>{key}</kbd></p>)}
      <button type="button" role="switch" aria-checked={enabled} onClick={() => letterKeys.update((on) => !on)}>
        单个字母的快捷键<span className="nav-switch" />
      </button>
    </div>
  );
}

type Panel = 'search' | 'keys';

export function useShortcuts(open: (panel: Panel) => void) {
  const keysEnabled = letterKeys.use();
  useLayoutEffect(() => {
    document.documentElement.toggleAttribute('data-letter-keys', keysEnabled);
  }, [keysEnabled]);

  useKeys((event) => {
    if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey || document.querySelector('dialog[open]')) return;
    const target = event.target;
    if (!(target instanceof HTMLElement) || target.closest('input:not([type=checkbox], [type=radio]), textarea, select, [contenteditable]')) return;
    const key = event.key.toLowerCase();
    if (target.matches('[role="tab"]') && !event.ctrlKey && !event.metaKey && (key === 'arrowright' || key === 'arrowleft')) {
      const tabs = Array.from(target.closest('[role="tablist"]')?.querySelectorAll<HTMLButtonElement>('[role="tab"]:enabled') ?? []);
      const index = tabs.findIndex((tab) => tab === target);
      if (index < 0) return;
      event.preventDefault();
      const next = tabs[(index + (key === 'arrowright' ? 1 : -1) + tabs.length) % tabs.length];
      next.focus();
      next.click();
      return;
    }
    if (event.ctrlKey || event.metaKey) {
      if (event.shiftKey) return;
      if (key === 'k') {
        event.preventDefault();
        open('search');
      } else if (key === 'z') {
        const undo = message.get()?.buttons.find((button) => button.label === '撤销');
        if (undo) {
          event.preventDefault();
          pressMessageButton(undo);
        }
      }
    } else if (event.key === '?') {
      event.preventDefault();
      open('keys');
    } else if (keysEnabled && !event.shiftKey && /^[armn]$/.test(key)) {
      const action = document.querySelector<HTMLButtonElement>(`main button[aria-keyshortcuts="${key}" i]`);
      if (action && !action.disabled && action.offsetWidth && !action.closest('[inert], [aria-disabled="true"], [aria-busy="true"]')) {
        event.preventDefault();
        action.click();
      }
    }
  });
}

export function Header() {
  const counts: Partial<Record<NavIconName, number>> = {
    review: waiting.use(), submissions: pendingSubmissions.use(), comments: pendingComments.use(),
  };
  const activity = activityName.use();
  const library = libraryName.use();
  const highContrast = contrast.use();
  const { pathname } = useLocation();
  const active = linkIndex(pathname);
  const linksRef = useRef<HTMLElement>(null);
  const [panel, setPanel] = useState<Panel | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useLayoutEffect(() => {
    document.documentElement.toggleAttribute('data-contrast', highContrast);
  }, [highContrast]);

  useLayoutEffect(() => {
    const nav = linksRef.current!;
    const current = nav.querySelector('a:focus-visible') ?? nav.querySelector('[aria-current]');
    if (!current) return;
    const observer = new ResizeObserver(() => {
      const rail = nav.getBoundingClientRect();
      const tab = current.getBoundingClientRect();
      if (tab.left < rail.left) nav.scrollLeft += tab.left - rail.left;
      else if (tab.right > rail.right) nav.scrollLeft += tab.right - rail.right;
      if (tab.top < rail.top) nav.scrollTop += tab.top - rail.top;
      else if (tab.bottom > rail.bottom) nav.scrollTop += tab.bottom - rail.bottom;
    });
    observer.observe(nav);
    return () => observer.disconnect();
  }, [active, counts.review, counts.comments, counts.submissions, activity]);

  useShortcuts(setPanel);

  return (
    <header className="header">
      <button type="button" className="skip" onClick={() => document.getElementById('content')?.focus()}>跳到正文</button>
      <Link className="home" to="/" replace={false}>
        <img src={logo} alt="" />奶蛙档案馆<span>后台</span>
      </Link>
      <button type="button" className="nav-find" aria-haspopup="dialog" aria-keyshortcuts="Meta+K Control+K"
        aria-label="搜索图片、用户、编号" onClick={() => setPanel('search')}>
        <NavIcon name="search" /><span>搜索</span><kbd>{mod}K</kbd>
      </button>
      <nav className="links" aria-label="后台导航" ref={linksRef}>
        {links.map(({ to, icon, text, group }, index) => {
          const total = counts[icon] ?? 0;
          return (
            <Fragment key={to}>
              {group && <p>{group}</p>}
              <Link to={to} replace={false} aria-current={index === active ? 'page' : undefined}>
                <NavIcon name={icon} />{text ?? activity}
                {total > 0 && <span className="badge">{count(total)}</span>}
              </Link>
            </Fragment>
          );
        })}
      </nav>
      <div className="nav-footer">
        <button type="button" aria-pressed={highContrast} aria-label="更清楚的显示" onClick={() => contrast.update((on) => !on)}>
          <NavIcon name="contrast" /><span>更清楚的显示</span><span className="nav-switch" />
        </button>
        <button type="button" aria-haspopup="dialog" aria-label="键盘快捷键" onClick={() => setPanel('keys')}>
          <NavIcon name="keys" /><span>键盘快捷键</span><kbd>?</kbd>
        </button>
        <a className="out" href={SITE} aria-label="查看网站">
          <NavIcon name="site" /><span>查看网站</span><NavIcon name="external" />
        </a>
        {library && <div className="nav-library"><img src={logo} alt="" /><span>奶蛙档案馆<small>{library}</small></span></div>}
      </div>
      {panel && (
        <Dialog key={panel} className="dialog nav-dialog" ref={dialog} onClosed={() => setPanel(null)}
          aria-labelledby="nav-title" onKeyDown={(event) => event.stopPropagation()}>
          <div className="dialog-head">
            <h2 id="nav-title">{panel === 'search' ? '搜索' : '键盘快捷键'}</h2>
            <CloseButton />
          </div>
          <div className="dialog-body">{panel === 'search' ? <Search /> : <KeyHelp />}</div>
        </Dialog>
      )}
    </header>
  );
}

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { duplicates } from '../data/duplicates';
import { createSavedStore } from '../data/savedStore';
import { activityName, libraryName, pendingDuplicates, pendingComments, pendingSubmissions, waiting } from '../data/status';
import { count } from '../format';
import { useKeys } from '../hooks';
import logo from '../images/logo.webp';
import { message, pressMessageButton } from '../messages';
import { Dialog, DialogHeader } from './Dialog';
import { NavIcon, type NavIconName } from './NavIcon';
import { SearchPalette } from './SearchPalette';

export const SITE = window.location.hostname === 'admin.naiwa-archive.com'
  ? 'https://naiwa-archive.com/'
  : 'http://127.0.0.1:5173/';

interface Section {
  to: string;
  icon: NavIconName;
  text?: string;
  groupStart?: string;
}

const links: Section[] = [
  { to: '/', icon: 'overview', text: '概览' },
  { to: '/review', icon: 'review', text: '图片审核', groupStart: '审核' },
  { to: '/review/submissions', icon: 'submissions', text: '用户投稿' },
  { to: '/comments', icon: 'comments', text: '评论审核' },
  { to: '/tags', icon: 'tags', text: '标签', groupStart: '图库管理' },
  { to: '/duplicates', icon: 'duplicates', text: '查重' },
  { to: '/pictures', icon: 'pictures', text: '图片' },
  { to: '/categories', icon: 'series', text: '合集' },
  { to: '/trends', icon: 'trends', text: '趋势' },
  { to: '/users', icon: 'users', text: '用户', groupStart: '社区' },
  { to: '/activity', icon: 'activity' },
  { to: '/server', icon: 'server', text: '服务器', groupStart: '系统' },
  { to: '/models', icon: 'models', text: '跑模型' },
];

export function linkIndex(pathname: string) {
  const exact = links.findIndex(({ to }) => pathname === to);
  return exact >= 0 ? exact : links.findIndex(({ to }) => pathname.startsWith(to + '/'));
}

const letterKeys = createSavedStore('naiwa-admin-letter-keys', (value) => value !== false);
const railCollapsed = createSavedStore('naiwa-admin-nav-collapsed', (value) => value === true);
const isApple = /Mac|iPhone|iPad/.test(navigator.platform);
const modKey = isApple ? '⌘' : 'Ctrl';
const mod = isApple ? '⌘' : 'Ctrl+';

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
    duplicates: pendingDuplicates.use(), review: waiting.use(), submissions: pendingSubmissions.use(), comments: pendingComments.use(),
  };
  const activity = activityName.use();
  const library = libraryName.use();
  const collapsed = railCollapsed.use();
  const { pathname } = useLocation();
  const active = linkIndex(pathname);
  const linksRef = useRef<HTMLElement>(null);
  const loadBadge = library === '正式图库' && counts.duplicates === undefined &&
    pathname !== '/' && pathname !== '/duplicates';
  useEffect(() => {
    if (!loadBadge) return;
    const controller = new AbortController();
    duplicates.previewPending(controller.signal).then(({ total }) => {
      if (!controller.signal.aborted) pendingDuplicates.set(total);
    }).catch(() => {});
    return () => controller.abort();
  }, [loadBadge]);
  const [toolsOpen, setToolsOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => setToolsOpen(false), [pathname]);
  const [panel, setPanel] = useState<Panel | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useLayoutEffect(() => {
    const preference = matchMedia('(prefers-contrast: more)');
    const syncContrast = () => document.documentElement.toggleAttribute('data-contrast', preference.matches);
    syncContrast();
    preference.addEventListener('change', syncContrast);
    return () => preference.removeEventListener('change', syncContrast);
  }, []);

  useLayoutEffect(() => {
    document.documentElement.toggleAttribute('data-nav-collapsed', collapsed);
  }, [collapsed]);

  useLayoutEffect(() => {
    const nav = linksRef.current!;
    const current = nav.querySelector('a:focus-visible') ?? nav.querySelector('[aria-current]');
    if (!current) return;
    const observer = new ResizeObserver(() => {
      const rail = nav.getBoundingClientRect();
      const tab = current.getBoundingClientRect();
      if (getComputedStyle(nav).overflowX === 'auto' && nav.scrollWidth > nav.clientWidth) {
        nav.scrollLeft += tab.left - rail.left - 16;
      }
      if (tab.top < rail.top) nav.scrollTop += tab.top - rail.top;
      else if (tab.bottom > rail.bottom) nav.scrollTop += tab.bottom - rail.bottom;
    });
    observer.observe(nav);
    return () => observer.disconnect();
  }, [active, counts.review, counts.duplicates, counts.comments, counts.submissions, activity]);

  useShortcuts(setPanel);

  return (
    <header className="header" data-tools={toolsOpen} onKeyDown={(event) => {
      if (event.key === 'Escape' && toolsOpen) {
        setToolsOpen(false);
        toggle.current?.focus();
      }
    }}>
      <button type="button" className="skip" onClick={() => document.getElementById('content')?.focus()}>跳到正文</button>
      <div className="nav-head">
        <Link className="home" to="/" replace={false} aria-label="奶蛙档案馆" title={collapsed ? '奶蛙档案馆' : undefined}>
          <img src={logo} alt="" />
          <span className="nav-brand">奶蛙档案馆</span>
          <span className="nav-tag">后台</span>
        </Link>
        <button
          type="button"
          className="nav-collapse"
          aria-expanded={!collapsed}
          aria-controls="nav-links"
          aria-label={collapsed ? '展开侧边栏' : '收起侧边栏'}
          title={collapsed ? '展开侧边栏' : '收起侧边栏'}
          onClick={() => railCollapsed.update((on) => !on)}
        >
          <NavIcon name={collapsed ? 'sidebarCollapsed' : 'sidebar'} />
        </button>
      </div>
      <button type="button" className="nav-toggle" ref={toggle} aria-expanded={toolsOpen}
        aria-controls="nav-find nav-footer" onClick={() => setToolsOpen(!toolsOpen)}>后台</button>
      <button type="button" id="nav-find" className="nav-find" aria-haspopup="dialog" aria-keyshortcuts="Meta+K Control+K"
        aria-label="搜索图片、用户、编号" title={collapsed ? `搜索或跳转 (${mod}K)` : undefined} onClick={() => setPanel('search')}>
        <NavIcon name="search" />
        <span>搜索或跳转</span>
        <span className="nav-kbd-group" aria-hidden="true">
          <kbd>{modKey}</kbd>
          <kbd>K</kbd>
        </span>
      </button>
      <nav className="links" id="nav-links" aria-label="后台导航" ref={linksRef}>
        {links.map(({ to, icon, text, groupStart }, index) => {
          const total = counts[icon] ?? 0;
          const label = text ?? activity;
          const badge = total > 0 ? count(total) : '';
          const description = badge ? `${label}，${badge}` : label;
          return (
            <Link
              key={to}
              to={to}
              replace={false}
              className={to === '/' ? 'nav-home' : undefined}
              data-group-start={groupStart}
              aria-current={index === active ? 'page' : undefined}
              aria-label={description}
              title={collapsed ? label : undefined}
            >
              <NavIcon name={icon} />
              <span>{label}</span>
              {badge && <span className="badge">{badge}</span>}
            </Link>
          );
        })}
      </nav>
      <div className="nav-footer" id="nav-footer">
        <button type="button" aria-haspopup="dialog" aria-label="键盘快捷键"
          title={collapsed ? '键盘快捷键 (?)' : undefined} onClick={() => setPanel('keys')}>
          <NavIcon name="keys" /><span>键盘快捷键</span><kbd>?</kbd>
        </button>
        <a className="out" href={SITE} aria-label="查看网站" title={collapsed ? '查看网站' : undefined}>
          <NavIcon name="site" /><span>查看网站</span><NavIcon name="external" />
        </a>
      </div>
      {panel === 'search' && <SearchPalette onClosed={() => setPanel(null)} />}
      {panel === 'keys' && (
        <Dialog className="dialog nav-dialog" ref={dialog} onClosed={() => setPanel(null)}
          aria-labelledby="nav-title" onKeyDown={(event) => event.stopPropagation()}>
          <DialogHeader icon="keys" id="nav-title">键盘快捷键</DialogHeader>
          <div className="dialog-body"><KeyHelp /></div>
        </Dialog>
      )}
    </header>
  );
}

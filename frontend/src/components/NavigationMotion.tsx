import { useLayoutEffect, useRef } from 'react';
import { useLocation, useNavigationType } from 'react-router-dom';
import { sectionIndex } from './AppShell';
import { enterPage } from './pageMotion';

interface NavigationPosition {
  path: string;
  phone: boolean;
  rect: DOMRect;
}

function currentLink() {
  const links = document.querySelectorAll<HTMLAnchorElement>('.page :is(.nav, .tabbar, .account) a[aria-current="page"]');
  return [...links].find((link) => link.offsetWidth > 0);
}

function slide(link: HTMLAnchorElement, from: NavigationPosition) {
  const pill = link.querySelector<HTMLElement>('.nav-indicator');
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const phone = window.matchMedia('(max-width: 767px)');
  if (!pill || motion.matches || from.phone !== phone.matches || from.path === link.pathname) return;

  const to = pill.getBoundingClientRect();
  const dx = from.rect.left - to.left + (from.rect.width - to.width) / 2;
  const stretch = Math.min(.22, Math.abs(dx) / to.width * .16);
  const shape = (x: number, width: number, height: number) =>
    `translateX(${x}px) scale(${width}, ${height})`;

  link.dataset.sliding = 'true';
  const animation = pill.animate([
    { transform: shape(dx, from.rect.width / to.width, from.rect.height / to.height), easing: 'ease-in' },
    { transform: shape(dx * .56, 1 + stretch, .95), offset: .29, easing: 'cubic-bezier(.26, .52, .3, 1)' },
    { transform: shape(0, .965, 1.025), offset: .72, easing: 'ease-in-out' },
    { transform: shape(0, 1, 1) },
  ], { duration: 360 });

  function stop() {
    animation.cancel();
    delete link.dataset.sliding;
    motion.removeEventListener('change', stop);
    phone.removeEventListener('change', stop);
  }
  motion.addEventListener('change', stop);
  phone.addEventListener('change', stop);
  animation.onfinish = stop;
  return stop;
}

// 放在 Routes 前面。换页时先在旧导航卸载前读出高亮的实际位置，再在新导航绘制前接着滑。
export function NavigationMotion() {
  const location = useLocation();
  const { pathname } = location;
  const navigationType = useNavigationType();
  const lastSection = useRef(sectionIndex(pathname));
  const previous = useRef<NavigationPosition | undefined>(undefined);
  const focusPath = useRef<string | undefined>(undefined);

  useLayoutEffect(() => {
    const from = lastSection.current;
    const to = sectionIndex(pathname);
    lastSection.current = to;
    if (navigationType !== 'PUSH' || location.search || location.hash || from < 0 || to < 0) return;
    return enterPage(Math.sign(to - from), 'main.content > :not(.unseen, .edit)');
  }, [location, navigationType]);

  useLayoutEffect(() => {
    const link = currentLink();
    if (link && navigationType !== 'POP' && focusPath.current === pathname) {
      link.focus({ preventScroll: true });
    }
    const stop = link && previous.current && slide(link, previous.current);
    previous.current = undefined;
    focusPath.current = undefined;

    return () => {
      const active = currentLink();
      const pill = active?.querySelector('.nav-indicator');
      if (active && pill) {
        previous.current = {
          path: active.pathname,
          phone: !!active.closest('.tabbar'),
          rect: pill.getBoundingClientRect(),
        };
      }
      focusPath.current = document.querySelector<HTMLAnchorElement>(
        '.page :is(.nav, .tabbar, .account) a:focus-visible',
      )?.pathname;
      stop?.();
    };
  }, [pathname]);

  return null;
}

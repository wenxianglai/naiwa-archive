// “编辑资料”里一层层打开的画面，例如 ['list', 'nickname']。每个画面在浏览器的历史里占一步，
// 所以手机的返回手势和“返回”按钮一样，只退回上一个画面
import type { MouseEvent } from 'react';
import { useEffect, useRef, useState } from 'react';

/** list 是第一个画面，其他的都从它打开。换头像也可以直接打开 */
export type EditScreen = 'list' | 'avatar' | 'nickname' | 'visibility' | 'login-name' | 'password' | 'recovery' | 'logout' | 'delete';
export type EditDirection = 'entry' | 'forward' | 'back';

export function useEditSteps() {
  const [{ screens, direction }, setStep] = useState<{ screens: readonly EditScreen[]; direction: EditDirection }>({
    screens: [],
    direction: 'entry',
  });
  const screensRef = useRef(screens);
  const lastScreensRef = useRef(screens);
  const openerRef = useRef<HTMLElement | null>(null);

  function showScreens(next: readonly EditScreen[]) {
    const depth = screensRef.current.length;
    if (next.length === depth) return;
    screensRef.current = next;
    setStep({ screens: next, direction: depth === 0 ? 'entry' : next.length > depth ? 'forward' : 'back' });
  }

  // 焦点放在第一个输入框或按钮上。回到列表时放在刚才那一行，关掉以后放回当初点的按钮
  useEffect(() => {
    const last = lastScreensRef.current;
    if (last === screens) return;
    lastScreensRef.current = screens;
    const row = document.querySelector<HTMLElement>(`[data-screen="${last[last.length - 1]}"]`);
    const control = document.querySelector<HTMLElement>('.sheet-body :is(button, input)')
      ?? document.querySelector<HTMLElement>('.sheet-back');
    (row ?? control ?? openerRef.current)?.focus({ preventScroll: true });
  }, [screens]);

  useEffect(() => {
    const followHistory = () => showScreens(window.history.state?.screens ?? []);
    window.addEventListener('popstate', followHistory);
    followHistory(); // 刷新以后，还停在原来的画面
    return () => window.removeEventListener('popstate', followHistory);
  }, []);

  function openScreen(screen: EditScreen) {
    const next = [...screensRef.current, screen];
    window.history.pushState({ ...window.history.state, screens: next }, '');
    showScreens(next);
  }

  // 先换画面，再退历史。历史退得慢，等它的话，连点两下“返回”会退出这个页面
  function leaveScreens(count: number) {
    if (count === 0) return;
    showScreens(screensRef.current.slice(0, -count));
    window.history.go(-count);
  }

  return {
    /** 现在的画面。没有打开时是 undefined */
    screen: screens[screens.length - 1],
    direction,
    openScreen,
    /** 点页面上的按钮打开 */
    openEdit(screen: EditScreen, event: MouseEvent<HTMLElement>) {
      openerRef.current = event.currentTarget;
      openScreen(screen);
    },
    /** 从一个画面退回上一个。等接口回答时，访客可能已经自己返回了，那时不能再退一步 */
    goBack(from: EditScreen) {
      if (screensRef.current[screensRef.current.length - 1] === from) leaveScreens(1);
    },
    closeSheet: () => leaveScreens(screensRef.current.length),
  };
}

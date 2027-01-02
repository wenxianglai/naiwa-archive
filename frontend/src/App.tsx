import { useEffect, useLayoutEffect, useRef } from 'react';
import {
  BrowserRouter,
  createPath,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigationType,
} from 'react-router-dom';
import { sectionIndex } from './components/AppShell';
import { IconSprite } from './components/Icon';
import { LoginPrompt } from './components/LoginPrompt';
import { NavigationMotion } from './components/NavigationMotion';
import { pictureIdFrom } from './data/pictures';
import { isDemo } from './data/samples';
import { CategoriesPage } from './pages/CategoriesPage';
import { ExplorePage } from './pages/ExplorePage';
import { LandingPage } from './pages/LandingPage';
import { LoginPage } from './pages/LoginPage';
import { PicturePage } from './pages/PicturePage';
import { ProfilePage } from './pages/ProfilePage';
import { RankingPage } from './pages/RankingPage';
import { SignupPage } from './pages/SignupPage';
import { UserPage } from './pages/UserPage';
import { scrollToTop } from './scrollMotion';

/** 打开一页时从哪里看起。返回、前进和刷新时，浏览器自己会回到原来的地方 */
function StartPlace() {
  const location = useLocation();
  const navigationType = useNavigationType();
  const address = createPath(location);
  const lastAddressRef = useRef(address);
  const lastPathRef = useRef(location.pathname);

  // 直接打开 /#tour 这样的网址时，浏览器找这一节的时候，页面还是空的。所以画好以后再去那里
  useLayoutEffect(() => {
    const [visit] = performance.getEntriesByType('navigation') as PerformanceNavigationTiming[];
    if (visit?.type !== 'navigate') return; // 刷新，或者从别的网站返回
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ behavior: 'instant' });
  }, []);

  // 首页的滚动是平滑的，一次停在一节上（index.css）。从别的页面返回首页时，浏览器也会从顶部一路滑下去，
  // 或者停回第一节。所以先关掉这两样，等它回到原来的地方再打开
  useLayoutEffect(() => {
    if (navigationType !== 'POP') return;
    const { style } = document.documentElement;
    const turnOn = () => (style.scrollBehavior = style.scrollSnapType = '');
    style.scrollBehavior = 'auto';
    style.scrollSnapType = 'none';
    const timer = window.setTimeout(turnOn, 100);
    return () => {
      window.clearTimeout(timer);
      turnOn();
    };
  }, [location.pathname]);

  // 点了链接，就从顶部看起。顶栏的导览是 /#tour，直接去那一节
  useLayoutEffect(() => {
    // 点的就是现在这一页时，网址不变，React Router 用的是 REPLACE。
    // 搜索和选话题用的也是 REPLACE，但是网址变了，那时页面留在原来的地方
    const isSamePage = navigationType === 'REPLACE' && address === lastAddressRef.current;
    lastAddressRef.current = address;
    if (navigationType !== 'PUSH' && !isSamePage) return;
    if (isSamePage && !location.search && !location.hash && sectionIndex(location.pathname) >= 0) {
      if (window.scrollY > 0) return scrollToTop();
      return;
    }
    const section = location.hash && document.getElementById(location.hash.slice(1));
    if (section) section.scrollIntoView({ behavior: 'instant' });
    else window.scrollTo({ top: 0, behavior: 'instant' });
  }, [location, navigationType]);

  // 用“返回”离开一张图片，回到别的地址时，把焦点还给打开它的链接或者卡片。
  // 下一帧才找，因为图片墙要到第二次渲染才会摆好图片
  useEffect(() => {
    const lastPath = lastPathRef.current;
    lastPathRef.current = location.pathname;
    if (navigationType !== 'POP' || lastPath === location.pathname) return;
    const code = lastPath.startsWith('/picture/') ? lastPath.slice('/picture/'.length) : '';
    if (pictureIdFrom(code) === null) return;
    requestAnimationFrame(() => {
      document
        .querySelector<HTMLElement>(`main :is(a[href="/picture/${code}"], .card[data-code="${code}"]):not([tabindex="-1"])`)
        ?.focus({ preventScroll: true });
    });
  }, [location.pathname, navigationType]);

  return null;
}

/** 旧分享链接用页面锚点打开图片，替换当前历史记录以免返回时反复跳转。 */
function PictureLinks({ children }: { children: React.ReactNode }) {
  const { hash, key } = useLocation();
  const code = hash.slice(1);
  if (pictureIdFrom(code) === null) return children;
  // 替换地址会生成新的 key，记下这是不是直接打开的第一页，刷新后也能正确返回。
  return <Navigate to={`/picture/${code}`} replace state={{ directPicture: key === 'default' }} />;
}

export function App() {
  return (
    // 网址一变，页面马上跟着变。不关掉 useTransitions 的话要等一会儿，搜索时打字快就会丢字
    <BrowserRouter useTransitions={false}>
      <IconSprite />
      <StartPlace />
      <LoginPrompt />
      <NavigationMotion />
      <PictureLinks>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/index.html" element={<LandingPage />} />

          <Route path="/explore" element={<ExplorePage />} />
          <Route path="/explore.html" element={<ExplorePage />} />

          <Route path="/categories" element={<CategoriesPage />} />
          <Route path="/categories.html" element={<CategoriesPage />} />

          <Route path="/ranking" element={<RankingPage />} />
          <Route path="/ranking.html" element={<RankingPage />} />

          <Route path="/picture/:code" element={<PicturePage />} />
          <Route path="/user/:handle" element={<UserPage />} />
          {isDemo && <Route path="/user.html" element={<UserPage />} />}

          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/profile.html" element={<ProfilePage />} />

          <Route path="/login" element={<LoginPage />} />
          <Route path="/login.html" element={<LoginPage />} />

          <Route path="/signup" element={<SignupPage />} />
          <Route path="/signup.html" element={<SignupPage />} />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </PictureLinks>
    </BrowserRouter>
  );
}

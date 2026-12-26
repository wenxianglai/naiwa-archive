import { useLayoutEffect, useRef } from 'react';
import {
  BrowserRouter,
  createPath,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigationType,
} from 'react-router-dom';
import { IconSprite } from './components/Icon';
import { PictureDetailModal } from './components/PictureDetailModal';
import { CategoriesPage } from './pages/CategoriesPage';
import { ExplorePage } from './pages/ExplorePage';
import { LandingPage } from './pages/LandingPage';
import { LoginPage } from './pages/LoginPage';
import { ProfilePage } from './pages/ProfilePage';
import { RankingPage } from './pages/RankingPage';
import { SignupPage } from './pages/SignupPage';

/** 点了链接，就从页面的顶部开始看。返回、前进和刷新时，浏览器自己会回到原来的地方 */
function StartAtTop() {
  const location = useLocation();
  const navigationType = useNavigationType();
  const address = createPath(location);
  const lastAddressRef = useRef(address);

  useLayoutEffect(() => {
    // 点的就是现在这一页时，网址不变，React Router 用的是 REPLACE。
    // 搜索和选话题用的也是 REPLACE，但是网址变了，那时页面留在原来的地方
    const isSamePage = navigationType === 'REPLACE' && address === lastAddressRef.current;
    lastAddressRef.current = address;
    if (navigationType === 'PUSH' || isSamePage) window.scrollTo({ top: 0, behavior: 'instant' });
  }, [location, navigationType]);

  return null;
}

export function App() {
  return (
    // 网址一变，页面马上跟着变。不关掉 useTransitions 的话要等一会儿，搜索时打字快就会丢字
    <BrowserRouter useTransitions={false}>
      <IconSprite />
      <StartAtTop />
      {/* 要放在页面前面。关掉图片时，由它先把焦点还给页面；连点两下时，由它先决定第二下算不算 */}
      <PictureDetailModal />
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/index.html" element={<LandingPage />} />

        <Route path="/explore" element={<ExplorePage />} />
        <Route path="/explore.html" element={<ExplorePage />} />

        <Route path="/categories" element={<CategoriesPage />} />
        <Route path="/categories.html" element={<CategoriesPage />} />

        <Route path="/ranking" element={<RankingPage />} />
        <Route path="/ranking.html" element={<RankingPage />} />

        <Route path="/profile" element={<ProfilePage />} />
        <Route path="/profile.html" element={<ProfilePage />} />

        <Route path="/login" element={<LoginPage />} />
        <Route path="/login.html" element={<LoginPage />} />

        <Route path="/signup" element={<SignupPage />} />
        <Route path="/signup.html" element={<SignupPage />} />

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

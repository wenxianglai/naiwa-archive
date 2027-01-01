import { useLayoutEffect, useState } from 'react';
import { HashRouter, Navigate, Route, Routes, useLocation, useNavigationType } from 'react-router-dom';
import { IconSprite } from '../components/Icon';
import { Header } from './components/Header';
import { Message } from './components/Message';
import { UploadDialogs } from './features/pictures/UploadDialog';
import { ActivityPage } from './pages/ActivityPage';
import { CategoriesPage } from './pages/CategoriesPage';
import { DuplicatesPage } from './pages/DuplicatesPage';
import { ModelsPage } from './pages/ModelsPage';
import { OverviewPage } from './pages/OverviewPage';
import { PicturesPage } from './pages/PicturesPage';
import { BatchReviewPage } from './pages/BatchReviewPage';
import { ReviewPage } from './pages/ReviewPage';
import { ServerPage } from './pages/ServerPage';
import { UsersPage } from './pages/UsersPage';

/**
 * 每次打开一个页面，都是一个新的，数据也重新读。所以按已经打开的页面、返回，或者自己改地址，都有用。
 * 页面里换了筛选或者图片时，用 replace 改地址，那时还是原来的页面。
 */
function Pages() {
  const location = useLocation();
  const type = useNavigationType();
  const [visit, setVisit] = useState({ location, number: 1 });
  if (type !== 'REPLACE' && visit.location !== location) setVisit({ location, number: visit.number + 1 });

  // 返回时，浏览器自己会回到原来滚动到的地方
  useLayoutEffect(() => {
    if (type === 'PUSH') window.scrollTo(0, 0);
  }, [type, visit.number]);

  return (
    <Routes key={visit.number}>
      <Route path="/" element={<OverviewPage />} />
      <Route path="/review/batch" element={<BatchReviewPage />} />
      <Route path="/review/:digest?" element={<ReviewPage />} />
      <Route path="/pictures/:code?" element={<PicturesPage />} />
      <Route path="/categories" element={<CategoriesPage kind="series" />} />
      <Route path="/duplicates" element={<DuplicatesPage />} />
      <Route path="/trends" element={<CategoriesPage kind="tag" />} />
      <Route path="/users/:tab?" element={<UsersPage />} />
      <Route path="/activity" element={<ActivityPage />} />
      <Route path="/server" element={<ServerPage />} />
      <Route path="/models" element={<ModelsPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

// 地址都在 # 后面，例如 #/pictures/NW-000042。所以后台放在哪个地址下面都能用，服务器也只要给一个页面
export function App() {
  return (
    <HashRouter useTransitions={false}>
      <IconSprite />
      <Header />
      <Pages />
      <UploadDialogs />
      <Message />
    </HashRouter>
  );
}

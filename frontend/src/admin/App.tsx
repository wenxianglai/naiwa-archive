import { useLayoutEffect, useState } from 'react';
import { HashRouter, Navigate, Route, Routes, useLocation, useNavigationType } from 'react-router-dom';
import { IconSprite } from '../components/Icon';
import { Header, linkIndex } from './components/Header';
import { Message } from './components/Message';
import { PageDirection } from './components/PageData';
import { UploadDialogs } from './features/pictures/UploadDialog';
import { ActivityPage } from './pages/ActivityPage';
import { CategoriesPage } from './pages/CategoriesPage';
import { DuplicatesPage } from './pages/DuplicatesPage';
import { ModelsPage } from './pages/ModelsPage';
import { OverviewPage } from './pages/OverviewPage';
import { PicturesPage } from './pages/PicturesPage';
import { BatchReviewPage } from './pages/BatchReviewPage';
import { ReviewPage } from './pages/ReviewPage';
import { SubmissionsPage } from './pages/SubmissionsPage';
import { CommentReviewPage } from './pages/CommentReviewPage';
import { ServerPage } from './pages/ServerPage';
import { UsersPage } from './pages/UsersPage';

/**
 * 每次打开一个页面，都是一个新的，数据也重新读。所以按已经打开的页面、返回，或者自己改地址，都有用。
 * 页面里换了筛选或者图片时，用 replace 改地址，那时还是原来的页面。
 */
function Pages() {
  const location = useLocation();
  const type = useNavigationType();
  const [visit, setVisit] = useState({ location, number: 1, direction: 0 });
  if (type !== 'REPLACE' && visit.location !== location) {
    const from = linkIndex(visit.location.pathname);
    const to = linkIndex(location.pathname);
    const direction = type === 'PUSH' && !location.search && !location.hash && from >= 0 && to >= 0
      ? Math.sign(to - from) : 0;
    setVisit({ location, number: visit.number + 1, direction });
  }

  // 返回时由 PageData 在列表就绪后恢复位置。
  useLayoutEffect(() => {
    if (type === 'PUSH') window.scrollTo(0, 0);
  }, [type, visit.number]);

  return (
    <PageDirection value={type === 'PUSH' ? visit.direction : 0}>
      <Routes key={visit.number}>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/review/batch" element={<Navigate to="/tags" replace />} />
        <Route path="/tags" element={<BatchReviewPage />} />
        <Route path="/review/submissions" element={<SubmissionsPage />} />
        <Route path="/review/comments" element={<Navigate to="/comments" replace />} />
        <Route path="/comments" element={<CommentReviewPage />} />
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
    </PageDirection>
  );
}

// 地址都在 # 后面，例如 #/pictures/NW-000042。所以后台放在哪个地址下面都能用，服务器也只要给一个页面
export function App() {
  return (
    <HashRouter useTransitions={false}>
      <IconSprite />
      <div className="admin-frame">
        <Header />
        <div id="content" tabIndex={-1}><Pages /></div>
      </div>
      <UploadDialogs />
      <Message />
    </HashRouter>
  );
}

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { showPressFeedback } from '../pressFeedback';
import { App } from './App';
import './styles/base.css';
import './styles/navigation.css';
import '../styles/loading.css';
import '../styles/notices.css';
import './styles/overview.css';
import './styles/review.css';
import './styles/batchReview.css';
import './styles/pictures.css';
import './styles/upload.css';
import './styles/categories.css';
import './styles/duplicates.css';
import './styles/users.css';
import './styles/activity.css';
import './styles/server.css';
import './styles/models.css';
import './styles/emptyPanel.css';

showPressFeedback();

// 页面里的图片也能拖，松手时浏览器给的也是一个文件，小图就会被当成新图片。所以不让它们拖起来。
// 拖选中的文字时，target 不是元素
document.addEventListener('dragstart', (event) => {
  if (event.target instanceof Element) event.preventDefault();
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

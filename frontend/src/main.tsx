import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/base.css';
import './styles/layout.css';
import './styles/detail.css';
import './styles/index.css';
import './styles/explore.css';
import './styles/categories.css';
import './styles/ranking.css';
import './styles/profile.css';
import './styles/login.css';
import { App } from './App';
import { keepBackInSite } from './components/PictureDetailModal';

const rootEl = document.getElementById('root');
if (!rootEl) throw new Error('Missing #root element');

keepBackInSite();

createRoot(rootEl).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

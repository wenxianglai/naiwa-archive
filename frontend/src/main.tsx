import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/base.css';
import './styles/layout.css';
import './styles/detail.css';
import './styles/forms.css';
import './styles/index.css';
import './styles/explore.css';
import './styles/categories.css';
import './styles/ranking.css';
import './styles/profile.css';
import './styles/login.css';
import { App } from './App';
import { keepBackInSite } from './components/PictureDetailModal';
import { checkAccount } from './data/account';

const rootEl = document.getElementById('root');
if (!rootEl) throw new Error('Missing #root element');

keepBackInSite();
void checkAccount();

createRoot(rootEl).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

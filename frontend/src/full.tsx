import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles/base.css';
import './styles/loading.css';
import './styles/notices.css';
import './styles/layout.css';
import './styles/picture.css';
import './styles/comments.css';
import './styles/forms.css';
import './styles/index.css';
import './styles/explore.css';
import './styles/categories.css';
import './styles/ranking.css';
import './styles/profile.css';
import './styles/login.css';
import { App } from './App';
import { checkAccount } from './data/account';
import { ignoreSecondPress } from './doublePress';
import { showPressFeedback } from './pressFeedback';

const rootEl = document.getElementById('root');
if (!rootEl) throw new Error('Missing #root element');

ignoreSecondPress();
showPressFeedback();
void checkAccount();

document.addEventListener('dragstart', (event) => {
  if (event.target instanceof HTMLImageElement) event.preventDefault();
});

createRoot(rootEl).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

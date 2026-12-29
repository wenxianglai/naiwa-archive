import type { MouseEvent } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { SECTIONS, type SectionId } from './sections';

export function LandingFooter({ onNavigate }: { onNavigate: (id: SectionId) => void }) {
  function handleSectionClick(event: MouseEvent<HTMLAnchorElement>, id: SectionId) {
    if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) onNavigate(id);
  }

  return (
    <footer className="landing-footer" aria-label="页脚">
      <div className="footer-inner">
        <div className="footer-main">
          <div className="footer-brand">
            <a
              className="footer-logo"
              href="#hero"
              aria-label="奶蛙档案馆，回到顶部"
              onClick={(event) => handleSectionClick(event, 'hero')}
            >
              <img src="/images/logo.svg" alt="" width={28} height={28} />
              <span>奶蛙档案馆</span>
            </a>
            <p className="footer-tagline">
              收录经典奶蛙表情、系列合集与同人二创，打开即看、随手收藏。
            </p>
          </div>

          <nav className="footer-nav" aria-label="页脚导航">
            <div className="footer-col">
              <h3>探索图库</h3>
              <ul>
                <li><Link to="/explore">发现奶蛙</Link></li>
                <li><Link to="/categories">分类合集</Link></li>
                <li><Link to="/ranking">人气排行</Link></li>
                <li><Link to="/profile">我的喜欢</Link></li>
              </ul>
            </div>

            <div className="footer-col">
              <h3>本页导览</h3>
              <ul>
                {SECTIONS.map(({ id, name }) => (
                  <li key={id}>
                    <a href={`#${id}`} onClick={(event) => handleSectionClick(event, id)}>
                      {name}
                    </a>
                  </li>
                ))}
              </ul>
            </div>

            <div className="footer-col">
              <h3>账号与项目</h3>
              <ul>
                <li><Link to="/login">登录账号</Link></li>
                <li><Link to="/signup">注册账号</Link></li>
                <li>
                  <a href="https://github.com/wenxianglai/naiwa-archive" target="_blank" rel="noreferrer">
                    GitHub
                    <span className="footer-ext" aria-hidden="true">↗</span>
                  </a>
                </li>
                <li>
                  <a href="https://bkso.baidu.com/item/%E5%A5%B6%E8%9B%99/69649754" target="_blank" rel="noreferrer">
                    奶蛙词条
                    <span className="footer-ext" aria-hidden="true">↗</span>
                  </a>
                </li>
              </ul>
            </div>
          </nav>
        </div>

        <div className="footer-bottom">
          <p className="footer-copy">© 2026 奶蛙档案馆 · NAIWA ARCHIVE · 仅收录奶蛙及相关二创</p>
          <a className="footer-top" href="#hero" onClick={(event) => handleSectionClick(event, 'hero')}>
            回到顶部
            <Icon name="chevron-down" />
          </a>
        </div>
      </div>
    </footer>
  );
}

import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlbumsSection } from '../features/landing/AlbumsSection';
import { HeroSection } from '../features/landing/HeroSection';
import { LineupSection } from '../features/landing/LineupSection';
import { TourSection } from '../features/landing/TourSection';

// 首页，从上到下是开场、分类、导览和合影，各是 features/landing/ 里的一个组件
export function LandingPage() {
  const tourRef = useRef<HTMLElement | null>(null);
  const lineupRef = useRef<HTMLElement | null>(null);
  const [isPhone, setIsPhone] = useState(() => window.matchMedia('(max-width: 767px)').matches);
  const [isEnterAside, setIsEnterAside] = useState(false); // 手机底部的按钮让开了

  useEffect(() => {
    document.title = '奶蛙档案馆';
    const media = window.matchMedia('(max-width: 767px)');
    const onChange = () => setIsPhone(media.matches);
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, []);

  // 手机上，导览经过屏幕中间时，底部的按钮让开。滚到合影时，按钮已经在自己的位置上，不用再让
  useEffect(() => {
    const tour = tourRef.current;
    const lineup = lineupRef.current;
    if (!tour || !lineup) return;

    const seen = { tour: false, lineup: false };
    const sync = () => setIsEnterAside(seen.tour && !seen.lineup);

    const tourEye = new IntersectionObserver(
      (entries) => {
        seen.tour = entries[entries.length - 1]?.isIntersecting ?? false;
        sync();
      },
      { rootMargin: '-50% 0px' },
    );
    const lineupEye = new IntersectionObserver(
      (entries) => {
        seen.lineup = entries[entries.length - 1]?.isIntersecting ?? false;
        sync();
      },
      { rootMargin: '0px' },
    );

    tourEye.observe(tour);
    lineupEye.observe(lineup);
    return () => {
      tourEye.disconnect();
      lineupEye.disconnect();
    };
  }, []);

  return (
    // 不让图片和链接被鼠标拖走
    <main className="stage page-landing" onDragStart={(event) => event.preventDefault()}>
      <header className="top">
        <div className="top-bar label-lg">
          <a className="top-logo" href="#hero" aria-label="回到顶部">
            <img src="/images/logo.svg" alt="奶蛙档案馆" />
          </a>
          <nav aria-label="页面导航">
            <a href="#albums">分类</a>
            <a href="#tour">导览</a>
            <a href="#lineup">合影</a>
          </nav>
          <Link className="pill" to="/login">
            进入档案馆
          </Link>
        </div>
      </header>

      <HeroSection isPhone={isPhone} />
      <AlbumsSection isPhone={isPhone} />
      <TourSection isPhone={isPhone} sectionRef={tourRef} />
      <LineupSection isEnterAside={isEnterAside} lineupRef={lineupRef} />
    </main>
  );
}

import face from '../images/extra-627.webp';
import second from '../images/extra-525.webp';
import third from '../images/extra-626.webp';
import fourth from '../images/extra-628.webp';
import fifth from '../images/extra-632.webp';
import photo from '../images/extra-701.webp';
import author from '../images/extra-646.webp';
import reply from '../images/extra-790.webp';

type Kind = 'users' | 'submissions' | 'comments' | 'activity';

function Illustration({ kind }: { kind: Kind }) {
  switch (kind) {
    case 'users':
      return [face, second, third, fourth, fifth].map((src) => <img key={src} src={src} alt="" />);
    case 'submissions':
      return <><i /><img src={photo} alt="" /><i /><img src={face} alt="" /></>;
    case 'comments':
      return [author, reply].map((src) => <div key={src}><img src={src} alt="" /><span /></div>);
    case 'activity':
      return (
        <>
          {Array.from({ length: 64 }, (_, i) => <i key={i} />)}
          <b>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M12 21 3 12C-2 6 6-1 12 6c6-7 14 0 9 6Z" />
            </svg>
            0
          </b>
        </>
      );
  }
}

export function EmptyPanel({ kind, children }: { kind: Kind; children: string }) {
  return (
    <section className="empty-panel">
      <div className={`empty-art empty-${kind}`} aria-hidden="true"><Illustration kind={kind} /></div>
      <h2>{children}</h2>
    </section>
  );
}

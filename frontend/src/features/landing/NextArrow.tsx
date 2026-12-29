import { Icon } from '../../components/Icon';
import { SECTIONS } from './sections';
import type { SectionId } from './sections';

// 一节底部的箭头，点一下去下一节。to 是下一节
export function NextArrow({ to }: { to: SectionId }) {
  const { name } = SECTIONS.find((section) => section.id === to)!;
  return (
    <a className="next" href={`#${to}`} aria-label={`往下看${name}`}>
      <Icon name="double-chevron-down" />
    </a>
  );
}

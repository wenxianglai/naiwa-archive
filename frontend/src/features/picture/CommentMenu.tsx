// 评论右边的“⋮”，点开以后有一个按钮：自己的评论可以删除，示例评论可以举报
import { useEffect, useRef, useState } from 'react';
import { Icon } from '../../components/Icon';

interface CommentMenuProps {
  /** 按钮上的文字。举报以后变成“已举报”，菜单不关，这样看得到结果 */
  readonly choice: string;
  readonly onChoose: () => void;
}

export function CommentMenu({ choice, onChoose }: CommentMenuProps) {
  const [isOpen, setIsOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  // 打开以后，点别的地方或者按 Esc 就关掉
  useEffect(() => {
    if (!isOpen) return;
    function handleClick(event: MouseEvent) {
      if (event.target instanceof Node && !menuRef.current?.contains(event.target)) setIsOpen(false);
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape' || document.querySelector('dialog[open]')) return;
      event.preventDefault(); // 页面看到以后，就不会也返回
      if (menuRef.current?.contains(document.activeElement)) triggerRef.current?.focus({ preventScroll: true });
      setIsOpen(false);
    }
    window.addEventListener('click', handleClick);
    window.addEventListener('keydown', handleKeyDown, true); // 要在页面之前
    return () => {
      window.removeEventListener('click', handleClick);
      window.removeEventListener('keydown', handleKeyDown, true);
    };
  }, [isOpen]);

  return (
    <div ref={menuRef} className="comment-menu">
      <button
        ref={triggerRef}
        className="comment-dots"
        type="button"
        aria-label="更多"
        aria-expanded={isOpen}
        onClick={() => setIsOpen(!isOpen)}
      >
        <Icon name="more" />
      </button>
      {isOpen && (
        <button className="comment-choice label-lg" type="button" onClick={onChoose}>
          <span aria-live="polite" className={choice === '已举报' ? 'notice-text' : undefined}>
            {choice}
          </span>
        </button>
      )}
    </div>
  );
}

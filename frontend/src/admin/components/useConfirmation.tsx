import { useId, useLayoutEffect, useRef, useState } from 'react';
import { Dialog, DialogHeader } from './Dialog';
import type { NavIconName } from './NavIcon';
import { PressButton } from './PressButton';

type Question = {
  title: string;
  message: string;
  action: string;
  icon: NavIconName;
  danger?: boolean;
};

/** 只有明确按下确认才继续。关闭、切页和卸载都视为取消。 */
export function useConfirmation() {
  const dialog = useRef<HTMLDialogElement>(null);
  const description = useId();
  const [question, setQuestion] = useState<Question>();
  const pending = useRef<(accepted: boolean) => void>(undefined);

  useLayoutEffect(() => () => {
    pending.current?.(false);
    pending.current = undefined;
  }, []);

  function ask(next: Question) {
    if (pending.current) return Promise.resolve(false);
    return new Promise<boolean>((resolve) => {
      pending.current = resolve;
      setQuestion(next);
    });
  }

  const confirmation = question && (
    <Dialog ref={dialog} className="dialog" aria-label={question.title} aria-describedby={description}
      onKeyDown={event => event.stopPropagation()}
      onClosed={() => {
        pending.current?.(dialog.current?.returnValue === 'accept');
        pending.current = undefined;
        setQuestion(undefined);
      }}>
      <DialogHeader icon={question.icon}>{question.title}</DialogHeader>
      <div className="dialog-body" id={description}>{question.message}</div>
      <div className="dialog-foot button-pair">
        <button type="button" data-close className="button button-quiet">取消</button>
        <PressButton className={question.danger ? 'button button-danger' : 'button'}
          onPress={() => dialog.current?.close('accept')}>{question.action}</PressButton>
      </div>
    </Dialog>
  );
  return { ask, confirmation };
}

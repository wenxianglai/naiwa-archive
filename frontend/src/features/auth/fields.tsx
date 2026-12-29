import type { InputHTMLAttributes } from 'react';

interface FieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange'> {
  readonly id: string;
  readonly label: string;
  readonly hint?: string;
  /** 填错时的提示。没有问题时是空的 */
  readonly problem?: string;
  readonly onText: (text: string) => void;
}

function Input({ id, hint, problem, onText, 'aria-describedby': describedBy, ...others }: Omit<FieldProps, 'label'>) {
  const feedbackId = `${id}-${hint && !problem ? 'hint' : 'problem'}`;
  return (
    <input
      className="field"
      id={id}
      autoCapitalize="off"
      spellCheck={false}
      aria-describedby={describedBy ? `${describedBy} ${feedbackId}` : feedbackId}
      aria-invalid={!!problem}
      onChange={(event) => onText(event.target.value)}
      {...others}
    />
  );
}

export function Problem({ id, problem }: { readonly id?: string; readonly problem?: string }) {
  return (
    <p className="problem" id={id && `${id}-problem`} role="alert">
      {problem && <span key={problem} className="notice-text">{problem}</span>}
    </p>
  );
}

function FieldFeedback({ id, hint, problem }: Pick<FieldProps, 'id' | 'hint' | 'problem'>) {
  return (
    <>
      {hint && !problem && <p className="field-hint" id={`${id}-hint`}>{hint}</p>}
      <Problem id={id} problem={problem} />
    </>
  );
}

export function TextField({ label, ...input }: FieldProps) {
  return (
    <div>
      <label className="field-label label-lg" htmlFor={input.id}>
        {label}
      </label>
      <Input type="text" {...input} />
      <FieldFeedback {...input} />
    </div>
  );
}

interface PasswordFieldProps extends FieldProps {
  readonly isShown: boolean;
  readonly onShow: (isShown: boolean) => void;
}

/** 密码框，右边的按钮可以把密码显示出来 */
export function PasswordField({ label, isShown, onShow, ...input }: PasswordFieldProps) {
  return (
    <div>
      <label className="field-label label-lg" htmlFor={input.id}>
        {label}
      </label>
      <div className="password">
        <Input type={isShown ? 'text' : 'password'} {...input} />
        <button
          type="button"
          aria-label={isShown ? '隐藏密码' : '显示密码'}
          aria-pressed={isShown}
          // 点按钮时，光标留在密码框里
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => onShow(!isShown)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path opacity={isShown ? 1 : 0} d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" />
            <path opacity={isShown ? 0 : 1} d="M3 10c2 3 5.2 5 9 5s7-2 9-5M5.5 13.2L3.8 15.6M9.5 14.8L8.7 17.7M14.5 14.8l.8 2.9M18.5 13.2l1.7 2.4" />
          </svg>
        </button>
      </div>
      <FieldFeedback {...input} />
    </div>
  );
}

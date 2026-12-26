import type { FormEvent } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import type { LoginErrand } from '../components/LoginPrompt';
import { signUp, useAccount } from '../data/account';
import { explain } from '../data/api';
import { likeAfterLogin } from '../data/pictures';
import { checkNewPassword, checkNickname, enterScreen } from '../features/auth/authValidation';
import { PasswordField, TextField } from '../features/auth/fields';
import { FrogCrowd, type FrogCrowdHandle } from '../features/auth/FrogCrowd';
import { passwordStrength } from '../features/auth/passwordStrength';
import { RecoveryCard } from '../features/auth/RecoveryCard';
import { useAuthForm } from '../features/auth/useAuthForm';

export function SignupPage() {
  const stageRef = useRef<HTMLElement | null>(null);
  const frogsRef = useRef<FrogCrowdHandle | null>(null);

  const account = useAccount();
  const navigate = useNavigate();
  // 从点赞或者评论来的，注册以后替他点上赞（评论没有要点的图片），再回到原来的页面
  const errand = useLocation().state as LoginErrand | null;

  const { valueOf, field, passwordField, isSending, isPasswordShown, submit, forgetSecrets } = useAuthForm(
    {},
    () => frogsRef.current?.shakeHeads(),
  );
  const [recoveryCode, setRecoveryCode] = useState('');
  const isDone = recoveryCode !== '';
  const strength = passwordStrength(valueOf('password'));

  useEffect(() => {
    document.title = '奶蛙档案馆 — 注册';
  }, []);

  useEffect(() => {
    if (!isDone) return;
    forgetSecrets();
    enterScreen();
    frogsRef.current?.lookAgain();
  }, [isDone]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const username = valueOf('nickname').trim();
    const password = valueOf('password');
    void submit(
      { nickname: checkNickname(username), password: checkNewPassword(password) },
      async () => {
        setRecoveryCode(await signUp({ username, password }));
        if (errand?.like !== undefined) void likeAfterLogin(errand.like);
      },
      (error) => ({ password: explain(error) }),
    );
  }

  // 已经登录的人不用再注册。刚注册好时先把恢复码给他看
  if (account && !isDone && !isSending) return <Navigate to="/profile" replace />;

  return (
    <main
      ref={stageRef}
      className="stage page-auth"
      data-form={true}
      data-welcome={isDone}
      data-peek={isPasswordShown}
    >
      <FrogCrowd ref={frogsRef} stageRef={stageRef} />

      <form className="middle" noValidate onSubmit={handleSubmit}>
        {!isDone ? (
          <div key="form" className="fields" data-screen="signup">
            <h1 className="big" tabIndex={-1}>
              注册
            </h1>

            <TextField
              {...field('nickname')}
              label="昵称"
              autoComplete="nickname"
              placeholder="奶蛙该怎么称呼你?"
            />
            <PasswordField
              {...passwordField()}
              label="密码"
              autoComplete="new-password"
              placeholder="设个密码，6 到 15 位"
            >
              {/* 外面这层一直都在，读屏软件才会念出里面后来出现的文字 */}
              <div aria-live="polite">
                {strength && (
                  <div className="strength" data-level={strength.level}>
                    <div className="strength-bars" aria-hidden="true">
                      <span />
                      <span />
                      <span />
                    </div>
                    <p className="strength-tip">
                      <span key={strength.tip} className="notice-text">{strength.tip}</span>
                    </p>
                  </div>
                )}
              </div>
            </PasswordField>

            <button className="pill" type="submit" aria-disabled={isSending} aria-busy={isSending}>
              {isSending ? '正在注册…' : '注册'}
            </button>

            <div className="links body-md">
              <Link to="/login" state={errand && { ...errand, steps: errand.steps + 1 }}>
                已有账号？去登录
              </Link>
            </div>
          </div>
        ) : (
          <div key="hello" className="fields">
            <h1 className="big" tabIndex={-1}>
              欢迎，奶家人
            </h1>
            {account && <RecoveryCard userId={account.id} code={recoveryCode} />}
          </div>
        )}

        {/* 填表单时里面是空的，但手机上仍要在底部留出位置 */}
        <div className="enter">
          {isDone && (
            <button
              className="pill"
              type="button"
              onClick={() => (errand ? navigate(-errand.steps) : navigate('/profile'))}
            >
              {errand ? '存好了，回去接着看' : '存好了，去我的主页'}
            </button>
          )}
        </div>
      </form>
    </main>
  );
}

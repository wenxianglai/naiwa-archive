import type { FormEvent } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { signUpVisitor } from '../data/visitor';
import { checkAccount, enterScreen } from '../features/auth/authValidation';
import { FrogCrowd, type FrogCrowdHandle } from '../features/auth/FrogCrowd';
import { passwordStrength } from '../features/auth/passwordStrength';

export function SignupPage() {
  const stageRef = useRef<HTMLElement | null>(null);
  const frogsRef = useRef<FrogCrowdHandle | null>(null);

  const [isDone, setIsDone] = useState(false);
  const [nickname, setNickname] = useState('');
  const [account, setAccount] = useState('');
  const [password, setPassword] = useState('');
  const [problems, setProblems] = useState<{ nickname?: string; account?: string; password?: string }>({});
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    document.title = '奶蛙档案馆 — 注册';
  }, []);

  const strength = passwordStrength(password);

  // 只检查有没有填好，然后把昵称交给个人主页，不发送也不保存其他内容。接入 API 时在这里提交
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextProblems: { nickname?: string; account?: string; password?: string } = {};
    const accountProblem = checkAccount(account);
    if (accountProblem) nextProblems.account = accountProblem;

    if (!nickname.trim()) nextProblems.nickname = '先取个昵称吧';
    else if (nickname.trim().length > 16) nextProblems.nickname = '昵称最多 16 个字';

    if (!password) nextProblems.password = '请填写密码';
    else if (password.length < 8) nextProblems.password = '密码至少 8 位';

    const firstWrong = (['nickname', 'account', 'password'] as const).find((name) => nextProblems[name]);
    if (firstWrong) {
      setProblems(nextProblems);
      frogsRef.current?.shakeHeads();
      document.getElementById(firstWrong)?.focus();
      return;
    }

    signUpVisitor(nickname.trim());
    setIsDone(true);
    setPassword('');
    setShowPassword(false);
    requestAnimationFrame(() => {
      enterScreen();
      frogsRef.current?.lookAgain();
    });
  }

  return (
    <main
      ref={stageRef}
      className="stage page-auth"
      data-form={!isDone}
      data-welcome={isDone}
      data-peek={showPassword}
    >
      <FrogCrowd ref={frogsRef} stageRef={stageRef} />

      <form className="middle" noValidate onSubmit={handleSubmit}>
        {/* key 不同，React 才会为欢迎语换上新的元素，它才会弹出来 */}
        {!isDone ? (
          <div key="form" className="fields pop">
            <h1 className="big" tabIndex={-1}>
              注册
            </h1>

            <div>
              <label className="label-lg" htmlFor="nickname">
                昵称
              </label>
              <input
                className="field"
                id="nickname"
                type="text"
                autoComplete="nickname"
                autoCapitalize="off"
                spellCheck={false}
                placeholder="奶蛙该怎么称呼你?"
                aria-describedby="nickname-problem"
                aria-invalid={!!problems.nickname}
                value={nickname}
                onChange={(event) => {
                  setNickname(event.target.value);
                  setProblems((prev) => ({ ...prev, nickname: '' }));
                }}
              />
              <p className="problem" id="nickname-problem" role="alert">
                {problems.nickname || ''}
              </p>
            </div>

            <div>
              <label className="label-lg" htmlFor="account">
                手机号或邮箱
              </label>
              <input
                className="field"
                id="account"
                type="text"
                autoComplete="username"
                autoCapitalize="off"
                spellCheck={false}
                placeholder="留个手机号或邮箱"
                aria-describedby="account-problem"
                aria-invalid={!!problems.account}
                value={account}
                onChange={(event) => {
                  setAccount(event.target.value);
                  setProblems((prev) => ({ ...prev, account: '' }));
                }}
              />
              <p className="problem" id="account-problem" role="alert">
                {problems.account || ''}
              </p>
            </div>

            <div>
              <label className="label-lg" htmlFor="password">
                密码
              </label>
              <div className="password">
                <input
                  className="field"
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  autoCapitalize="off"
                  spellCheck={false}
                  placeholder="设个密码，至少 8 位"
                  aria-describedby="password-problem"
                  aria-invalid={!!problems.password}
                  value={password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    setProblems((prev) => ({ ...prev, password: '' }));
                  }}
                />
                <button
                  type="button"
                  aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  aria-pressed={showPassword}
                  // 点按钮时，光标留在密码框里
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => setShowPassword((prev) => !prev)}
                >
                  {showPassword ? (
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" />
                    </svg>
                  ) : (
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M3 10c2 3 5.2 5 9 5s7-2 9-5M5.5 13.2L3.8 15.6M9.5 14.8L8.7 17.7M14.5 14.8l.8 2.9M18.5 13.2l1.7 2.4" />
                    </svg>
                  )}
                </button>
              </div>
              <p className="problem" id="password-problem" role="alert">
                {problems.password || ''}
              </p>

              {/* 外面这层一直都在，读屏软件才会念出里面后来出现的文字 */}
              <div aria-live="polite">
                {strength && (
                  <div className="strength" data-level={strength.level}>
                    <div className="strength-bars" aria-hidden="true">
                      <span />
                      <span />
                      <span />
                    </div>
                    <p className="strength-tip">{strength.tip}</p>
                  </div>
                )}
              </div>
            </div>

            <button className="pill" type="submit">
              注册
            </button>

            <div className="links body-md">
              <Link to="/login">已有账号？去登录</Link>
            </div>
          </div>
        ) : (
          <div key="hello" className="hello pop" role="status">
            <h1 className="big" tabIndex={-1}>
              欢迎，奶家人
            </h1>
            <p className="note">你的档案已经建好了。</p>
          </div>
        )}

        {/* 填表单时里面是空的，但手机上仍要在底部留出位置 */}
        <div className="enter">
          {isDone && (
            <Link className="pill" to="/profile">
              去我的主页
            </Link>
          )}
        </div>
      </form>
    </main>
  );
}

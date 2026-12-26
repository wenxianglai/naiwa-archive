// 用户 ID 和恢复码。注册、找回密码和换恢复码以后显示。
// 接口只给这一次，关掉就看不到了，所以请访客存下来。恢复码不能写进网址和浏览器的存储里
import { useEffect, useState } from 'react';

interface RecoveryCardProps {
  readonly userId: number;
  readonly code: string;
}

export function RecoveryCard({ userId, code }: RecoveryCardProps) {
  const [isSaved, setIsSaved] = useState(false);
  const [isCopying, setIsCopying] = useState(false);
  const [result, setResult] = useState('');
  const text = `奶蛙档案馆\n用户 ID：${userId}\n恢复码：${code}\n登录用 ID 和密码。忘了密码时，用恢复码换一个新的。\n`;

  // 还没有存就要关掉网页时，浏览器会先问一声
  useEffect(() => {
    if (isSaved) return;
    const askFirst = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', askFirst);
    return () => window.removeEventListener('beforeunload', askFirst);
  }, [isSaved]);

  async function handleCopy() {
    if (isCopying) return;
    setIsCopying(true);
    try {
      await navigator.clipboard.writeText(text);
      setIsSaved(true);
      setResult('已复制，找个安全的地方存好');
    } catch {
      setResult('没有复制成功，可以截图或者抄下来');
    } finally {
      setIsCopying(false);
    }
  }

  function handleDownload() {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    link.download = `奶蛙档案馆 ${userId} 号的恢复码.txt`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    setIsSaved(true);
    setResult('正在保存…');
  }

  return (
    <div className="recovery">
      <dl>
        <dt className="label-md">用户 ID，登录时要用</dt>
        <dd className="recovery-id number">{userId}</dd>
        <dt className="label-md">恢复码，忘了密码时要用</dt>
        <dd className="recovery-code number">{code}</dd>
      </dl>
      <div className="recovery-actions">
        <button
          className="button label-lg"
          type="button"
          aria-busy={isCopying}
          aria-disabled={isCopying}
          onClick={handleCopy}
        >
          复制
        </button>
        <button className="button label-lg" type="button" onClick={handleDownload}>
          存成文件
        </button>
      </div>
      <p className="recovery-note label-md" role="status">
        {result ? <span key={result} className="notice-text">{result}</span> : '恢复码只显示这一次，请现在存好'}
      </p>
    </div>
  );
}

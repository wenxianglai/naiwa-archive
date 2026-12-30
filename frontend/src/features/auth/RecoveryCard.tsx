import { useEffect, useState } from 'react';
import { Icon } from '../../components/Icon';
import { recoveryText, type RecoveryDetails } from './recoveryText';

interface RecoveryCardProps extends RecoveryDetails {
  readonly continueLabel: string;
  readonly onContinue: () => void;
}

const feedback = {
  ready: '恢复码只在这里显示，离开前请存好。',
  copying: '正在复制…',
  copied: '已复制账号和恢复码，请粘贴到安全的地方。',
  failed: '没能复制，请下载文件或展开恢复码手动保存。',
  download: '请确认文件已下载，并把它放在安全的地方。',
  confirm: '离开后就看不到这份恢复码了。确定已存好？',
};

export function RecoveryCard({ userId, loginName, code, continueLabel, onContinue }: RecoveryCardProps) {
  const [status, setStatus] = useState<keyof typeof feedback>('ready');
  const [visible, setVisible] = useState(false);
  const exported = status === 'copied' || status === 'download';
  const text = recoveryText({ userId, loginName, code });

  useEffect(() => {
    if (exported) return;
    const askFirst = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', askFirst);
    return () => window.removeEventListener('beforeunload', askFirst);
  }, [exported]);

  async function handleCopy() {
    setStatus('copying');
    try {
      await navigator.clipboard.writeText(text);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
  }

  function handleDownload() {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    link.download = `奶蛙档案馆-${userId}-账号和恢复码.txt`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    setStatus('download');
  }

  function proceed() {
    if (exported || status === 'confirm') onContinue();
    else setStatus('confirm');
  }

  return (
    <div className="recovery" data-exported={exported}>
      <div className="recovery-details">
        <p className="label-lg">{loginName ? '你的用户名' : '你的数字账号'}</p>
        <p className="recovery-id number">{loginName ?? userId}</p>
        <p className="body-md">忘记密码时要用恢复码，请勿分享。</p>
        <button type="button" className="label-lg" aria-expanded={visible} onClick={() => setVisible(!visible)}>
          {visible ? '隐藏恢复码' : '查看恢复码'}
        </button>
        {visible && <p className="recovery-code number">{code}</p>}
      </div>
      <div className="recovery-actions">
        <button className="button label-lg" type="button" disabled={status === 'copying'} onClick={handleDownload}>
          <Icon name="download" />下载账号和恢复码
        </button>
        <button className="button label-lg" type="button" disabled={status === 'copying'} onClick={handleCopy}>
          {status === 'copied' ? '已复制' : '复制备份'}
        </button>
      </div>
      <p className="recovery-note body-md" role="status">{feedback[status]}</p>
      <button className="button recovery-continue" type="button" disabled={status === 'copying'} onClick={proceed}>
        {status === 'confirm' ? '确认离开' : continueLabel}
      </button>
    </div>
  );
}

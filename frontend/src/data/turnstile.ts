import { ApiError } from '../../naiwa';

type Turnstile = {
  render: (host: HTMLElement, options: Record<string, unknown>) => string;
  remove: (id: string) => void;
};

declare global {
  interface Window { turnstile?: Turnstile }
}

export function verify(sitekey: string, action: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'turnstile-dialog';
    dialog.setAttribute('aria-label', '安全验证');
    const host = document.createElement('div');
    host.textContent = '正在加载验证…';
    const cancel = document.createElement('button');
    cancel.textContent = '取消';
    dialog.append(host, cancel);
    document.body.append(dialog);
    dialog.showModal();

    let widget: string | undefined;
    const timer = window.setTimeout(fail, 120_000);
    function finish(token?: string) {
      if (!dialog.isConnected) return;
      clearTimeout(timer);
      dialog.close();
      dialog.remove();
      if (widget) window.turnstile?.remove(widget);
      if (token) resolve(token);
      else reject(new ApiError(403, 'CHALLENGE_FAILED', '验证没有完成，请重试'));
    }
    function fail() { finish(); }
    cancel.onclick = fail;
    dialog.oncancel = fail;
    function render() {
      if (!dialog.isConnected) return;
      if (!window.turnstile) return fail();
      host.textContent = '';
      try {
        widget = window.turnstile.render(host, {
          sitekey, action, size: 'compact', callback: finish,
          'expired-callback': fail, 'error-callback': fail, 'timeout-callback': fail,
        });
      } catch { fail(); }
    }
    if (window.turnstile) return render();
    const script = document.createElement('script');
    script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    script.onload = render;
    script.onerror = () => { script.remove(); fail(); };
    document.head.append(script);
  });
}

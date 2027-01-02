import { readdirSync } from 'node:fs';
import { Agent } from 'node:http';
import { defineConfig } from 'vite';
import type { Plugin, ProxyOptions } from 'vite';
import react from '@vitejs/plugin-react';

const BACKEND = 'http://127.0.0.1:8000';

// 快速滚动时复用到 API 的连接，避免每张缩略图都占用新的本地端口。
const api: ProxyOptions = {
  target: BACKEND,
  changeOrigin: true,
  agent: new Agent({ keepAlive: true, maxSockets: 12, maxFreeSockets: 6, timeout: 4000 }),
};

/** 后台的接口和图片。后端没有在运行时就断开连接，页面才知道是连不上 */
const admin: ProxyOptions = {
  target: BACKEND,
  configure(proxy) {
    proxy.on('error', (_error, _request, response) => {
      response.destroy();
    });
  },
};

// 页面请求自己网址下的 /api/v1，由 Vite 转给后端。所以浏览器只和一个网址打交道，登录的 Cookie 才有用。
// /admin/ 是后台的页面，由 Vite 给，它下面的其余地址都转给后端
const proxy = { '/api/v1': api, '^/admin(?!/(index\\.html)?(\\?|$))': admin };

/**
 * 后台的安全规则写在 backend/admin/server.py 里，这里用差不多一样的，不然有的东西在这里好好的，打包以后就不见了，
 * 例如写在 CSS 里的 data: 图片。只多放行 Vite 自己要用的：写进页面的脚本和样式，WebSocket，
 * 还有它重新启动时，页面用来等它的 worker。没有这个 worker，后台的页面不会自己刷新
 */
const adminRules: Plugin = {
  name: 'admin-rules',
  // 小的图片，Vite 会直接写进代码里。后台的要留着文件
  config: () => ({ build: { assetsInlineLimit: (file) => (file.includes('/src/admin/') ? false : undefined) } }),
  configureServer(server) {
    server.middlewares.use('/admin/', (_request, response, next) => {
      response.setHeader(
        'Content-Security-Policy',
        "default-src 'self'; img-src 'self' blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self' ws:; worker-src blob:",
      );
      next();
    });
  },
};

// Cloudflare 静态资源和 SPA 回退页面共用。Turnstile 需要脚本和子框架。
const browserHeaders = `/*
  Content-Security-Policy: default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; script-src 'self' https://challenges.cloudflare.com; frame-src https://challenges.cloudflare.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; media-src 'self' blob:
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: no-referrer
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  Strict-Transport-Security: max-age=31536000
`;

// 按实际文件名生成规则，避免旧地址回退到的首页也被缓存。首页插图没有哈希，只缓存五分钟。
const landingImage = /^(?:logo\.svg|signin-flag\.webp|poster-(?:phone|desktop)\.webp|(?:float|lineup|ring-(?:classic|meme|scene|variant|fanart))-[1-9]\d*\.webp)$/;
const bundleCache: Plugin = {
  name: 'bundle-cache',
  apply: 'build',
  enforce: 'post',
  generateBundle(_, bundle) {
    const bundles = Object.keys(bundle)
      .filter(name => /^assets\/[\w-]+(?:\.[\w-]+)*-[\w-]{8}\.(js|css)$/.test(name))
      .sort()
      .map(name => `/${name}\n  Cache-Control: public, max-age=31536000, immutable\n`)
      .join('');
    const images = readdirSync(new URL('./public/images/', import.meta.url), { withFileTypes: true })
      .filter(file => file.isFile() && landingImage.test(file.name))
      .map(file => file.name)
      .sort()
      .map(name => `/images/${name}\n  Cache-Control: public, max-age=300, must-revalidate\n`)
      .join('');
    this.emitFile({ type: 'asset', fileName: '_headers', source: browserHeaders + bundles + images });
  },
};

export default defineConfig({
  // 入口和轻量图库必须能由 iPhone 6 上的 Safari 12 解析。
  build: { target: 'safari12' },
  plugins: [react(), adminRules, bundleCache],
  server: { host: '127.0.0.1', port: 5173, proxy },
  preview: { host: '127.0.0.1', port: 5173, proxy },
});

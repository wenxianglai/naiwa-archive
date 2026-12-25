import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 页面请求自己网址下的 /api/v1，由 Vite 转给后端。所以浏览器只和一个网址打交道，登录的 Cookie 才有用
const proxy = { '/api/v1': 'http://127.0.0.1:8000' };

export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', port: 5173, proxy },
  preview: { host: '127.0.0.1', port: 5173, proxy },
});

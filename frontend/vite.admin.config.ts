import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 打包后台。做好的页面放在 backend/admin/dist/，由后台自己的服务打开，见 docs/ADMIN.md
export default defineConfig({
  root: 'admin',
  base: './', // 后台有时在 / 下面，有时在 /admin/ 下面
  publicDir: false, // public/ 里是网站的图片
  plugins: [react()],
  build: {
    outDir: '../../backend/admin/dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        entryFileNames: 'assets/admin-[hash].js',
        assetFileNames: 'assets/admin-[name]-[hash][extname]',
      },
    },
    assetsInlineLimit: 0, // 后台的安全规则不让用写在代码里的图片（data:）
  },
});

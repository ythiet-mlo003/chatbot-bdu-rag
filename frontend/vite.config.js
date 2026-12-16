/**
 * Tệp: frontend/vite.config.js
 * Mục đích: Cấu hình Vite dev server và chuyển tiếp (proxy) API /api & /health về FastAPI cổng 8000.
 */
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});

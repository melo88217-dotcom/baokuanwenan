import { defineConfig } from 'vite';

export default defineConfig({
  server: {
    host: process.env.FRONTEND_HOST || '127.0.0.1',
    port: Number(process.env.FRONTEND_PORT || 3101),
    strictPort: true,
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_URL || `http://localhost:${process.env.BACKEND_PORT || 8101}`,
        changeOrigin: true
      }
    }
  }
});

import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const { API_PROXY_TARGET } = loadEnv(mode, import.meta.dirname, 'API_PROXY_');

  return {
    plugins: [react()],
    server: {
      // Vite uses this as the HMR WebSocket ping interval. Keep the WSL forwarding path active.
      ws: { timeout: 5_000 },
      // Bind mount from the host may not deliver file events into the container.
      watch: { usePolling: true, interval: 1_000 },
      proxy: {
        '/api': {
          target: API_PROXY_TARGET || 'http://127.0.0.1:8031',
          // FastAPI сравнивает Origin со схемой и Host запроса.
          changeOrigin: false,
        },
      },
    },
  };
});

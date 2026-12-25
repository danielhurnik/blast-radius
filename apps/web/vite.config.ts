/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig(({ mode }) => ({
  root: import.meta.dirname,
  cacheDir: '../../node_modules/.vite/apps/web',
  plugins: [react(), tailwindcss()],
  // `BLAST_DEV=1 npm start` lets the API accept requests from this port.
  server: {
    host: '127.0.0.1',
    port: 5175,
    strictPort: true,
    proxy: { '/api': { target: `http://127.0.0.1:${process.env.BLAST_API_PORT ?? 8787}`, changeOrigin: false } },
  },
  build: { outDir: mode === 'replay' ? '../../.local/replay' : 'dist', emptyOutDir: true, reportCompressedSize: false, assetsInlineLimit: 0 },
  test: {
    name: 'web',
    environment: 'happy-dom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['./src/test-setup.ts'],
    css: false,
  },
}));

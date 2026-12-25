import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  root: import.meta.dirname,
  cacheDir: '../../node_modules/.vite/libs/ui',
  plugins: [react()],
  test: { name: 'ui', environment: 'happy-dom', include: ['src/**/*.test.{ts,tsx}'], css: false },
});

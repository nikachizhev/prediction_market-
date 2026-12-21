import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

const backend = 'http://127.0.0.1:8000';

export default defineConfig({
  // The built app is served by Django under /app/.
  base: '/app/',
  plugins: [react()],
  server: {
    proxy: {
      '/api': backend,
      '/media': backend,
    },
  },
  test: {
    environment: 'node',
    coverage: {
      provider: 'v8',
      // Keep modules that no test imports in the denominator.
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.ts', 'src/**/*.d.ts'],
      reportsDirectory: '../reports/miniapp',
      reporter: ['text-summary', 'html', 'json-summary', 'cobertura'],
    },
    include: ['src/**/*.test.ts'],
  },
});

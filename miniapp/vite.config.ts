import { defineConfig } from 'vitest/config';
import { createInstrumenter } from 'istanbul-lib-instrument';
import react from '@vitejs/plugin-react';

const backend = 'http://127.0.0.1:8000';

export default defineConfig(({ mode }) => ({
  // The built app is served by Django under /app/.
  base: '/app/',
  plugins: [react(), mode === 'browser-coverage' && {
    name: 'browser-coverage',
    enforce: 'post',
    transform(code, id) {
      if (!/[/]src[/].+\.tsx?$/.test(id) || id.includes('/node_modules/')) return;
      const instrumenter = createInstrumenter({ esModules: true, produceSourceMap: true });
      const input = this.getCombinedSourcemap();
      const output = instrumenter.instrumentSync(code, id, {
        ...input, version: String(input.version),
        sourcesContent: input.sourcesContent?.map(source => source ?? ''),
      });
      return { code: output, map: JSON.stringify(instrumenter.lastSourceMap()) };
    },
  }],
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
      reporter: ['text-summary', 'html', 'json', 'json-summary', 'cobertura'],
    },
    include: ['src/**/*.test.ts'],
  },
}));

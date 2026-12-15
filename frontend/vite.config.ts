import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig(({ mode }) => {
  const isPages = mode === 'pages';
  return {
    base: isPages ? './' : '/',
    define: {
      __STATIC_DEMO__: JSON.stringify(isPages),
    },
    plugins: [react(), tailwindcss()],
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            three: ['three'],
          },
        },
      },
      chunkSizeWarningLimit: 700,
    },
    server: {
      port: 5174,
      proxy: {
        '/api': 'http://127.0.0.1:8764',
        '/ws': {
          target: 'ws://127.0.0.1:8764',
          ws: true,
        },
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/testSetup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      coverage: {
        provider: 'v8',
        reporter: ['text', 'html'],
        include: ['src/**/*.{ts,tsx}'],
        exclude: ['src/main.tsx', 'src/testSetup.ts', 'src/**/*.test.{ts,tsx}'],
        thresholds: {
          lines: 80,
          functions: 80,
          statements: 80,
        },
      },
    },
  };
});

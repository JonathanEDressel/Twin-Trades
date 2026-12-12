/// <reference types="vitest/config" />
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const here = path.dirname(fileURLToPath(import.meta.url));
const mobile = path.resolve(here, '../frontend');

// Code shared with the mobile app: plain TypeScript only (types and pure helpers).
// ESLint (no-restricted-imports) keeps everything else out of the @shared alias.
const SHARED = [
  path.join(mobile, 'models'),
  path.join(mobile, 'services/api/errors.ts'),
  path.join(mobile, 'services/api/timestamps.ts'),
];

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Compile every file, the shared mobile ones included, with this app's tsconfig. Otherwise
  // Vite reads frontend/tsconfig.json, which extends expo/tsconfig.base and so needs the
  // mobile app's node_modules (not installed in the admin CI job or a plain admin checkout).
  tsconfig: path.resolve(here, 'tsconfig.app.json'),
  // Only VITE_* variables reach the bundle, and only VITE_API_URL and VITE_APP_ENV
  // are read (src/config.ts). Nothing secret belongs in either.
  envPrefix: 'VITE_',
  resolve: {
    alias: {
      '@shared': mobile,
      '@': path.resolve(here, 'src'),
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    fs: { strict: true, allow: [here, ...SHARED] },
  },
  preview: { port: 4173, strictPort: true },
  build: {
    // Never publish source maps (scripts/check-dist.mjs fails the build if one appears).
    sourcemap: false,
    // No inline scripts: the CSP is script-src 'self'.
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    target: 'es2022',
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
  },
});

import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { mockApi } from './mock/plugin.ts';

// Strict CSP (style-src 'self', script-src 'self'): all CSS is emitted as
// external files, and no inline module-preload polyfill is injected.
export default defineConfig({
  plugins: [svelte(), mockApi()], // mockApi is inert unless MOCK_API=1
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    target: 'es2022',
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0, // never inline assets as data: URIs into JS/CSS
    cssCodeSplit: true,
  },
  server: {
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
});

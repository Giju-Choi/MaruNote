import { defineConfig } from 'vite';

export default defineConfig({
  base: './',
  server: {
    port: 5173,
    host: '127.0.0.1',
  },
  preview: {
    port: 4173,
    host: '127.0.0.1',
  },
  build: {
    target: 'es2022',
    outDir: 'dist',
    assetsDir: 'assets',
    sourcemap: false,
    chunkSizeWarningLimit: 1400,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('pdfjs-dist')) {
            return 'pdfjs';
          }
          if (id.includes('pdf-lib')) {
            return 'pdflib';
          }
          if (id.includes('docx') || id.includes('fflate')) {
            return 'docx-vendor';
          }
          if (id.includes('marked') || id.includes('dompurify')) {
            return 'markdown-vendor';
          }
          return undefined;
        },
      },
    },
  },
});

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const target = process.env.TICKSTATE_API_TARGET || 'http://127.0.0.1:8000';
const proxy = {
  '/api/': { target, rewrite: (path) => path.slice(4) },
  '/docs': target,
  '/openapi.json': target,
  '^/(auth/|score(?:$|\\?)|usage(?:$|\\?)|metrics(?:$|\\?)|ready(?:$|\\?)|health(?:$|\\?))': target,
};

export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
});

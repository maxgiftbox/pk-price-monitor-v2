import { defineConfig } from 'vitest/config'; import react from '@vitejs/plugin-react';
// Libraries go in their own files, which keep their names until the libraries
// change, so after a deploy browsers re-download only the app code.
const REACT_PACKAGES = /node_modules\/(react|react-dom|react-router|react-router-dom|scheduler|@tanstack\/react-query|@tanstack\/query-core)\//;
const CHART_PACKAGES = /node_modules\/(recharts|d3-[^/]+|victory-[^/]+)\//;
const vendorChunk = (id: string) => REACT_PACKAGES.test(id) ? 'react' : CHART_PACKAGES.test(id) ? 'charts' : undefined;
export default defineConfig({plugins:[react()],build:{rollupOptions:{output:{manualChunks:vendorChunk}}},server:{proxy:{'/api':'http://localhost:8000'}},test:{environment:'jsdom',setupFiles:'./src/tests/setup.ts'}});

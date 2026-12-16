import { createHash } from 'node:crypto';
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { defineConfig, transformWithEsbuild } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Writes sw.js after the build: src/offline/worker.ts with the exact list of
 * files that this build needs to start without a connection.
 */
function serviceWorker() {
  let outDir = '';
  return {
    name: 'stitch-service-worker',
    apply: 'build',
    configResolved(config) { outDir = path.resolve(config.root, config.build.outDir); },
    async closeBundle() {
      const all = readdirSync(outDir, { recursive: true, withFileTypes: true })
        .filter(entry => entry.isFile())
        .map(entry => path.relative(outDir, path.join(entry.parentPath, entry.name)).split(path.sep).join('/'))
        .filter(name => name !== 'sw.js')
        .sort();
      const extras = all.filter(name => name.startsWith('backgrounds/'));
      const font = name => name.replace(/-[\w-]{8}\.woff2?$/, '');
      const modern = new Set(all.filter(name => name.endsWith('.woff2')).map(font));
      const files = {};
      for (const name of all) {
        // Every browser with service workers reads woff2, so the older copies of the same fonts are not needed.
        // Scanning ends in the stash, which needs a connection, so a device does not have to keep the barcode reader.
        if (extras.includes(name) || name.endsWith('.wasm') || (name.endsWith('.woff') && modern.has(font(name)))) continue;
        files[`/${name}`] = createHash('sha256').update(readFileSync(path.join(outDir, name))).digest('hex');
      }
      const source = readFileSync(path.resolve('src/offline/worker.ts'), 'utf8');
      const version = createHash('sha256').update(JSON.stringify(files) + source).digest('hex').slice(0, 16);
      const shell = { version, files, extras: extras.map(name => `/${name}`) };
      const { code } = await transformWithEsbuild(source, 'worker.ts', { format: 'iife', target: 'es2022' });
      writeFileSync(path.join(outDir, 'sw.js'), `const SHELL = ${JSON.stringify(shell, null, 1)};\n${code}`);
    },
  };
}

export default defineConfig({
  plugins: [react(), serviceWorker()],
  server: {
    host: '0.0.0.0',
    proxy: {
      '/api': process.env.STITCH_API_PROXY || 'http://127.0.0.1:8000',
    },
  },
});

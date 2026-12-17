import { createHash } from 'node:crypto';
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { defineConfig, transformWithEsbuild } from 'vite';
import react from '@vitejs/plugin-react';
import { identityText } from './identity.mjs';

const json = name => JSON.parse(readFileSync(path.resolve(name), 'utf8'));
const IDENTITY = identityText({
  file: readFileSync(path.resolve('../../VERSION'), 'utf8'),   // in the Dockerfile this leads to /VERSION
  packaged: json('package.json').version,
  locked: json('package-lock.json').packages[''].version,
  told: process.env.PRODUCT_VERSION,
  source: process.env.SOURCE_REVISION ?? 'unknown',
});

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

/**
 * Copies the license files of every package that ends up in this build to the folder
 * STITCH_NOTICES, with a list. Dockerfile sets it; an ordinary build does not need them.
 */
function notices(target) {
  const packages = new Map();
  const add = id => {
    const found = /^(.*[\\/]node_modules[\\/](?:@[^\\/]+[\\/])?[^\\/]+)[\\/]/.exec(id.replace(/^\0/, ''));
    if (found && existsSync(path.join(found[1], 'package.json'))) {
      const { name, version, license } = JSON.parse(readFileSync(path.join(found[1], 'package.json'), 'utf8'));
      packages.set(`${name}-${version}`, { name, version, license, folder: found[1] });
    }
  };
  return {
    name: 'stitch-notices',
    apply: 'build',
    generateBundle() {
      for (const id of this.getModuleIds()) add(id);
      add(path.resolve('node_modules/vite/package.json'));   // a few lines of its own are in every build
    },
    closeBundle() {
      const list = [...packages].sort(([a], [b]) => (a < b ? -1 : 1)).map(([key, { folder, ...about }]) => {
        const files = readdirSync(folder).filter(name => /^(un)?(licen[cs]e|copying|copyright|notice)/i.test(name));
        const into = key.replace('/', '-').replace('@', '');
        for (const name of files) {
          mkdirSync(path.join(target, into), { recursive: true });
          cpSync(path.join(folder, name), path.join(target, into, name));
        }
        return { ...about, notices: files.map(name => `${into}/${name}`) };
      });
      writeFileSync(path.join(target, 'npm.json'), JSON.stringify(list, null, 1));
    },
  };
}

/** The same words for the server as for the app. Dockerfile puts them beside the backend. */
function identityFile(file) {
  return { name: 'stitch-identity', apply: 'build', closeBundle() { writeFileSync(file, IDENTITY); } };
}

export default defineConfig({
  define: { __STITCH_IDENTITY__: JSON.stringify(IDENTITY) },
  plugins: [
    react(), serviceWorker(), process.env.STITCH_NOTICES && notices(process.env.STITCH_NOTICES),
    process.env.STITCH_IDENTITY && identityFile(process.env.STITCH_IDENTITY),
  ],
  server: {
    host: '0.0.0.0',
    proxy: {
      '/api': process.env.STITCH_API_PROXY || 'http://127.0.0.1:8000',
    },
  },
});

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { readBrandArt } from './art.ts';

const file = name => readFileSync(new URL(`../assets/brand/${name}`, import.meta.url), 'utf8');

test("the owner's files give the shapes the app draws", () => {
  const icon = readBrandArt(file('stitch-studio-icon.svg'));
  const logo = readBrandArt(file('stitch-studio-logo.svg'));
  assert.equal(icon.viewBox, '24 80 600 600');
  assert.equal(logo.viewBox, '80 80 2040 595');
  assert.deepEqual(icon.shapes.map(shape => [shape.part, shape.fill, shape.fillRule]), [['hook', '#47654b', 'evenodd'], ['yarn', '#924d5f', 'evenodd']]);
  assert.deepEqual(logo.shapes.map(shape => shape.part), ['hook', 'yarn', 'wordmark']);
  assert.equal(logo.shapes[2].fill, '#2f3329');
  // Only outlines are kept: no ids, titles or styles that would repeat wherever the brand appears.
  for (const shape of [...icon.shapes, ...logo.shapes]) assert.deepEqual(Object.keys(shape), ['part', 'fill', 'fillRule', 'd']);
});

test('anything but plain outlines is refused', () => {
  const art = path => `<svg viewBox="0 0 10 10">${path}</svg>`;
  assert.equal(readBrandArt(art('<path class="logo-hook" fill="#000000" d="M0,0L1,1Z"/>')).shapes.length, 1);
  for (const bad of [
    '', '<path class="logo-hat" fill="#000000" d="M0,0Z"/>', '<path class="logo-hook" fill="url(#x)" d="M0,0Z"/>',
    '<path class="logo-hook" fill="#000000" d="M0,0Z&quot;/><script"/>', '<path class="logo-hook" fill="#000000" fill-rule="x" d="M0,0Z"/>',
    '<path class="logo-hook" fill="#000000" d="M0,0Z"/><path class="logo-hook" fill="#000000" d="M1,1Z"/>',
  ]) assert.throws(() => readBrandArt(art(bad)), /brand artwork/, bad);
  assert.throws(() => readBrandArt('<svg><path class="logo-hook" fill="#000000" d="M0,0Z"/></svg>'), /viewBox/);
});

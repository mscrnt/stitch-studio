import assert from 'node:assert/strict';
import test from 'node:test';
import { identityText } from './identity.mjs';

const COMMIT = 'a'.repeat(40);
const good = { file: '0.1.0-dev.1\n', packaged: '0.1.0-dev.1', locked: '0.1.0-dev.1', told: '0.1.0-dev.1', source: 'unknown' };
const identity = change => JSON.parse(identityText({ ...good, ...change }));

test('only a full commit counts as a commit', () => {
  assert.deepEqual(identity({ source: COMMIT }), { version: '0.1.0-dev.1', revision: COMMIT, source: 'commit' });
  for (const source of ['modified', 'unknown']) assert.deepEqual(identity({ source }), { version: '0.1.0-dev.1', revision: null, source });
  for (const source of ['', undefined, 'abc1234', COMMIT.toUpperCase(), `${COMMIT}\n`, `${COMMIT}-dirty`, 'main', 'commit']) {
    assert.throws(() => identity({ source }), /SOURCE_REVISION/, String(source));
  }
});

test('a build that disagrees with itself fails', () => {
  assert.throws(() => identity({ packaged: '1.0.0' }), /package\.json says 1\.0\.0/);
  assert.throws(() => identity({ locked: '1.0.0' }), /package-lock\.json says 1\.0\.0/);
  assert.throws(() => identity({ told: '0.1.0' }), /PRODUCT_VERSION says 0\.1\.0/);
  assert.equal(identity({ told: undefined }).version, '0.1.0-dev.1', 'outside of Docker nobody is told');
});

test('what is no version', () => {
  for (const file of ['', '\n', '0.1\n', 'v0.1.0\n', '0.1.0-dev\n', '0.1.0-dev.0\n', '01.1.0\n', '0.1.0+abc\n', '0.1.0\n\n', ' 0.1.0\n', '0.1.0-final.1\n']) {
    assert.throws(() => identity({ file, packaged: file.trim(), locked: file.trim(), told: file.trim() }), /not a version/, file);
  }
  assert.equal(identity({ file: '1.20.3\n', packaged: '1.20.3', locked: '1.20.3', told: '1.20.3' }).version, '1.20.3');
});

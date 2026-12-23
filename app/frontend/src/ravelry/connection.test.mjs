// A member's own Ravelry account (ST-152): what the words that come back from Ravelry and from the server turn into.
import assert from 'node:assert/strict';
import test from 'node:test';
import { outcomeGood, outcomeKey, problemOf, replacesClient } from './connection.ts';

test('every word the callback sends has its own message, and nothing else is shown', () => {
  const sent = ['connected', 'cancelled', 'expired', 'other_session', 'setup_changed', 'failed', 'unavailable'];
  const keys = sent.map(outcomeKey);
  assert.ok(keys.every(Boolean));
  assert.equal(new Set(keys).size, sent.length);
  for (const unknown of ['', 'Connected', 'connected ', 'toString', '__proto__', 'constructor', 'code=abc', '<script>'])
    assert.equal(outcomeKey(unknown), '', unknown);
  assert.deepEqual(sent.filter(outcomeGood), ['connected']);
});

test('a failed step is told in our words, never in the words the server or Ravelry sent', () => {
  const failure = (code, detail = {}) => Object.assign(new Error('Upstream words that must not show'), { code, detail });
  const key = code => problemOf(failure(code)).key;
  assert.equal(key('ravelry_needs_browser'), 'ravelryNeedsBrowser');
  assert.equal(key('ravelry_reconnect'), 'ravelryReconnectNeeded');
  assert.equal(key('ravelry_origin_needs_https'), 'ravelryOriginNeedsHttps');
  assert.equal(key('ravelry_storage_failed'), 'ravelrySecretStorageFailed');
  assert.equal(key('preview_read_only'), 'ravelryPreviewReadOnly');
  for (const other of [failure('something_new'), failure('toString'), new Error('offline'), null, undefined, 'text'])
    assert.deepEqual(problemOf(other), { key: 'ravelryUnavailable', wait: 0 });
  assert.deepEqual(problemOf(failure('ravelry_rate_limited')), { key: 'ravelryWait', wait: 0 });
  assert.deepEqual(problemOf(failure('ravelry_rate_limited', { retry_after: 90 })), { key: 'ravelryWait', wait: 90 });
  assert.deepEqual(problemOf(failure('ravelry_rate_limited', { retry_after: 'soon' })), { key: 'ravelryWait', wait: 0 });
});

test('only a change that may replace the client asks the operator first', () => {
  const saved = { version: 3, client_id: 'invented-client', secret_set: true, secret_readable: true, origin: 'https://stitch.example.com',
    callback: 'https://stitch.example.com/api/integrations/ravelry/callback', suggested_origin: '', ready: true, connected_members: 2 };
  assert.equal(replacesClient(saved, 'invented-client', '', 'https://stitch.example.com'), false);
  assert.equal(replacesClient(saved, ' invented-client ', '', 'https://Stitch.example.com/'), false);
  assert.equal(replacesClient(saved, 'another-client', '', 'https://stitch.example.com'), true);
  assert.equal(replacesClient(saved, 'invented-client', 'typed again', 'https://stitch.example.com'), true);
  assert.equal(replacesClient(saved, 'invented-client', '', 'https://other.example.com'), true);
  assert.equal(replacesClient(saved, 'invented-client', '', ''), true);
});

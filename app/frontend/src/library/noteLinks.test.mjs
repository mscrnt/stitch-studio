import assert from 'node:assert/strict';
import test from 'node:test';
import { noteLinks, noteParts, safeHref } from './noteLinks.ts';
import { MAX_NOTES } from './noteText.ts';

const joined = text => noteParts(text).map(part => part.text).join('');
const links = text => noteParts(text).filter(part => part.href).map(part => part.text);

test('the notes come back exactly as written, whatever is in them', () => {
  const samples = [
    '', ' ', '\n\n', 'Errata: round 7 is 12 sc.', 'See https://example.com/stitch.', 'Tab\there\r\nand CRLF\r\n',
    'Two: https://a.example/x and http://b.example:8080/y?z=1#f, done!', '(https://example.com/a_(b)) and [https://x.example]',
    '<a href="https://evil.example">x</a> javascript:alert(1) data:text/html,<b>x</b> /relative www.example.com',
    'Ünïcödé 🧶 https://例え.テスト/パス 日本語', 'https://', 'http://:80', 'https://user:pw@example.com/', 'xhttps://glued.example',
    `Long ${'a'.repeat(MAX_NOTES)} https://end.example`,
  ];
  for (const sample of samples) assert.equal(joined(sample), sample, JSON.stringify(sample.slice(0, 40)));
});

test('a plainly written web address is a link, and the sentence around it keeps its punctuation', () => {
  assert.deepEqual(noteParts('See https://example.com/stitch. Then knit.'), [
    { text: 'See ' }, { text: 'https://example.com/stitch', href: 'https://example.com/stitch' }, { text: '. Then knit.' }]);
  assert.deepEqual(links('Two: https://a.example/x and http://b.example:8080/y?z=1#f, done!'),
    ['https://a.example/x', 'http://b.example:8080/y?z=1#f']);
  assert.deepEqual(links('Is it https://example.com/faq?'), ['https://example.com/faq']);
  assert.deepEqual(links('Ends with https://example.com/a...'), ['https://example.com/a']);
  // Brackets: the address keeps the ones it opened, the sentence keeps the rest.
  assert.deepEqual(links('(see https://example.com/a_(b))'), ['https://example.com/a_(b)']);
  assert.deepEqual(links('[https://x.example/path]'), ['https://x.example/path']);
  assert.deepEqual(links('HTTPS://EXAMPLE.COM/Path'), ['HTTPS://EXAMPLE.COM/Path']);
  assert.equal(noteParts('HTTPS://EXAMPLE.COM/Path')[0].href, 'https://example.com/Path');
  // A line break ends an address; the next line is words again.
  assert.deepEqual(noteParts('https://a.example\nround 7'), [{ text: 'https://a.example', href: 'https://a.example/' }, { text: '\nround 7' }]);
  // A host in another script opens at its own address.
  assert.equal(noteParts('https://例え.テスト/パス')[0].href, 'https://xn--r8jz45g.xn--zckzah/%E3%83%91%E3%82%B9');
});

test('anything but an explicit http or https address stays plain words', () => {
  for (const inert of [
    'javascript:alert(1)', 'JaVaScRiPt:alert(document.cookie)', 'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)', 'file:///etc/passwd', 'ftp://example.com/x', 'mailto:someone@example.com', '/relative/path',
    '../up', '//example.com/protocol-relative', 'www.example.com', 'example.com', '[text](javascript:alert(1))',
    '<a href="javascript:alert(1)">click</a>', '<img src=x onerror=alert(1)>', 'https://', 'http://:80',
    'https://user:pw@example.com/', 'https://@example.com', 'xhttps://glued.example', 'myhttp://example.com',
  ]) {
    assert.deepEqual(noteParts(inert).filter(part => part.href), [], inert);
    assert.equal(joined(inert), inert);
  }
});

test('HTML around an address is never taken into the link, and an address hidden in a script is only that address', () => {
  assert.deepEqual(links('<a href="https://example.com/x">here</a>'), ['https://example.com/x']);
  assert.deepEqual(links("<a href='https://example.com/y'>"), ['https://example.com/y']);
  assert.deepEqual(links('`https://example.com/z`'), ['https://example.com/z']);
  for (const part of noteParts('<a href="https://example.com/x" onclick="alert(1)">here</a> javascript:void(0)')) {
    if (part.href) assert.match(part.href, /^https:\/\/example\.com\/x$/);
  }
});

test('only http and https addresses with a host and no sign-in in them can be opened', () => {
  assert.equal(safeHref('https://example.com'), 'https://example.com/');
  assert.equal(safeHref('http://example.com:8080/a?b#c'), 'http://example.com:8080/a?b#c');
  for (const bad of ['javascript:alert(1)', 'data:,x', 'https://u:p@example.com', 'https://u@example.com', 'not a url', '', 'file:///x'])
    assert.equal(safeHref(bad), null, bad);
});

test('the list of links has each address once, in the order it was first written', () => {
  assert.deepEqual(noteLinks('A https://a.example then https://b.example and https://a.example again'), [
    { text: 'https://a.example', href: 'https://a.example/' }, { text: 'https://b.example', href: 'https://b.example/' }]);
  assert.deepEqual(noteLinks('no links here, javascript:alert(1)'), []);
});

test('an address followed by brackets up to the size limit is still read once, and the text stays exact', () => {
  // ST-161 review: a note may be one address and tens of thousands of closing brackets; trimming them stays linear.
  const closers = `https://a.example/${')'.repeat(MAX_NOTES - 20)}`;
  const parts = noteParts(closers);
  assert.deepEqual(parts.map(part => part.href ?? null), ['https://a.example/', null]);
  assert.equal(parts[0].text, 'https://a.example/');
  assert.equal(joined(closers), closers);
  // Balanced brackets in a long address stay in it, and only the unopened one after it is the sentence's.
  const balanced = `See https://a.example/${'(x)'.repeat(20000)}).`;
  const kept = noteParts(balanced);
  assert.equal(kept[1].text, `https://a.example/${'(x)'.repeat(20000)}`);
  assert.equal(kept[2].text, ').');
  assert.equal(joined(balanced), balanced);
  const mixed = `(see https://a.example/w/[a](b){c}) ]]]`;
  assert.deepEqual(links(mixed), ['https://a.example/w/[a](b){c}']);
  assert.equal(joined(mixed), mixed);
});

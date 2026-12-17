// The accounts of the browser suites: the first administrator through the setup page, and members the way
// a household gets them, with a temporary password from the administrator that the person then replaces.
const assert = require('node:assert/strict');
const { createHmac } = require('node:crypto');
const { request } = require('playwright');

async function setUp(page, who) {
  await page.locator('#setup-username').fill(who.username);
  const fields = page.locator('.login-page input[type=password]');
  await fields.nth(0).fill(who.password);
  await fields.nth(1).fill(who.password);
}

const token = async context => {
  const cookie = (await (context.storageState())).cookies.find(item => item.name === 'knitting_csrf');
  return cookie ? { 'X-CSRF-Token': decodeURIComponent(cookie.value) } : {};
};

/** `page` is signed in as an administrator. The new member ends up with the password in `who` and is not signed in anywhere. */
async function addMember(page, base, who) {
  const made = await page.request.post(`${base}/api/admin/users`, { headers: await token(page.context()), data: { username: who.username } });
  assert.equal(made.status(), 200, await made.text());
  const { temporary_password } = await made.json();
  const own = await request.newContext({ baseURL: base });
  try {
    const entered = await own.post('/api/auth/login', { data: { username: who.username, password: temporary_password } });
    assert.equal(entered.status(), 200, await entered.text());
    const changed = await own.put('/api/auth/change-password', { headers: await token(own), data: { old_password: temporary_password, new_password: who.password } });
    assert.equal(changed.status(), 200, await changed.text());
    await own.post('/api/auth/logout', { headers: await token(own), data: {} });
  } finally { await own.dispose(); }
}

/** What an authenticator app shows (RFC 6238). */
function code(secret, ahead = 0) {
  const bits = [...secret.replace(/=+$/, '')].map(letter => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(letter).toString(2).padStart(5, '0')).join('');
  const key = Buffer.from(bits.match(/.{8}/g).map(byte => parseInt(byte, 2)));
  const time = Buffer.alloc(8);
  time.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + ahead));
  const mac = createHmac('sha1', key).update(time).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

module.exports = { setUp, addMember, token, code };

import assert from 'node:assert/strict';
import { test } from 'node:test';
import { passwordProblem } from './password.ts';

// The same cases as test_one_rule_for_every_new_password in app/backend/tests/household_scenarios.py.
const CASES = {
  password_too_short: ['', 'elevenchars', 'é'.repeat(11), '🧶'.repeat(11)],
  password_too_long: ['a'.repeat(73), '🧶'.repeat(19), 'é'.repeat(37)],
  password_invalid: ['twelve\nletters', 'twelve\0letters', 'twelve letters \ud800'],
  null: ['a'.repeat(12), 'a'.repeat(72), '🧶'.repeat(18), 'käse und wolle 12'],
};

for (const [expected, passwords] of Object.entries(CASES)) {
  test(`new passwords: ${expected}`, () => {
    for (const password of passwords) assert.equal(String(passwordProblem(password)), expected, JSON.stringify(password));
  });
}

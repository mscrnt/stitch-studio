import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  PATTERN_COLLECTIONS, WORKSHOP_ENTRY, WORKSHOP_VIEWS, patternOrigin, primarySection, resolveNavigation, workshopEntry, workshopSection,
} from './navigationModel.ts';

// Every section of the Workshop that a person may hide, as preferences.ts lists them.
const HIDEABLE = ['projects', 'recipes', 'community', 'inventory', 'shared', 'timeline', 'stats', 'help'];

test('My Workshop opens the patterns, and skips a section the person hid', () => {
  assert.equal(workshopEntry([]), 'recipes');
  assert.equal(workshopEntry(), 'recipes');
  assert.equal(workshopEntry(['community', 'shared']), 'recipes');
  assert.equal(workshopEntry(['recipes']), 'projects');
  assert.equal(workshopEntry(['recipes', 'projects']), 'inventory');
  // The button itself can never be hidden, so the last choice is one that nobody can hide.
  assert.equal(workshopEntry(HIDEABLE), 'calculators');
  // Patterns need the server, the projects are kept on this device: offline the button opens what works.
  assert.equal(workshopEntry([], { online: false }), 'projects');
  assert.equal(workshopEntry(['projects'], { online: false }), 'calculators');
  assert.equal(workshopEntry([], { online: true }), 'recipes');
  // Whatever it answers is a real place in the Workshop.
  for (const hidden of [[], ['recipes'], ['recipes', 'projects'], HIDEABLE]) {
    for (const online of [true, false]) {
      assert.ok(WORKSHOP_VIEWS.includes(workshopEntry(hidden, { online })), `${hidden.join()} ${online}`);
    }
  }
});

test('only the Workshop button asks for a section: every saved place still means itself', () => {
  assert.equal(resolveNavigation(WORKSHOP_ENTRY, [], { online: true }), 'recipes');
  assert.equal(resolveNavigation(WORKSHOP_ENTRY, ['recipes'], { online: true }), 'projects');
  // A start page of Projects opens Projects, also for somebody whose patterns are there to open.
  for (const page of ['resume', 'home', 'settings', 'account', ...HIDEABLE]) {
    assert.equal(resolveNavigation(page, [], { online: true }), page);
    assert.equal(resolveNavigation(page, ['recipes'], { online: false }), page);
  }
  // It is a request, not a place: it is no view, so it is never saved or restored as one.
  assert.ok(!WORKSHOP_VIEWS.includes(WORKSHOP_ENTRY));
  assert.equal(primarySection(WORKSHOP_ENTRY), WORKSHOP_ENTRY);
  // And it is no start page either, which would need a migration of the saved choice.
  const preferences = readFileSync(new URL('./preferences.ts', import.meta.url), 'utf8');
  assert.doesNotMatch(preferences, /'workshop'/);
  assert.match(preferences, /export const HIDEABLE = \['projects', 'recipes'/);
});

test('closing a pattern returns to the collection it was opened from', () => {
  for (const collection of PATTERN_COLLECTIONS) assert.equal(patternOrigin(collection), collection);
  assert.equal(workshopSection(patternOrigin('community')), 'recipes');
  // Anywhere else, and nowhere at all, leads back to one's own patterns as before.
  for (const view of ['projects', 'home', 'timeline', '', null, undefined]) assert.equal(patternOrigin(view), 'recipes');
});

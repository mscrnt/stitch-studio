import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  LIBRARY_ENTRY, LIBRARY_VIEWS, PATTERN_COLLECTIONS, STUDIO_ENTRY, STUDIO_VIEWS, WORKSHOP_VIEWS,
  libraryEntry, patternOrigin, placeOf, primarySection, resolveNavigation, startView, studioEntry, workshopSection,
} from './navigationModel.ts';

// Every section that a person may hide, as preferences.ts lists them.
const HIDEABLE = ['projects', 'recipes', 'community', 'inventory', 'shared', 'timeline', 'stats', 'help'];

test('ST-159: every Workshop view is in exactly one of My Library and My Studio', () => {
  for (const view of WORKSHOP_VIEWS) {
    const places = [LIBRARY_VIEWS.includes(view), STUDIO_VIEWS.includes(view)].filter(Boolean);
    assert.equal(places.length, 1, view);
  }
  for (const view of PATTERN_COLLECTIONS) assert.equal(primarySection(view), 'library');
  for (const view of ['projects', 'inventory', 'shopping', 'yarnDatabase', 'calculators']) assert.equal(primarySection(view), 'studio');
  for (const view of ['home', 'timeline']) assert.equal(primarySection(view), 'home');
  // ST-164: what is shared with one is in My Library now, and the old place opens it there.
  assert.equal(primarySection('shared'), 'library');
  assert.equal(placeOf('shared'), 'sharedPatterns');
  assert.equal(primarySection('settings'), 'account');
  // The stash keeps its shopping list and yarn database.
  assert.equal(workshopSection('shopping'), 'inventory');
  assert.equal(workshopSection('yarnDatabase'), 'inventory');
});

test('My Library opens the patterns, and never sends somebody to My Studio', () => {
  assert.equal(libraryEntry(), 'recipes');
  assert.equal(libraryEntry(['projects', 'inventory']), 'recipes');
  assert.equal(libraryEntry(['recipes']), 'sharedPatterns');
  assert.equal(libraryEntry(HIDEABLE), 'sharedPatterns');
  // Offline it still opens the patterns, where the app says they need a connection.
  assert.equal(resolveNavigation(LIBRARY_ENTRY, [], { online: false }), 'recipes');
  for (const hidden of [[], ['recipes'], HIDEABLE]) assert.ok(LIBRARY_VIEWS.includes(libraryEntry(hidden)));
});

test('My Studio opens Projects, and skips a section the person hid', () => {
  assert.equal(studioEntry(), 'projects');
  assert.equal(studioEntry(['recipes', 'community']), 'projects');
  assert.equal(studioEntry(['projects']), 'inventory');
  assert.equal(studioEntry(['projects', 'inventory']), 'calculators');
  assert.equal(studioEntry(HIDEABLE), 'calculators');
  // The stash needs the server, the projects are kept on this device: offline the button opens what works.
  assert.equal(studioEntry([], { online: false }), 'projects');
  assert.equal(studioEntry(['projects'], { online: false }), 'calculators');
  for (const hidden of [[], ['projects'], ['projects', 'inventory'], HIDEABLE]) {
    for (const online of [true, false]) assert.ok(STUDIO_VIEWS.includes(studioEntry(hidden, { online })), `${hidden.join()} ${online}`);
  }
});

test('only the two buttons ask for a section: every saved place still means itself', () => {
  assert.equal(resolveNavigation(LIBRARY_ENTRY, [], { online: true }), 'recipes');
  assert.equal(resolveNavigation(STUDIO_ENTRY, [], { online: true }), 'projects');
  assert.equal(resolveNavigation(STUDIO_ENTRY, ['projects'], { online: true }), 'inventory');
  // A start page of Projects opens Projects, and one of the patterns opens the patterns.
  for (const page of ['resume', 'home', 'settings', 'account', ...HIDEABLE, ...WORKSHOP_VIEWS]) {
    assert.equal(resolveNavigation(page, [], { online: true }), placeOf(page));
    assert.equal(resolveNavigation(page, ['recipes', 'projects'], { online: false }), placeOf(page));
  }
  // They are requests, not places: no view, so never saved or restored as one.
  for (const entry of [LIBRARY_ENTRY, STUDIO_ENTRY]) {
    assert.ok(!WORKSHOP_VIEWS.includes(entry));
    assert.equal(primarySection(entry), entry);
  }
  // And no start page either: the start page 'library' (ST-164, migration v44) is its own word, resolved by startView.
  const preferences = readFileSync(new URL('./preferences.ts', import.meta.url), 'utf8');
  for (const word of ['workshop', LIBRARY_ENTRY, STUDIO_ENTRY]) assert.doesNotMatch(preferences, new RegExp(`'${word}'`));
  assert.match(preferences, /export const START_PAGES = \['library', 'resume', 'home', \.\.\.HIDEABLE\]/);
  assert.match(preferences, /export const HIDEABLE = \['projects', 'recipes'/);
});

test('closing a pattern returns to the collection it was opened from', () => {
  for (const collection of PATTERN_COLLECTIONS) assert.equal(patternOrigin(collection), collection);
  assert.equal(workshopSection(patternOrigin('community')), 'recipes');
  // Anywhere else, and nowhere at all, leads back to one's own patterns as before.
  for (const view of ['projects', 'home', 'timeline', '', null, undefined]) assert.equal(patternOrigin(view), 'recipes');
});

test('ST-164: a start page opens its place, and My Library opens what the person did not hide', () => {
  assert.equal(startView('library'), 'recipes');
  assert.equal(startView('library', ['recipes']), 'sharedPatterns');
  assert.equal(startView('library', HIDEABLE), 'sharedPatterns');
  assert.equal(startView('shared'), 'sharedPatterns');
  for (const page of ['home', 'timeline', 'projects', 'recipes', 'inventory', 'community', 'stats', 'help']) assert.equal(startView(page), page);
  // Every start page lands on a real place, never on one of the two button requests.
  for (const page of ['library', 'home', ...HIDEABLE]) assert.ok(![LIBRARY_ENTRY, STUDIO_ENTRY].includes(startView(page, HIDEABLE)), page);
});

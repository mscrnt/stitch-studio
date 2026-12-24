/**
 * ST-159: the patterns are in My Library, and the projects, the stash and the tools in My Studio. Both buttons are found
 * by their data-nav, so a step in any language finds them, on a phone (bottom bar) as on a wide screen (sidebar).
 * Within the place, the page's own heading chooses (ST-165 for My Library, ST-171 for My Studio), on every screen.
 */
const COLLECTIONS = { recipes: 'mine', sharedPatterns: 'shared', community: 'community' };

/** Opens My Library or My Studio as its own button does, and waits for its bar. */
async function openPlace(page, where) {
  await page.locator(`[data-nav=${where}]:visible`).first().click();
  await page.locator(`[data-workshop=${where}]`).waitFor();
}

/** Opens one view: a collection of patterns, or Projects, the stash or the tools. */
async function place(page, view) {
  if (view in COLLECTIONS) {
    await openPlace(page, 'library');
    // ST-165: the page's heading chooses the collection, on every screen.
    await page.locator('[data-pattern-select]').selectOption(view);
    return;
  }
  await openPlace(page, 'studio');
  // ST-171: as My Library's, a My Studio page's heading chooses its section, on every screen.
  await page.locator('[data-workshop-select]').selectOption(view);
}

module.exports = { openPlace, place };

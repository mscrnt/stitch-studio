/**
 * ST-159: the patterns are in My Library, and the projects, the stash and the tools in My Studio. Both buttons are found
 * by their data-nav, so a step in any language finds them, on a phone (bottom bar) as on a wide screen (sidebar).
 * A phone chooses within the place from a labelled select, a wide screen from buttons.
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
    const select = page.locator('[data-pattern-select]');
    if (await select.isVisible()) await select.selectOption(view);
    else await page.locator(`[data-pattern-tab=${COLLECTIONS[view]}]`).click();
    return;
  }
  await openPlace(page, 'studio');
  const select = page.locator('[data-workshop-select]');
  if (await select.isVisible()) await select.selectOption(view);
  else await page.locator(`[data-workshop-section=${view}]`).click();
}

module.exports = { openPlace, place };

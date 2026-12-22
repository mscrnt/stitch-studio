// ST-157. A pattern from the library opens to its own pages, and everything that writes one waits in Edit: the cover,
// the pencil, the crochet tools, the native conversion and the editable copy. These two helpers take the new route, so
// that the cases which test the writing of a pattern go on testing it. ST-159: the versions, source extraction, chart
// drafts and Delete are in the editor's own menu, so a case reaches them through editPattern first.

/** Opens the menu of the pattern on the screen so that `what` in it can be seen, and returns `what`. */
async function openReadingMenu(page, what) {
  const menu = page.locator('[data-viewer-action-menu]').first();
  if (await menu.getAttribute('open') === null) await menu.locator('> summary').click();
  // ST-159: sharing, export and Community wait in a group of their own inside the menu.
  const group = menu.locator('[data-read-share-group]', { has: page.locator(what) });
  if (await group.count() && await group.getAttribute('open') === null) await group.locator('> summary').click();
  return menu.locator(what).first();
}

/** Opens the menu of the pattern on the screen and presses `what` in it. */
async function readingMenu(page, what) {
  await (await openReadingMenu(page, what)).click();
}

/** Into Edit, where the whole pattern can be changed. Does nothing when it is already open there. */
async function editPattern(page) {
  const authoring = page.locator('.viewer-topbar:not(.viewer-topbar--read), .mobile-nav--recipe');
  if (await authoring.count()) return;
  await readingMenu(page, '[data-edit-mode]');
  // On a phone the desktop bar is there but hidden, and the pattern's own bar below is the one to see.
  await authoring.filter({ visible: true }).first().waitFor();
}

/**
 * ST-159: presses one of the editor's tools (versions, extraction, chart drafts): in its More actions on a wide screen,
 * or among the actions of the phone's editor bar, where the row is found by its `icon`.
 */
async function editorAction(page, what, icon) {
  await editPattern(page);
  if (await page.locator('[data-viewer-action-menu]').first().isVisible()) return readingMenu(page, what);
  await page.locator('.mobile-nav--recipe .mobile-nav-item-main').last().click();
  await page.locator(`.mobile-panel--actions.mobile-panel--open .mobile-action-row:has(svg.lucide-${icon})`).click();
}

module.exports = { openReadingMenu, readingMenu, editPattern, editorAction };

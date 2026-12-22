// ST-157. A pattern from the library opens to its own pages, and everything that writes one waits in Edit: the cover,
// the pencil, the crochet tools, the native conversion and the editable copy. These two helpers take the new route, so
// that the cases which test the writing of a pattern go on testing it.

/** Opens the reading menu of the pattern on the screen and presses `what` in it. */
async function readingMenu(page, what) {
  const menu = page.locator('[data-viewer-action-menu]').first();
  if (await menu.getAttribute('open') === null) await menu.locator('> summary').click();
  await menu.locator(what).first().click();
}

/** Into Edit, where the whole pattern can be changed. Does nothing when it is already open there. */
async function editPattern(page) {
  const authoring = page.locator('.viewer-topbar:not(.viewer-topbar--read), .mobile-nav--recipe');
  if (await authoring.count()) return;
  await readingMenu(page, '[data-edit-mode]');
  // On a phone the desktop bar is there but hidden, and the pattern's own bar below is the one to see.
  await authoring.filter({ visible: true }).first().waitFor();
}

module.exports = { readingMenu, editPattern };

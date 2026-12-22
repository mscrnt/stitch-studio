/**
 * The project workbench as a person reaches its extras (ST-156). On a phone a project opens to its pattern; the
 * counters, steps, progress and materials appear when the project already uses them or when they are chosen in
 * "Customize tools", and the notes open beside the pattern from their own button.
 */
const assert = require('node:assert/strict');

/** Turns the named tools on or off in "Customize tools", as a person does; the choice is kept on this device. */
async function chooseTools(page, choice) {
  if (!await page.locator('[data-tools-open]').isVisible()) await page.locator('.workbench-more').click();
  await page.locator('[data-tools-open]').click();
  const box = page.locator('.tools-dialog');
  await box.waitFor();
  assert((await box.locator('[data-tools-kept]').innerText()).trim(), 'what hiding does, and where the choice is kept');
  for (const [tool, on] of Object.entries(choice)) await box.locator(`[data-tool="${tool}"] input`).setChecked(on);
  await box.locator('[data-tools-done]').click();
  await box.waitFor({ state: 'detached' });
}

/** The project notes: beside the pattern on a phone, after their button; in the side panel on a wide screen. */
async function openNotes(page) {
  const toggle = page.locator('[data-notes-toggle]');
  if (await toggle.isVisible() && await toggle.getAttribute('aria-pressed') !== 'true') await toggle.click();
  const notes = page.locator('.notes-panel').first();
  await notes.waitFor();
  return notes;
}

module.exports = { chooseTools, openNotes };

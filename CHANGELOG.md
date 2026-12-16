# Changelog

## Unreleased

### Added

- Scan EAN and UPC barcodes with the camera, a photo or by typing the number. The app
  looks in the stash first, and scanning never changes the stock. Pictures are read on the device.
- Links to shop pages. On request the app reads a page and suggests the details and a picture;
  you review them before saving. The shop's price is kept apart from what you paid.
- Pictures in the stash.
- Household stash for yarn lots, hooks, tools and supplies, with exact amounts, units, dye
  lots, places, prices with currency, and a history in which every change can be undone.
- Materials per project: hold yarn without using it, record use, give back leftovers, and
  compare what the pattern needs with what is there.
- Shopping list for the household. Only a recorded receipt changes the stash.
- Suggestions for similar yarn, with the reasons and the missing label data.
- Calculators for size from a swatch, another gauge, even increases and decreases, yarn
  needed and hook sizes.
- CSV downloads of the stash, a project's materials and the shopping list.
- Offline use: keep chosen projects on a device, start the app and work without a
  connection, and send the changes later without counting anything twice.
- The app can be installed from browsers that support it, and updates only when you agree.
- The save status tells apart what is on the server, only on this device, or not stored.
- Signing out asks before it discards unsent changes, removes your own data from the
  browser in every window, and tells you if the browser could not do that yet.
- Projects: several independent ones from the same pattern, each with its own
  counters, notes, status and place in the pattern. New Projects page and workbench,
  and Home continues the project you worked on last.
- Each project keeps a hashed copy of the pattern as it was when the project started.
- Counter changes are recorded once each, with undo and redo, even when a request
  is repeated. Conflicting notes or places are shown instead of overwritten.
- Recorded database upgrades with a recovery copy in `/data/backups`. A start that
  fails leaves the database exactly as it was.
- Type checking for new frontend code.
- Foundation imported from Knitting Library (MIT) at commit
  `86eb5ee58ceaee98a5e48274c916bf1bead776bb`, with a verifiable import manifest.
- Stitch Studio name, ivory, sage and rose theme, and English crochet wording.
- Container health check that tests the database.
- Tests that every API route outside a short public list requires signing in, and
  tests for privacy defaults and recovery after a restart, plus an end-to-end
  browser test of the container.

### Changed

- Taking more from the stash than there is, or than is free, is refused. It used to stop at
  zero while the history recorded the full amount.
- Finishing or deleting a project releases the material it holds.
- Yarn, colours and stash entries that are in use or have a history cannot be deleted.
- Statistics add amounts per unit and prices per currency, instead of mixing them.
- Missing app files answer "not found" instead of the app's page, and personal data
  is marked so that browsers do not cache it.
- Starting a project no longer deducts stock or asks for yarn. Requests to the old
  start address that include stock are refused.
- Counts and notes that were kept per pattern move to the matching project.
- A pattern cannot be deleted while it has projects.
- Home shows your own projects. Only administrators can list everyone's.
- Only administrators can export all data.
- The container runs as a non-root user with a read-only file system. The server
  is the main process, so it shuts down cleanly and promptly.
- Logs are stored under `/data/logs`.
- AI features need the `STITCH_AI_ENABLED` switch and are otherwise not served.

### Removed

- Automatic checks for upstream releases on GitHub, and their notices.

### Fixed

- The old yarn import from a link works again and shows its picture. The server now connects only
  to the address it has checked, and a deliberately broken page can no longer stop it.
- The calculator for even decreases gave instructions that did not add up.
- PDFs that use Helvetica, Times or Courier without embedding them no longer show
  blank pages. Symbol and ZapfDingbats remain unsupported.
- Session tokens in old-style file links no longer reach the access log or the
  in-app log viewer, including when the parameter name is URL-encoded.
- The closed tools panel no longer casts a shadow or takes keyboard focus.

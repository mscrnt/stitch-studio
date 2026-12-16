# Changelog

## Unreleased

### Added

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

- PDFs that use Helvetica, Times or Courier without embedding them no longer show
  blank pages. Symbol and ZapfDingbats remain unsupported.
- Session tokens in old-style file links no longer reach the access log or the
  in-app log viewer, including when the parameter name is URL-encoded.
- The closed tools panel no longer casts a shadow or takes keyboard focus.

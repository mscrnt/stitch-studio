# Changelog

## Unreleased

### Added

- Foundation imported from Knitting Library (MIT) at commit
  `86eb5ee58ceaee98a5e48274c916bf1bead776bb`, with a verifiable import manifest.
- Stitch Studio name, ivory, sage and rose theme, and English crochet wording.
- Container health check that tests the database.
- Tests that every API route outside a short public list requires signing in, and
  tests for privacy defaults and recovery after a restart, plus an end-to-end
  browser test of the container.

### Changed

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

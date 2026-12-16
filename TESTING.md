# Testing conventions

Every ticket reports exact commands, exit codes, concise results, fixtures and
limitations. Tests run against disposable storage and original/licensed fixtures;
never use the owner's private patterns, `.env` or `.secrets` as test data.

Foundation suites (verified through ST-001 review 2):

- Backend from `app/backend`: `python -m unittest discover -s tests`.
- Frontend from `app/frontend`: `npm ci --legacy-peer-deps`, `npm run test:viewer`,
  `npm run validate:locales`, `npm run build`.
- Browser scripts: `npm run test:viewer:browser` and
  `npm run test:navigation:browser`, with documented prerequisites.

Review-1 evidence: 76 inherited plus 7 new backend tests passed; Codex independently
reran all 83 in a network-disabled/read-only container using read-only source and
disposable tmpfs. The 21 pure viewer tests independently passed. Claude's build,
locale/browser/Compose smoke and mutation-check outputs were inspected, as were
desktop/mobile screenshots. One encoded token-name logging regression failed
Codex's focused check and was returned for correction; these baseline passes do
not mean the release is approved. The correction results below supersede it.

Review 2: Codex independently reran **85** backend tests successfully, including
the two new encoded-credential/emitted-log regressions. Query-token authentication
still works; log copies are redacted. All 67 backend files in the rebuilt image
match the reviewed source, and the rebuilt smoke's image ID matches exactly.
Frontend source did not change, so its passing suites were not redundantly rerun.
ST-001 implementation is approved for its finalization commit; later P0 release
gates (offline, independent projects, inventory, backups and deployment) remain.

Preserve these useful suites. Add pytest/Vitest for new modules when needed;
do not migrate existing tests just for tool uniformity. Use Playwright for real
desktop/mobile flows. Never convert a failed test into a skip without reporting
the reason and release impact. No runtime network calls are required for core
test fixtures; dependency installation may require network.

ST-001 needs a real authenticated upload/read/project/counter/restart smoke flow
and browser screenshots. Subsequent tickets add two projects from one pattern,
revision pinning, idempotent retry/undo/redo, offline restart/reconnect, stock
transactions, authorization denial, invalid imports and consistent restore.
Milestone regression includes AI unavailable, async cancellation/MCP authorization
when implemented, container startup/health/shutdown, Unraid volume persistence,
upgrade migrations and a full restore into a fresh disposable deployment.

Security verification is defensive and confined to our disposable app. Audit the
resolved dependency locks/container and third-party notices. Report known
advisories and actual triage; an audit command alone is not a security guarantee.

`scripts/check_package.py` tests the image as a package: contents and notices, start
and refusals, stopping, updates from older versions, recovery from a backup, and the rules
behind a proxy. It takes the container options from `templates/stitch-studio.xml`; the browser
suites of `scripts/smoke_compose.py` take them from `docker-compose.yml`. README has the commands.

Starter patterns: `tests/test_starters.py` counts the stitches of each instruction with its own arithmetic and
compares them with the text. A new or changed starter needs a new version and its own count there. Whether a pattern
can really be made is known only after somebody made it; until then its `tested` stays `false`.
Privacy of personal patterns: `tests/community_scenarios.py` asks every route that takes a pattern, page session or
job id, from the app's own list, as another member and as an administrator. A new route is included by itself.
Removing a label is checked with one that is on household patterns, copies and waiting imports of several people.

Codex independently inspects actual diffs/untracked files and evidence. Keep
review checks read-only against implementation files; ask Claude for checks that
create build outputs, caches or fixtures. Durable detailed outputs belong in
`.agent-handoff/artifacts/<ticket>/`; concise maintained results belong in the
ticket/checkpoint. No committed multi-megabyte logs or generated dependencies.

Release labels are Implemented, Experimental, Unsupported, or Unverified, tied
to evidence. Simulated does not mean Human Verified; physical testing records are
required for that label.

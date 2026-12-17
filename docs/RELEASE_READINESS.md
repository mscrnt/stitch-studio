# Release readiness

Candidate `stitch-studio:st009a-rc1` (`sha256:9937f27f9c7d…`), built on 2026-12-16 from commit `753d0cd` and the changes of ST-009A.
All suites, the backend tests, the package checks and the walk below passed on exactly this image.

| | State |
|---|---|
| Christmas scope (P0) | **Not complete.** What the [table below](#christmas-scope-p0-what-is-built) lists is built, and was tested in containers on one computer. [ST-009B](#still-to-be-built-before-the-release) is still to come |
| On real devices, on Unraid, through Cloudflare | **Not done** |
| Owner walkthrough | **Pending**: [OWNER_WALKTHROUGH.md](OWNER_WALKTHROUGH.md) covers what is built now |
| Owner's final acceptance | **Pending**, and only possible after ST-009B |
| Published, pushed or deployed | No |
| Passing the image on to others | **Not cleared**, see [below](#passing-the-image-on) |

This page is an inventory of evidence. It is not an accessibility certificate, a legal opinion or a promise that nothing
is wrong.

## How to read the evidence

| Word | Means |
|---|---|
| Suite | `scripts/smoke_compose.py --suite NAME`: the finished image in a fresh container, used through desktop Chromium, also at phone size |
| Package | `scripts/check_package.py`: start, stop, refusals, updates, restore, proxy rules |
| Backend | 134 Python tests, run inside this image |
| Walk | The steps of the walkthrough, done by a program in two browsers with the words on the screen |

Nobody has used a real phone, Safari, Firefox, a screen reader or an installed Home Screen app. A "phone" in a suite is
Chromium at 390 or 320 pixels, its camera is a film, and websites, shops and the tunnel are pretend ones.

## Christmas scope (P0): what is built

| Requirement | Ticket | Evidence | Remaining limit |
|---|---|---|---|
| Foundation, branding | ST-001, ST-008 | [UPSTREAM_REVIEW.md](UPSTREAM_REVIEW.md), import manifest | |
| Responsive interface, light and dark, six languages, keyboard, 44-pixel targets, contrast | ST-008 | Suite `access`, viewer and navigation browser tests | Measured by a program. Translations not read by native speakers |
| Pattern library: PDF, pictures, text, Markdown, search, labels, favorites, duplicates, history | ST-005 | Suite `library`, walk | The text of a scan has to be typed, unless the optional AI is set up |
| Originals kept apart from edits | ST-005 | Suite `library`, walk (byte for byte) | Files from before ST-005 are recorded as they were found |
| Several projects per pattern, pinned to a version | ST-002 | Suites `everyday`, `offline` | |
| Parts, working time, reminders in the app, progress photos, each only for the project's owner | ST-009A | Suite `progress` (upgraded from the candidate before, two people, backup and restore), backend, walk | The timer is in one browser; another device sees only what was saved. A sleeping phone was imitated by moving clocks. New photos need a connection |
| Workbench: counters, undo and redo, notes, exact place | ST-002, ST-003 | Suites `everyday`, `offline`, walk | The rest of the workbench is ST-009B |
| Offline use and reconnect without counting twice | ST-003 | Suite `offline`, walk | Only projects that were kept. Needs `https` on a phone. Not tried as an installed app |
| Ended sign-in and forced new password keep open work, on every page | ST-008, ST-009, ST-009A | Suite `offline`, parts `recovery` and `viewer`; walk | Unsaved text on a pattern page lives in that page. Closing or reloading it loses the text, and the notice says so |
| Yarn and tools, holding and using, shopping list, calculators | ST-004 | Suite `stock`, walk | Needs a connection |
| Accounts, roles, private projects, password rules | ST-006 | Suite `household`, backend | Two roles. Everybody can edit household patterns |
| Backups by hand and on a schedule, download, check, restore into empty storage | ST-006 | Suites `household` and `community`, package, walk | Not encrypted. On the same disk until somebody copies them |
| One container without root, health, shutdown, upgrades that happen completely or not at all | ST-007 | Package | linux/amd64 on Docker Desktop |
| Unraid template and guide | ST-007 | Package uses the template's own options | **Not installed on Unraid** |

## Owner additions

| Request | Ticket | Evidence | Remaining limit |
|---|---|---|---|
| Phone barcode scanning, finding what is in the stash | ST-004A | Suite `scan`, walk (typed number) | **No real camera or label.** A barcode alone says nothing about the product |
| Links to shops such as Michaels and Amazon | ST-004A | Suite `scan`; four and three real products on 2026-12-15 | Michaels refuses programs, and Amazon states no product data: there the link is kept and the form is filled in by hand |
| Patterns from other websites | ST-005 | Suite `library` with a pretend website | Public pages only. How well the text is recognised depends on the page |
| Exports: original, text, Markdown, PDF, JSON, ZIP, stock as CSV | ST-004, ST-005 | Suites `library` and `stock`, walk | An export cannot be imported again |
| Password recovery and user management without mail | ST-006 | Suite `household`, walk | |
| Community patterns to add to one's own library | ST-008A | Suite `community`, backend, walk | **Nobody has made the six starters from their texts.** English with US terms. Copies cannot be shared |
| Use on an iPhone from the Home Screen | ST-003, ST-009 | Chromium at phone size only | **Not tried on an iPhone** |
| The existing Cloudflare tunnel | ST-007 | Package, with a pretend tunnel | **No route was made.** Address and server are still open, see below |
| Commit messages without co-author lines | ST-009 | Proposal, checked by Codex | **Not done yet.** History is unchanged. It follows the last commit of the source, as a step of its own |

## Still to be built before the release

`PROJECT_SPEC.md` sections 6 and 7 ask for these too. They belong to the Christmas scope, nobody has dropped them, and
they are not in this candidate:

| Ticket | What | State |
|---|---|---|
| ST-009B | The current row or step shown large and highlighted, bookmarks, full screen inside a project, looking up US and UK stitch abbreviations, counting with the keyboard or a paired remote, keeping the screen on, the shopping list on Home, choosing what the menu shows | Queued, not started |

After that come a new candidate, the tests that they touch, an updated walkthrough, and then the owner's final acceptance.

## Later, on purpose

| Ticket | What |
|---|---|
| ST-101 to ST-104 | Pattern checking, optional AI, MCP server, Ravelry |
| ST-105 | Forgotten password by email (SMTP). Until then an administrator helps |
| ST-106 | A separate iPhone app that asks for the server's address |
| ST-107 | Sharing finished work and following people |
| ST-108 | Private barcode reference for yarn. Its list is in no file, image or test of this release |
| ST-109 | Counting by voice and instructions read aloud, as an option |
| ST-201 to ST-203 | Pattern editor, translating a pattern between US and UK terms, charts from pictures, artwork |
| ST-301 to ST-303 | 3D viewing, conversion and simulation: experimental |

## Known findings

- **Known vulnerabilities:** the scan of the image's packages in ST-008 found 20 entries. Each was assessed then, and none is known to be
  reachable by a visitor. That is a judgement from reading the code; nobody tried an attack. The packages have not changed since, also not in ST-009A.
  **This is not a clean scan**, and entries published later are not in it. Scan again before every update.
- The other limits are in the [README](../README.md#current-limitations).

### Passing the image on

Using the image at home asks for nothing more. Before anybody else gets it, these have to be settled:

- six third-party sources have no license notice of their own;
- 345 source files that are listed are not in the source archive;
- Alpine's build tools and what they need are not in it either.

The archive (`corresponding-source.tar`, SHA-256 `625f791b71c617ee941080d87803ff7b9a790e3bfcf67e360f2e69d04944f99f`) is kept outside the repository.

## Open before it is the household's

| Who | What |
|---|---|
| Codex | Review ST-009A |
| Claude, then Codex | Build and review ST-009B |
| Owner | Walk through what is there now, and say what is wrong. Final acceptance comes after ST-009B |
| Owner | Name the public address (`PUBLIC_HOSTNAME`), the server's address and port (`UNRAID_ADDRESS:PORT`), how `cloudflared` runs there, and whether a Cloudflare Access policy protects it. The sender's address for **Trusted proxies** is then [read from the log](DEPLOYMENT.md#4-an-https-address-through-the-cloudflare-tunnel) |
| Owner | Try the iPhone, the camera and offline use at the `https` address |
| Claude, then Codex | Clean up the commit messages, as the owner asked, after the last commit of the source and before the first push |
| Owner | Decide about installing and about the first push |

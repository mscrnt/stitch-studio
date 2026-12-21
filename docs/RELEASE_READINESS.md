# Release readiness

**Latest local correction:** `stitch-studio:st130-import-barcode-rc4`, runtime
source `708be14`, adds background import help with personal AI/OCR choices,
barcode lookup in both yarn-entry screens and optional catalog photo copying.
Stock, native and AI-controls browser suites pass on this image, including
upgrade/recreation/restore where applicable. Focused desktop, phone and tablet
journeys and affected backend/frontend checks also pass. This is targeted
verification, not a new run of the entire release matrix. The local schema-32
data was backed up before upgrading to 33; all 149 earlier tables stayed unchanged.
Operator configuration, the volume and localhost port were preserved.

Owner usability acceptance, physical-device checks, admin user-view preview and
the remaining release/deployment gates are still ahead. No release tag or image
publication was made. The notes below describe earlier correction rounds.

**Owner walkthrough follow-up:** the earlier local candidate is under renewed
review. The owner found unclear import guidance, hidden AI setup, a restrictive
CSV upload, awkward deletion and an unexplained pattern toolbar. Corrections,
the CSV template and a personal start-page choice are implemented in the new
local build. The actual CSV, native editing, deletion and sign-in journeys have
been checked, along with the affected browser suites. Earlier passing automation
did not establish usability acceptance; the corrected experience still needs
the owner's review.

The correction image is `stitch-studio:st128-owner-ux-rc7`, source `435ec8f`.
Native review and the real-PDF journey use this image. Community uses rc6,
catalog uses rc5 and AI controls use rc2, with unchanged relevant code verified
against this source. These are targeted correction checks; the earlier 28-suite
release run below was not repeated in full on this image. This local build has
no Git release tag or publication.

**Release target: 0.1.0.** The native import journey and English wording pass
are implemented locally. Admins can change AI availability, server timezone,
mail, connection defaults, spending limits and network options in the app.
Docker ports, volumes and process settings remain part of installing the server.

The final offline-storage fix comes from `cc832a8`, following the operator and
chart fixes in `8924a2b`. Verification is recorded under
`ST-123-OPERATOR-SETTINGS`, `ST-124-RELEASE-VERIFICATION` and
`ST-125-FINAL-CANDIDATE` in the local review folder. Each record identifies the
image used; unchanged checks retain their earlier evidence. The final packaging
build records its own source and image identity. Its
identity, package and source checks are separate from these implementation runs.

| Area | Current state |
|---|---|
| Native written/chart import, editing and source comparison | Implemented; joined manual and optional-assistance browser journeys checked |
| Friendly English and readable settings | Implemented; frontend and six-locale checks pass |
| Live admin configuration | Backend and browser save/reload/restore checks pass |
| Upgrade, stop, move/restore and proxy package checks | All six package parts pass on the implementation candidate |
| Dependencies and corresponding source | Fresh image scan has no findings; retained source archives match the image inventory |
| Broader browser regression | All 28 maintained suites completed across the recorded implementation candidates, including offline work, mail, upgrade and restore |
| Real devices and home server | Owner walkthrough still needed |
| Acceptance, release tag, publication and production installation | Pending |

Imported wording stays available for comparison and editing. As-written steps
keep their source wording with unchecked stitch counts. Optional AI provides
suggestions, and OCR needs an installed language pack. Supported web pages need
to contain the actual instructions; a listing alone cannot supply a pattern.

The [finish list](RELEASE_CHECKLIST.md) and [owner walkthrough](OWNER_WALKTHROUGH.md)
cover the remaining phone, tablet, camera, wake-lock, remote-input and home-server
checks. A Chromium phone-size check does not establish Safari or real-device
behavior. 3D, a packaged iPhone app and Ravelry integration remain deferred.

## Historical candidate evidence

Everything below describes earlier candidates and implementation slices. Its
image identities, counts, limits and earlier permissions do not describe or
authorize publishing the current candidate.

Candidate `stitch-studio:st009a-rc1` (`sha256:9937f27f9c7d…`), built on 2026-12-16 from the app files of commit
`622524b`, before that commit existed. All suites, the backend tests, the package checks and the walk below passed on exactly this image.

**It is an interim version.** The owner decided to publish the sources and an image before everything is built. In this candidate, and in every image with database version 7 or
older, **everybody with an account shares the pattern library, the stock and the shopping list**, so real data does not belong in them. The sources have changed since: each person has
their own ([ST-009C](#since-that-candidate)). An image that GitHub builds is not this candidate: it has its own packages and its own checks, which are in its release. The vulnerability
scan below is not about it.

| | State |
|---|---|
| Christmas scope (P0) | **Not complete.** What the [table below](#christmas-scope-p0-what-is-built) lists is built, and was tested in containers on one computer. [More](#still-to-be-built-before-the-release) is still to come |
| On real devices, on Unraid, through a real proxy | **Not done** |
| Owner walkthrough | **Pending**: [OWNER_WALKTHROUGH.md](OWNER_WALKTHROUGH.md) covers what is built now |
| Owner's final acceptance | **Pending**, and only possible after everything [below](#still-to-be-built-before-the-release) |
| Published | The owner has authorized it. What is published is in the [releases](https://github.com/mscrnt/stitch-studio/releases) |
| Installed at home | Authorized, and done by nobody before this page was written |
| Passing the image on to others | The known gaps are closed, see [below](#passing-the-image-on). Each image is checked again before it is published |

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
Chromium at 390 or 320 pixels, its camera is a film, and websites, shops and the proxy are pretend ones.

## Since that candidate

Image plan/library 11 adds source-built legend operations and normalized
proposal8 origin labels. Literal working quantities and supported foundation,
each-stitch and repeat forms come from the source; the model cannot supply
operands for the symbols operation. App-built candidates remain explicitly
reviewable when AI adds no wording, with a source-origin label and an honest
unreviewed notice. Explicit model uncertainty keeps the original. Whole-pattern
quality, real making and final release acceptance remain open.

Image plan/library 10 adds positioned text from selected PDF crops and
source-owned row labels and printed totals, using normalized proposal version
7. CropBox/rotation fixtures check alignment against the rendered source.
Working quantities are checked independently of labels/totals, and an explicit
each-stitch destination cannot become each-chain. Strict validation and review
still apply; the latest real-pattern trial remains a partial, unapproved
conversion. Earlier request contracts and approved native documents stay valid.

Native profile 12 adds explicit crochet multiplicity at a starting chain and
in each stitch. Tool plan/library 8 and image plan/library 9 use that parser;
JSON proposals are version 6. Earlier native profiles and consented tool plans
stay supported. This closes two representation gaps and does not establish
whole-pattern quality, source review or physical-making acceptance.

Optional source-image context now has a crop picker, exact-image consent and
existing usage accounting. Additive schema 31 holds only temporary image bodies;
completion, expiry, restart and backup copies remove them. Image requests use a
focused instruction-reading plan rather than metadata/role classification.
Fixture checks cover source ownership, provider image formats, exact request
bytes, native review and backup exclusion. Whole-pattern quality and the final
frozen release candidate remain open.

New source jobs use layout profile 2, preserving visual label/value rows beside
narrow photo-caption columns. Earlier extraction/OCR profiles remain supported
unchanged. Invented source fixtures and the retained Gecko PDF establish the
grouping improvement, with exact original words, lines and tool order. This is
source preparation, not whole-pattern acceptance; Gecko's symbols, techniques,
graphics and uncertain layouts still need native conversion and review.

Native profile 11 and plan/library 6 (JSON proposal 5) distinguish list/glossary
roles and explicit marked phase headings while preserving known row arithmetic.
A new local Qwen4 trial of the selected BHooked tutorial produced six exact
working passages with forward/return and bind-off phases, separate supplies and
glossary, and no unread text. This remains an unapproved private trial. Tunisian
counts are explicitly unchecked; the source pictures were not fetched and no
physical-making or general common-pattern acceptance follows from this result.


Native profile 10 keeps source-bound cropped PDF schematics beside native work.
The exact PNGs, captions, source hashes and displayed-page crop coordinates are
inside the approved document and portable copy; private review notes are not
passed on. A schematic decision requires a retained image and cannot dismiss
unread text, OCR or reading-order problems. These are supporting illustrations,
not interpreted stitch charts or a claim of whole-pattern acceptance. Existing
profiles and saved file bytes are unchanged; no database upgrade is needed.


Native profile 9 adds explicitly reviewed section labels separated from wrapped
prose. Optional plan/library 5 and JSON proposal 4 offer the same exact-source
choice. A genuine new part may restart row numbering; instructions and known
count errors remain checked. An isolated owner-PDF check confirms the merged
cuff heading was the cause of one false overlap. This remains local import
development, not whole-pattern or final release acceptance.

Native profile 8 adds explicitly reviewed reference notes beside work, with
source comparison, preserved wording and separate working navigation. Optional
AI proposals offer the same placement. Reference-only drafts cannot be approved,
and free rewrites cannot introduce numeric values absent from their own source.
Older profiles remain supported. This improves import review; it does not
establish whole-pattern or final release acceptance.

Website preparation now preserves HTML/bold section and pass labels, keeping
instructions in headings as work and joining bare row labels to their body.
An optional section chooser focuses an import without losing its full original;
custom edits are protected by a confirmation and source scopes use code-point
offsets. Existing approved/native content is unchanged. The BHooked example's
forward/return labels are retained, while its Tunisian arithmetic and full
common-pattern acceptance remain open.

Profile `community-en/7` adds explicitly chosen native as-written work for
measurement conditions, shaping and unsupported techniques, including clauses
inside a structured row. Source wording, size alternatives and conditions stay
exact; affected stitch counts are visibly unchecked. Source-bound plan/library 3
and JSON proposal 2 can suggest the choice, with titles/credits/measurement cells
refused as work and prior review choices preserved. Earlier parser/request
contracts remain supported. This establishes a reviewable representation, not
whole-pattern correctness or completion of the owner example matrix.
Version-2 files explicitly refuse older readers rather than silently dropping
work. Additive schema 30 retains their format metadata; old file bytes stay
version 1. The prior reader was independently checked against both new formats
and reports them as unsupported.

Ordered PNG/JPEG/WebP pictures now enter the same native-review workflow through
an immutable reading copy (schema 29). Original bytes, earlier revision files and
project pins stay unchanged. The exact `stitch-studio:st102-pictures-rc2` image
(`sha256:987b8f9908f7b0a628ac76a9edcc94e69398336a0dde5f93807958eb0a956173`)
passes the maintained extraction browser: v28→v29 upgrade (145 unchanged tables,
18 unchanged files), real two-picture OCR/native work, source comparison at
320 px, recreate and managed restore. The restored library explains a missing
language pack. This found and fixed native-import text inheriting a dark document
canvas in a light theme. Source/builder/output hashes match (299/332/65 files).
Focused backend checks cover review/approval, cancellation before extraction,
old projects, source-inclusive exports, plain versus native sharing, copying,
revocation, cross-owner source refusal, Community adoption and source deletion.
The existing native/reading/backup batch and the 40-test affected regression batch
were reused where unchanged; the earlier migration assertion was updated only
for the new additive table and passes. Typecheck, locale and library checks pass.
The image package check verifies 825 source/notice files, package inventory and
no installed OCR language weights. Publication tools pass 20 tests with GNU
tools on Linux; release tools pass 34. The CI preparation statement downloads
the pinned English test pack explicitly into disposable storage and passes the
real-engine checks. No GitHub workflow has been run or published by this work.
Common-pattern semantics and real-device acceptance remain open.

Optional local OCR for image-only PDFs is implemented and checked on invented
scans. The operator installs a pinned language pack explicitly; new PDF imports
can then bring recognised text into native review, with the original unchanged.
All OCR pages remain uncertain. The read-only status screen works with provider
assistance disabled. `test_ocr` includes a real engine run with separately
prepared data; the latest 55-test extraction/conversion/transfer/privacy/CLI/
backup batch passes, with earlier 79-test native/AI regression evidence reused.
The extraction browser passes an upgrade from the English-copy candidate,
operator/member separation, real language choice, source numbers and warnings,
mobile layout, recreate and restore. Stored results survive without model packs,
and backups leave the packs out. Sparse-text-layer scans and
varied degraded-scan quality are still gaps; this is not full ST-102 acceptance.
The additional runtime packages' notices and corresponding sources are collected
and checked against the OCR image inventory: 1,061 source files in two archives,
172 recipes, no missing or mismatched files. The collector preserves Leptonica's
full notice and uses a checksum-specific 700 MB limit for Alpine's Tesseract
training-data source; the ordinary 300 MB and overall limits remain. Publication
checks now also pass on a Linux/GNU fixture (20 run). The
final candidate must include these notices. See [OCR.md](OCR.md).


ST-113's initial English screen and Help pass is implemented locally. It updates
281 translated messages and 88 legacy English API fallbacks; keys and interpolation
placeholders are preserved, and source pattern text, model instructions, permission
statements and precise irreversible-action disclosures are unchanged. Typecheck,
six-language validation, 115 project tests, 24 library tests and identity checks
pass. The exact `stitch-studio:st113-english-rc2` image
(`sha256:8a1634e2904137c55f72e083ad6f4085e21395bdbf79c8be83e87b3b3b3bf9d3`)
passes import, crafting and social browser suites with recreate and managed
restore. These are local development checks; the final new import/OCR screens
still receive a copy review. [VOICE_AND_TONE.md](VOICE_AND_TONE.md) records the voice.
No new permanent test is warranted for wording alone: existing locale contracts,
frontend checks and the affected interactions verify it.


ST-101D2 adds native chart reading inside pinned projects: size, drawn row/cell
and repeat-turn places, chart working steps/bookmarks, exact source comparison
and hash-checked offline files. IndexedDB 4→5 keeps earlier queued work and timers;
older copies missing chart files ask for a download. Focused browser evidence
includes the actual D1→D2 upgrade, offline reload, recreate and managed restore.
This remains local development work, absent from the interim published candidate.

ST-101D3 adds explicit chart selection for shares, remixes and reviewed Community
submissions. Received charts use the native chart reader. Source-file confirmation,
private-note removal, independent copies and immutable published versions are
included. The focused 22→23 upgrade, native sharing/copying, six-language browser,
offline reopen, recreate and managed restore checks pass on the local candidate.
Native-first automatic import remains ST-101E; these chart features alone do not
claim common-pattern import coverage or physical pattern testing.

| What | Ticket | Evidence | Remaining limit |
|---|---|---|---|
| Patterns, labels, yarn, stash, tools, shopping list, photos, imports and statistics belong to one person, also for administrators. Nothing is shared except Community | ST-009C | Backend `test_privacy`: every route that takes the id of something, asked by two other people with real and invented ids; the database refuses the same. Suite `privacy`: three people on every page, after a change of accounts and in six languages. What the app shows administrators of the server's log and of a damaged backup names no pattern, file or search: `test_stitch_foundation`, `test_backups` | Whoever has the data folder or a backup can read everything. Two people cannot have a common stash yet (ST-107) |
| Old records without a known owner are kept and hidden until the operator names one | ST-009C | Suite `privacy --upgrade-from` with the image that was published before; `test_privacy` with interrupted and refused assignments; package check with two older versions and a restored backup | Naming them is work on the command line. Tried with invented data only |
| One version for the app, its server, packages, image and releases, with the commit only where nothing differs from it | ST-111 | Suite `version`: About page in six languages, offline, and while another version is installed. Package check of labels, `/api/version` and `identity.json`. `scripts/test_release.py`: every refusal and interruption of naming a release, against a pretend GitHub and registry | [The workflow that names a release](RELEASING.md#what-was-not-tried-yet) never ran on GitHub |
| Guests, requests, invitations and registration. Closed at first: by invitation only, and guests see nothing | ST-110 | Backend `test_admission`: both settings for guests with each way of joining, asked by visitors, requests, declined and disabled people, members and administrators; two people with one invitation at the same moment; interrupted upgrade; old and new backups. Suite `admission`: all of it by clicking, on desktop and phone sizes, in six languages, with lost answers and somebody else's unsent work in the browser | Guests see only Community. Not tried on a public address |
| Open registration only with a confirmed mailbox, a forgotten password by email, and the mail server's settings | ST-105 | Backend `test_mail`: 41 scenarios against a mail server that refuses, stalls, answers without end, hangs up or has a wrong certificate; links used twice, at the same moment, for something else, late, or after the account changed; interrupted upgrade, restart, backup and restore. Suite `mail`: all of it by clicking, on desktop and phone sizes, in six languages, with lost answers, two-factor sign-in, unsent work on another device, settings from the environment and a restored library | **No real mail server or mailbox was used.** Whether messages land in a spam folder depends on yours |
| Showing one stash item or one pattern version to one person, read only, by an exact sharing name, with copies only where the source allows | ST-107A | Backend `test_sharing`: names and lookup, chosen item fields now and later, a fixed pattern version and only its files, rights against unknown, own, permitted, Community and shared sources, copy once and its export, terms and history through three people and a Community copy after the source changed, ended and was deleted, in every export, replays that must match everything asked, the lookup limit through preview, temporary passwords on both sides, accounts and names on every read, an upgrade that shares nothing, restart, backup and restore. `test_privacy` with a shared item for every person. Suite `sharing`: by clicking, with a preview, a lost answer, refusals for another member, the administrator, the owner and a stranger, a late change of account, a copy passed on with its history shown first, the end of a share, six languages at desktop and phone sizes, and a recreated container | Own versions and passing on can be allowed but are not offered yet (ST-112). Shared things are online only. Tried with invented accounts only |
| Opt-in profiles and a timeline of posts with pictures for chosen audiences, follows, likes and comments, and public posts for guests | ST-107B | Backend `test_social`: nobody taking part until they choose, the identity a post shows, every audience against author, follower, pending, chosen, other, administrator and guest under each guest setting, profile off and temporary passwords, pages counted after hidden posts, pictures without metadata, project photos copied and outliving their project, project photos labelled by their pinned version and never by somebody else's pattern as it is now, withdrawal also for conditional reads, retried likes and comments, changing the words of a post (only by its author, stale and retried edits, its conversation kept), a wider audience and more chosen people as a new post, follow requests and stale approvals, profile off and delete, accounts turned off and deleted, the personal export, an upgrade from version 11 with shares that makes nobody take part, restart, backup and restore. Eleven refusal controls. Suite `social`: by clicking as three people and a guest, with a lost answer, an edit from an older window, more chosen people, a late change of account, six languages in light and dark at desktop and phone sizes, the keyboard, and a recreated container | Blocking and reports: ST-107C. Online only. Tried with invented accounts only, not on a real phone |
| Blocking both ways, reports with server-kept evidence, and a bounded review by administrators with holds and 90-day retention | ST-107C | Backend `test_moderation`: blocks both ways also for third-party comments, likes and counts, pictures and conditional reads, sharing names, previews, copies and every share between the two, unblocking restoring nothing, guests unchanged; reports keeping only what the reporter saw (no private bio, unchosen fields, other comments or thumbnails), the same answer for refused and unknown subjects, retried and reused operations, limits; review only by an active administrator read again for every answer and file, versions, a changed source only dismissed, retried decisions, holds through edits, a wider post, withdrawal, profile off and on and a new profile, lifting; evidence outliving deleted sources; retention and early deletion; account deletion; the export; an upgrade from version 12 with shares and posts; backup and restore with expiry after it. Ten refusal controls. The privacy judge now covers the social and moderation routes. Suite `moderation`: by clicking as three people, a guest and an administrator, in six languages, light and dark, at 320 pixels, the keyboard, and a recreated container | Online only. Administrators are told nothing until they look. Tried with invented accounts only, not on a real phone |
| Remixes with their whole credit, a publish right of its own, and reviewed Community submissions with PDF and picture versions | ST-112 | Backend `test_publishing`: the rights resolver against unknown, view-only, curated, starter, edited starter and forged requests; old Pass-it-on never publishing; remixes of remixes, retries, deletion and the depth limit without truncation; exports with every credit; a shared remix copied and remixed again; preview and confirm, stale and replayed requests, nothing visible to others; changes asked for and a second round approved once; PDF and picture versions for members and guests; updates and withdrawal by the contributor only; inactive contributors, ended shares and blocks; forgetting, expiry and account deletion; backup and restore with expiry. The upgrade from version 13 on a database made by the previous image. The privacy judge covers the new routes. Suite `publishing`: by clicking as three people and an administrator, six languages in light and dark at 320 pixels, and a recreated container | Online only. Licences are as people state them and are not checked; this is not legal advice. Tried with invented accounts only |
| Working steps and bookmarks on the kept pattern, keys and remotes, a focus view, keeping the screen on, abbreviations, a private Home with the own shopping list, menu preferences, and a shopping form that says what is missing | ST-009B | Backend `workbench_scenarios`: places only in the kept version's own files, unknown, mixed, hidden and missing files refused before anything is written, a place that is gone shown as unavailable, replays across both record logs, stale changes, limits, removing that changes no count or place, a place saved by an older window that keeps the chosen step, the export and account deletion, preferences with stale and refused saves, and an account that was turned off. `test_workbench`: the upgrade from version 14 that keeps every table, file and trigger, and a failed upgrade that changes nothing. Unit tests for record sync, keys and the screen lock. Paragraph places in a text, checked against that paragraph alone, in plain text and Markdown. Unit tests for text places and for preference answers that arrive late. Suite `crafting`: by clicking, on a library made by the previous image, with work that the app from before left unsent in the browser (counts, a note, the place, a part and a running timer) and one of its windows still open while another updates (it stops storing, says so and sends nothing; the new one sends that work once, beside a waiting step and one changed elsewhere too), words chosen in a text pattern and jumped to, also while that text cannot be read and without a connection, the phone menu at 390 and 320 pixels, through reload, no connection, keys held down, composing, typing and dialogs, a missing counter, the focus view with and without full screen, a pretend screen lock that is refused, late or hidden, Home and preferences of two people, refusals, English and German in light and dark at 390 and 320 pixels, a recreated container, and a restored library that gets the step that was never sent | Only made-up key presses and a pretend screen lock: no real remote, phone or tablet was tried. On an iPhone the focus view fills the page instead of the screen. Shopping is online only. Tried with invented accounts only |
| The workflow waits when GitHub lists a new release late | Image | `scripts/test_publication.py` runs that step against a pretend GitHub | |
| A product catalog by barcode for signed-in members: approved descriptions after the own lots, private suggestions and corrections, review, archive and CSV import by administrators | ST-108 | Backend `catalog_scenarios`: roles, an empty start, own lots first, only the allowed details and an explicit confirmation, pending invisible to everybody else, approval once and requests replayed or refused, purged requests that stay refused, corrections that are out of date and looked at again, later revisions that change no lot, archive, 90-day expiry, account deletion, the own export, and imports with BOM, quotes, leading zeros, duplicates, two readings, invalid and short rows, units, a stale preview, replacements, limits and an expired preview; a file of 240 rows read page by page, with a correction after row 200 chosen by its row; details of a closed or replaced round that are due hidden from lookups, replays and reviews before they are deleted. `test_catalog`: the upgrade from version 15 that keeps every row, adds only empty tables, and a failed upgrade that changes nothing. `test_privacy` with suggestions of three people. `test_release`: invented files under `data/yarn-catalog/` are ignored by Git and never sent to an image build. Suite `catalog`, also: a long file paged to row 231 and its details in grams, no confirming after a mapping or unit change until a new preview, and late answers that never bring back an older preview | Tried with invented products and accounts only; no real product list was imported, and no real label was scanned. Only typed numbers in the browser suite |
| The text of one's own pattern, read here without any model: a saved version and file chosen, a job that can be cancelled, a preview page by page beside the original, and text or JSON downloads that only the owner gets | ST-101A | Backend `test_extraction`: reading order of one and two columns, uncertain order for several columns, tables and turned text, margin notes, header, footer and page-number candidates, pages that need OCR, pictures not interpreted, text clipped to the page; text and Markdown sources kept exactly, with offsets checked against shared vectors; strict manifest validation (exact fields and types, recomputed counts, settings and identity, malformed shapes refused) and limits counted while the work is done (pages, words, lines, output, time), with work that grows in step with the text; the released migrations unchanged and an upgrade from version 16 that keeps every row, or changes nothing when it fails. `extraction_scenarios`: owner-only answers for every route, replayed and reused requests, cancel or pattern deletion winning over a late result, the extraction's own process ended by cancel or timeout also in validation and encoding with nothing left running and the next extraction done, counters answering meanwhile, failures and retries, a changed file, restart that interrupts jobs without rerunning them, 30-day expiry on every route before clean-up (a kept result too), requests that never start work again after expiry or deletion, account deletion, backup and restore with only kept results. `test_privacy` with an extraction per person. `test_backups`: the documented restore command, without `--into`, into an empty data folder of its own; it refused every backup with pattern files since ST-108. Suite `extraction` from the previous candidate: a lost answer that repeats the same job, cancel while waiting, six languages on a phone, 320 px and a tablet, restart and restore | Invented PDFs and text only. The reading order is a heuristic: vector drawings are not detected and scanned pages are only marked as needing OCR. Nobody has checked a real pattern with it |
| Reading an approved written pattern in a project and in the library: steps as written in the author's terms, sizes chosen per project, ranges, references and nested repeats without expansion, the source compared from the very same file, places for the reading position, steps and bookmarks, offline and across windows | ST-101C1 | Backend `test_reading`: places checked against the very document (another document, size, step, row or turn refused; unknown turns bounded), the same rules as the app on the documents the server derives, the source of the approved file only, the released migrations unchanged and an upgrade from version 18 that keeps every row, or changes nothing when it fails or is interrupted. `reading_scenarios`: the approved file only through the project's own pin (other versions, hashes, people, administrators and guests refused; a retired pattern still read), a place that keeps its other fields, never counts and is refused when stale, steps and bookmarks that keep one place group, exports. App `nativeNav.test.mjs` and `records.test.mjs`. Suite `reader` from the previous candidate: the app from before and this one on one device (counts once, the old window stores nothing, an old kept copy is incomplete until kept again), moving without counting, a place not in another size, turns of a repeat, a correction beside the original, the source beside it, a step and a bookmark in it and one from another document shown as not available, another window and another device at the same time, no connection, the file refused to others, a held answer across an account switch, the library's reader, six languages on a phone, 320 px and a tablet, a recreated container and a restored library | Invented patterns only. Nobody has followed a real pattern with it, and charts are not read |
| Passing an approved written pattern on, only when chosen, with a share, a Community version or one's own remix: a new `stitch-native-transfer/1` document without the owner's reasons, notes or other files, with the sender's own explanations, read by the person it goes to and kept as a version of their copy of its own | ST-101C2 | Backend `test_native_transfer`: the strict document with valid text, PDF and passed-on-again examples and refused ones (every source, page, region and decision field, limits, a self-consistent but blocked draft, forged hashes and counts), the released migrations unchanged and an upgrade from version 19 that keeps every row and passes nothing on, or changes nothing when it fails or is interrupted. `native_transfer_scenarios`: the exact approved instructions and nothing private, the choice bound to its version, files, explanations, person and rights, replayed requests answered as recorded without preparing anything again (also after edits, deletion and purge), view-only and ended or blocked shares, copies, remixes and Community for contributor, curator, member and guest, reports, exports, backups and cleanup. App `nativeNav.test.mjs`. Suite `transfer` from the previous candidate: choosing it with the keyboard, the preview, reading it as the person it goes to, a project from the received version kept offline, the share ending and the copy staying, a remix, Community for curator, member and guest, an open reader that is refreshed to a newer version while the older answer comes late, six languages on a phone and at 320 px, restore | Invented patterns only. "Reviewed" is the conversion, not making it. Passing on between servers is not built |
| Written-pattern drafts from one's own extracted text, read without any model into a declared part of English knitting and crochet, with every character accounted for, problems shown beside the source, reasoned corrections and classifications, and approval into a new version that no project takes unless chosen | ST-101B | Backend `test_native`: the strict `stitch-native/1` contract with valid and invalid examples (unknown or missing fields, forged sources, spans and summaries, a document that its source and review do not give again), shared offset vectors, combining marks and characters outside the BMP; the grammar's statements, six sizes, per-size materials, nested and `more times` repeats, references, rounds, UK and undeclared crochet terms; per-size counts with a wrong stated count, remainders, gaps, cycles and bounded work; corrections that keep the author's value, reasons for exclusions, page decisions for pages that need OCR, have pictures or an uncertain order, stale decisions. `native_scenarios`: approval into a new version with the source version's files while earlier projects and versions stay, a project started from it, downloads and exports, replayed, reused and stale requests, two approvals at once, a person turned off during a check, drafts that outlive their extraction, 30-day expiry and old requests, owner-only access for members, administrators and guests, pattern and account deletion with their files, cancel and delete winning over a late result, timeouts, restart without rerunning, limits, backup and restore, no folders left. The released migrations unchanged and an upgrade from version 17. Suite `native` from an upgraded library: a lost answer, a save from another window, approve, a project from it, a held answer across an account switch, six languages on a phone, 320 px and a tablet, restart and restore | Invented patterns only. Only English and the declared subset are read; charts and pictures are never interpreted. Nobody has checked a real pattern with it |
| Chart drafts from a region chosen on one page of one's own PDF or picture, read without any model (drawn colourwork, symbols in the PDF's text, ruled pictures), reviewed cell by cell beside the source with an explicit legend, rows, sides, directions and repeats, and approved into a new version that no project takes unless chosen; approved charts are read in **History** and exported | ST-101D1 | Backend `test_charts`: the strict `stitch-chart/1` document with valid and refused examples (unknown fields, limits, forged detections, summaries and diagnostics, a document its detection and review do not give again), the colour metric, the three ways of reading on invented PDFs and pictures (rotated, irregular, curved, several grids, too many cells or colours), nothing assumed until a person decides, typed words marked, counts only where the legend says, repeats that cross refused; the released migrations unchanged and an upgrade from version 20 that keeps every row and adds only empty tables, or changes nothing when it fails or is interrupted; a backup with charts restored into an empty data folder from the command line. `chart_scenarios`: read, review and approve with replayed, reused and stale requests, choosing another region, owner-only answers for other members, administrators and unknown ids, the chain of a written pattern and two charts kept by later approvals, a project pinned to a version that only carries a chart, deletion and clean-up, cancel, timeouts and late results, restart without rerunning, limits, backup and restore, pattern and account deletion with their files, no folders left. `test_privacy` with a chart draft per person. App `charts.test.mjs`. Suite `charts` from the previous candidate | Invented PDFs and pictures only. A chart drawn with curves, unruled pictures and cells with several colours or symbols at once are not read. Nothing is counted or followed from a chart yet. Nobody has checked a real chart with it |

These were tested in a development image, on one computer and with invented data. They are not part of the candidate above, and there is no new one yet.

## Christmas scope (P0): what is built

| Requirement | Ticket | Evidence | Remaining limit |
|---|---|---|---|
| Foundation, branding | ST-001, ST-008 | [UPSTREAM_REVIEW.md](UPSTREAM_REVIEW.md), import manifest | |
| Responsive interface, light and dark, six languages, keyboard, 44-pixel targets, contrast | ST-008 | Suite `access`, viewer and navigation browser tests | Measured by a program. Translations not read by native speakers |
| Pattern library: PDF, pictures, text, Markdown, search, labels, favorites, duplicates, history | ST-005 | Suite `library`, walk | The text of a scan has to be typed, unless the optional AI is set up |
| Originals kept apart from edits | ST-005 | Suite `library`, walk (byte for byte) | Files from before ST-005 are recorded as they were found |
| Several projects per pattern, pinned to a version | ST-002 | Suites `everyday`, `offline` | |
| Parts, working time, reminders in the app, progress photos, each only for the project's owner | ST-009A | Suite `progress` (upgraded from the candidate before, two people, backup and restore), backend, walk | The timer is in one browser; another device sees only what was saved. A sleeping phone was imitated by moving clocks. New photos need a connection |
| Workbench: counters, undo and redo, notes, exact place | ST-002, ST-003 | Suites `everyday`, `offline`, walk | Working steps, keys and the focus view: ST-009B, below |
| Offline use and reconnect without counting twice | ST-003 | Suite `offline`, walk | Only projects that were kept. Needs `https` on a phone. Not tried as an installed app |
| Ended sign-in and forced new password keep open work, on every page | ST-008, ST-009, ST-009A | Suite `offline`, parts `recovery` and `viewer`; walk | Unsaved text on a pattern page lives in that page. Closing or reloading it loses the text, and the notice says so |
| Yarn and tools, holding and using, shopping list, calculators | ST-004 | Suite `stock`, walk | Needs a connection |
| Accounts, roles, private projects, password rules | ST-006 | Suite `household`, backend | Two roles. In this candidate everybody can edit all patterns; [no longer](#since-that-candidate) |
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
| Password recovery and user management without mail | ST-006 | Suite `household`, walk | By mail: [above](#since-that-candidate) |
| Community patterns to add to one's own library | ST-008A | Suite `community`, backend, walk | **Nobody has made the six starters from their texts.** English with US terms. Copies cannot be shared |
| Use on an iPhone from the Home Screen | ST-003, ST-009 | Chromium at phone size only | **Not tried on an iPhone** |
| An `https` address through a tunnel | ST-007 | Package, with a pretend proxy | **No route was made yet** |
| Commit messages without co-author lines | ST-009 | Done on 2026-12-16, checked by Codex: [COMMIT_IDS.md](COMMIT_IDS.md) | |

## Historical expansion beyond the ST-009A candidate

This records the features added after the early ST-009A candidate described
above. They are implemented in the current tree. The current verification work
and release gates are in [the finish list](RELEASE_CHECKLIST.md); the table's
"not in the candidate" refers to that historical ST-009A image.

| Ticket | What | State |
|---|---|---|
| ST-009C | Patterns, stock, tools and the shopping list belong to one person, and nothing is shared by default. Before any real data | Built, see [above](#since-that-candidate). Not in the candidate |
| ST-111 | One version everywhere, and a careful way to name a release | Built, see [above](#since-that-candidate). Not in the candidate, and nothing is released |
| ST-110 | The server's settings for guests who only read (off), what guests see of Community (nothing), and registration: open, by invitation (default) or after approval | Built, see [above](#since-that-candidate). Not in the candidate |
| ST-107 | Sharing on purpose, profiles, photos of finished work, likes, comments and following | A/B/C built locally, including social profiles, timeline, following and moderation. Not in the release candidate |
| ST-112 | Own versions of Community and shared patterns that name their source, and offering one's own patterns for Community | Built, see [above](#since-that-candidate). Not in the candidate |
| ST-009B | The current row or step shown large and highlighted, bookmarks, full screen inside a project, looking up US and UK stitch abbreviations, counting with the keyboard or a paired remote, keeping the screen on, the shopping list on Home, choosing what the menu shows | Built, see [above](#since-that-candidate). Not in the candidate |
| ST-108 | A list of yarn by barcode that the signed-in people of a server share, with suggestions that an administrator looks at. No such list is in a file, image or test | Built, see [above](#since-that-candidate). Not in the candidate. The catalog starts empty |
| ST-105 | Checking the email address before open registration lets somebody in, and a forgotten password by email, as an option | Built, see [above](#since-that-candidate). Not in the candidate |
| ST-101, ST-102 | Native pattern importing, review and crafting, with optional import assistance | Native written/chart reading, optional text providers, conventional local OCR, image sources and source-bound AI suggestions are implemented locally. Local Qwen4 trials show useful work/reference/heading choices, with originals and prior review preserved. Profile 10 adds retained schematic crops. Whole-pattern acceptance of the owner examples, remaining unread construction/measurement wording and final candidate verification are still open. Partial model trials are not complete-pattern quality evidence |

After that come a new candidate, the tests that they touch, an updated walkthrough, and then the owner's final acceptance.

## Later, on purpose

| Ticket | What |
|---|---|
| ST-301, ST-302 | Supported 3D conversion, viewing and exports; owner-deferred until after 0.1.0 |
| ST-106 | Packaged iPhone app with configurable server URL; owner-deferred until after 0.1.0 |
| ST-103, ST-104 | MCP server, Ravelry |
| ST-109 | Counting by voice and instructions read aloud, as an option |
| ST-201 to ST-203 | Pattern editor, translating a pattern between US and UK terms, charts from pictures, artwork |
| ST-303 | Simulating how a piece hangs and fits: experimental |

## Known findings

- **Known vulnerabilities:** the scan of the image's packages in ST-008 found 20 entries. Each was assessed then, and none is known to be
  reachable by a visitor. That is a judgement from reading the code; nobody tried an attack. The packages have not changed since, also not in ST-009A.
  **This is not a clean scan**, and entries published later are not in it. Scan again before every update.
- The other limits are in the [README](../README.md#current-limitations).

### Passing the image on

The three gaps that were named here are closed in the sources, and [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md) has the details:

- Five of the six sources without a notice really have none. Who made them, and the license in their own words, is now listed, and the text of each is in
  the image. The sixth, ca-certificates, has notices at the beginning of two files. These are in the image now;
- every listed source file is in the archive, also the 345 that were only listed;
- the recipes and sources of Alpine's build tools, and of everything that a recipe says it is built with, are there, too: 98 more recipes.

The workflow collects this again for every image, refuses to publish one with a gap, and puts the sources into its release before the image can be
downloaded. What those build tools were built with themselves is not collected. This is an engineering check, not a legal opinion.

## Open before it is used for real

| Who | What |
|---|---|
| Claude, with Codex | First push and first image. An installation with a fresh folder can be prepared and tried |
| Owner | If GitHub keeps the package private: make it public once, see [DEPLOYMENT.md](DEPLOYMENT.md#1-get-the-image) |
| Claude, then Codex | Build and review [what is still missing](#still-to-be-built-before-the-release) |
| Claude, with Codex | After ST-009C: the installation that is really used, the administrator, then the `https` address |
| Owner | Walk through what is there now, and say what is wrong. Final acceptance comes at the end |
| Owner | Try the iPhone, the camera and offline use at the `https` address |

# Getting 0.1.0 ready to try

The current consolidated scope and test drive are in
[Owner review notes](OWNER_REVIEW_NOTES.md) and the
[owner review checklist](OWNER_REVIEW_CHECKLIST.md). Private folders, full-pattern
post attachments, bulk sharing, original-first reading, pattern creation and
read-only admin preview join the earlier corrections below. Local checks do not
replace owner acceptance or production release gates.

Owner walkthrough findings have reopened the local candidate review: make import
passages and actions clear, expose AI setup, accept useful catalog CSVs with a
template, offer a safe project-deletion choice, simplify pattern actions and save
each person's start page. Check the actual screens and their actions before
calling these corrections ready. The earlier candidate has not been accepted.
The corrected local build now has targeted browser and visual checks, including
the owner CSV and cardigan PDF. It remains available for the owner's usability
review; passing those checks does not replace that review.

This is the current finish list, as of 2026-12-21. The older candidate history in
[Release readiness](RELEASE_READINESS.md) keeps its original evidence. Current
verification records identify each tested image. Production readiness also needs
the owner device and home-server walkthrough.

The joined written-import milestone is now implemented and verified locally:
single imports open directly, remaining wording can become editable steps in
one action, optional suggestions can be tried together and resumed, and a saved
native version opens in a project. The owner-supplied multi-page cardigan PDF
completed this path without AI, preserving its source and reference pictures.
Stitch counts for as-written work remain unchecked. This is a usable manual
import result, not a claim that automatic recognition understands every pattern.

## Preparation milestones

1. **Import journey: implemented and checked locally.** Bring in a file, pasted instructions or a
   supported web page; reach an editable native draft without hunting through
   the library; compare with the original; save a version and start a project.
   Keep the manual path usable. Offer OCR and optional AI help without making
   either a setup requirement. AI may prepare suggested matches and step groups
   in the background after the person chooses it; it must not present its result
   as a correct or finished pattern. Let people keep and edit a suggested draft
   without answering a separate question about every unrecognised sentence.
2. **Screen joins: checked locally.** Walk through adding a pattern, editing,
   starting and reopening a project, using the stash/shopping list and returning
   to saved work. Fix unfinished navigation, lost edits, confusing dead ends and
   errors that prevent those journeys. Use the existing checks for the parts
   touched; avoid another feature expansion or general test-suite rewrite.

Import recognition need not be perfect. Keep unmatched content and original
files available, retain size alternatives and references, make uncertain results
easy to edit, and leave stitch arithmetic honestly unchecked where appropriate.
Further model comparisons, new OCR engines and pattern-specific parser tuning
are not the next milestones. A listing without instructions still needs the
actual pattern; the app must not invent missing content.

### What is already available

- File/text/permitted-page import, source extraction, installed-language OCR and
  the native written/chart readers are implemented locally.
- Native steps can keep original wording, have names, and be split, joined and
  edited. Original comparison uses side-by-side views on desktop and sliding
  panels on smaller screens. Unfinished edits survive panel changes.
- Optional AI connections, provider adapters, shared defaults, source consent,
  usage/budget accounting and individually chosen suggestions exist. Local LLM
  configuration remains restricted to operators; members can use the server's
  approved local default. Personal hosted connections follow operator policy.
  Suggestions can now be tried together
  and resumed after closing or reloading, in a separate working draft. Large
  sources can need further, explicitly previewed requests. The private grouping
  trial is not shipped.
- Long reviews no longer put the editor below hundreds of expanded messages.
  Choosing a passage brings its editor into view. A targeted English review
  removes formal approval language from the written-import flow.
- The maintained release regression now includes all 28 browser suites across
  the recorded implementation candidates, including old-version upgrade, account
  switching, retained sources, project pins, offline queues and managed restore.
  The final packaging identity and image checks have their own records.

## English pass

The initial sweep and final review of added/changed text follow
[Voice and tone](VOICE_AND_TONE.md): Home/navigation, imports and help, pattern
library, native/chart editing and reading, projects/offline work, stash/shopping,
Community/sharing, social/moderation, accounts/mail and operator settings.
Include empty/loading/error states and confirmation messages.

Keep useful tools prominent and optional help optional. Remove blame and
bureaucratic phrasing while keeping real consequences clear: what is saved,
deleted, shared, sent to a provider or charged. Leave imported pattern wording
and machine-readable contracts unchanged. Check desktop, tablet and phone
layouts, keyboard access, and translation/interpolation validity.

The final pass includes the completed import workflow, source references, OCR,
optional AI help and private chart editing. Chart and written-pattern save
screens keep notes expandable and use ordinary save language. Current browser
walkthroughs cover importing, editing, native/chart saving, projects, stash and
shopping; earlier copy-review coverage includes the remaining app sections.
Repeat the appropriate functional and layout checks on the final release image.

The owner added two finish requirements during candidate checks: natural wording
throughout the app, including messages and documentation, with no em dashes or
contrast slogans; and operator-friendly settings in the app. Server settings now
include AI availability, timezone and network options. Saved mail choices can
override environment defaults. These changes passed the live-save, restart and
managed-restore checks.
The maintained browser regression completed on the recorded implementation
candidates. Final packaging metadata and image checks are recorded separately.
On 2026-12-21 the owner decided that 0.1.0 is ready to release.

## Candidate verification

Keep the source-identified candidate and its digest. The maintained verification
records cover:

- Sign-in/admission, ownership and sharing; source/file access; mail and account
  switching; Community/publishing and moderation.
- Native/chart import, optional provider/OCR paths, projects, counters, offline
  queues, reconnect, and the stash/catalog/shopping journeys.
- Upgrade and restart, failed-upgrade preservation, managed backup and restore
  into empty storage, and continued work after restoration.
- Frontend checks, locales, version/package/image identity, package/proxy/Unraid
  configuration checks, release source/license completeness and a current
  dependency/image scan. Assess actual findings; an old scan is not current proof.

Record failures and verification limits with each candidate. Keep the owner
walkthrough, limitations and release notes current. A rebuilt image needs its
own identity and image checks; earlier evidence keeps its original digest.

## Final checks with the owner

Real phone/tablet/PWA use, camera scanning, wake lock/remote input and the home
server/proxy environment still need actual-device evidence. The 0.1.0 notes
list them as untested. The owner's release decision of 2026-12-21 covers
publishing 0.1.0 through the release workflow, after GitHub has built and tested
the image of the reviewed commit. Production installation and public proxy
routing are separate decisions.

3D, a packaged iPhone client, an MCP server and Ravelry integration remain in the
owner-deferred/later scope described in [Release plan](RELEASE_PLAN.md).

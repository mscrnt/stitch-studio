# 0.1.0 owner review build

The goal is one local build ready for people to try before Christmas. Keep this
scope fixed while preparing it. Automation verifies contracts and interactions;
the owner and testers decide whether the experience feels useful and welcoming.

Checked items mean implemented and checked locally. They do not mean owner
approval or physical-device acceptance. See OWNER_REVIEW_NOTES.md for limits.

## Pattern reading and importing

- [x] Files, supported public websites and pasted instructions lead to a readable
  pattern without completing a native conversion first.
- [x] PDFs and pictures retain their originals, with usable zoom and pan on a
  phone or iPad.
- [x] An editable text copy saves independently. Viewing the original alongside
  it, or in a small-screen panel, preserves unsaved edits.
- [x] AI and OCR follow personal preferences and operator policy. Suggestions
  remain optional; native steps use the saved edited copy when requested.
- [x] Native editing offers details, supplies/sizes, instructions and a preview,
  with advanced tools available when wanted. Existing project pins stay intact.

## Organisation, sharing and creation

- [x] My patterns has optional private folders, All patterns and Unfiled views.
- [x] Folders can be created, renamed and deleted. Deleting one keeps its patterns.
- [x] Checkboxes select patterns or a folder's contents, with explicit limits.
- [x] Selected patterns can be moved or sent to another user after preview.
  Retrying a partial send keeps completed sends and avoids duplicates.
- [x] Selected patterns can accompany a feed post. Its audience gets access to
  the full selected files; folder names and unselected patterns stay private.
- [x] Every file request follows current audience, membership, blocks and holds,
  including cache revalidation. Narrowing or withdrawing a post removes access.
- [x] Sharing preserves source permissions and credit, and remains covered by
  reports, personal exports, deletion and managed backups.
- [x] Create a pattern offers a simple wizard for details, supplies/sizes,
  authored instructions and a preview, producing an editable native pattern.
  AI is optional and nothing is posted merely by creating a pattern.

## Earlier requests to check together

- [x] Home combines the feed and shares. My Workshop groups projects, patterns,
  stash and tools. My patterns and Community sit together under Patterns.
- [x] People can choose their sign-in landing page.
- [x] Operators configure the server AI connection in the app. All members can
  use its approved default, including a local model. Personal hosted connections
  live under My Account and are available only while the operator allows them.
- [x] Practical settings, including timezone, can be changed in the app.
- [x] Barcode lookup is available in both yarn-entry paths, with available
  catalog photos, an importable CSV format and a downloadable template.
- [x] Pattern deletion clearly handles the person's associated projects.
- [x] Admins can preview another user's view in a clearly labelled, read-only
  session and return safely to their own account.
- [x] Visible wording is short, human and friendly. Avoid em dashes, stiff
  approval language and unexplained technical labels in ordinary workflows.

## Latest phone and branding follow-up

- [x] Compact labelled import/Workshop/collection/folder/view choices on phones.
- [x] Home has fewer explanations and a clear New post action.
- [x] Accounts can participate without creating another profile; username is
  identity, preferred name is optional, and explicit visibility/off choices stay.
- [x] Patterns includes Shared with me, using live permissions and explicit copies.
- [x] Supplied SVG artwork works in light/dark and compact layouts; operator
  overrides and app icons remain coherent.
- [x] Cached earlier client compatibility and schema38 crash/rollback checked.

## Delivery

- [x] Relevant existing tests and the smallest necessary regression cases pass.
  Include permission, data integrity, browser interaction and upgrade checks.
- [x] Review screenshots at phone widths and iPad portrait/landscape, in light
  and dark. Check keyboard use and the supported locales.
- [x] Refresh the existing localhost app only after checking a new cold backup.
  Preserve its volume, environment and port; compare all earlier database tables.
- [x] Record the exact source/image, evidence, known limits and a short tester
  walkthrough. Keep private patterns, keys and recovery files out of Git.
- [x] Distinguish local readiness from physical-device checks, owner acceptance
  and production publication. Do not push, tag or publish as part of this goal.
- [x] 2026-12-21: you decided that 0.1.0 is ready to release. The release
  checks passed on a local candidate; GitHub repeats most of them on its own
  image before anything is published. Device and home-server checks stay open.

Latest local delivery verified on2026-12-21: schema37 to38 rehearsed and applied;
159 tables compared with only the documented profile/migration additions;
31 retained files and configuration preserved. Earlier34-to37 evidence remains
historical. Exact source, image and limits are in OWNER_REVIEW_NOTES.md.

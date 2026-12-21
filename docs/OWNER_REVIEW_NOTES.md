# Your 0.1.0 review build

Open the local app at [127.0.0.1:18088](http://127.0.0.1:18088). The review
checklist is in [OWNER_REVIEW_CHECKLIST.md](OWNER_REVIEW_CHECKLIST.md). This is
a local test build. On 2026-12-21 you decided that 0.1.0 is ready to release.
Publishing it is a separate step on GitHub, and the device checks under
[Limits to keep visible](#limits-to-keep-visible) are still open. About shows
the exact source revision of the running image.

## Verified local delivery

The localhost app now runs `stitch-studio:st139-local-rc1`, version 0.1.0,
source `6c2d717c7876440ff7f4f9f059fdda5fb3631788`, image
`sha256:58d9f9481f70aa99d3b7596aab9237f57b0a39524619e30543918343bcd1fc04`.
If an existing tab still shows the earlier screens, use Update now when offered
and reload. Since the ST-136 build it adds a simpler Projects list on phones,
importing a pattern from New project, My Account in sections, and the desktop
logo lined up with the sidebar's close button. Its refresh compared all 159
tables (schema 38, integrity ok) and the kept files on a disposable copy first,
then on the app. The receipt is `ST-139-LOCAL/local-refresh.json` under the
local Codex review folder. The paragraphs below describe the ST-136 delivery
and keep its image identity.

The ST-136 update included compact phone import and collection menus, a simpler Home,
posting through the existing account, Patterns > Shared with me, and the supplied
SVG icon and logo. Optional preferred names and profile visibility are in My
Account. Existing off/private choices remain respected. A shared pattern is read
live, and adding a permitted copy to My patterns remains an explicit choice.

A NEW cold backup was checked before the schema37-to-38 upgrade. The upgrade
first passed on a disposable copy without network access. All159 tables were
compared: existing rows stayed identical except for the documented migration
record and two new default profile rows. All31 retained source/blob/branding
files matched. The volume, environment, branding settings and loopback port
stayed the same. Integrity, health, exact source identity and icon checks passed.
The private receipt is `ST-136-LOCAL/local-refresh.json` under the local Codex
review folder. Never rerun its completed refresh script.

The final committed image passed the joined phone journey, branding and guest
checks. They cover320/390 touch layouts, imports, account-based posting,
Shared with me, default light/dark branding, custom title/icon precedence and
reset. A fresh localhost phone sign-in and SVG-logo check also passed. The new
SVG originals match the supplied files byte for byte. App-icon derivatives were
checked at16/32/180/192/512 pixels.

ST-135's focused social, moderation, privacy, publishing, sharing and household
backend checks passed, including schema38 failure/crash rollback and full row/
file retention. Its old-client check confirms the previous frontend renders
new account identities; a null-name control crashes, showing what the fix catches.
TypeScript, locales,204 existing frontend unit cases and navigation checks passed;
the branding change adds two focused artwork-contract cases. Each earlier run
keeps its tested source/image identity rather than being relabelled as a fresh
full regression. Build inputs, builder outputs and service-worker hashes bind
the final image to its committed source. Upstream import-manifest check passes.

Known automated-suite limits were disclosed in ST-135/r1/INDEX.md. Its five
older schema-comparison failures are fixed in the tests for 0.1.0; sharing/publishing
browser runs have baseline stalls; access stops at its old Tools expectation;
and the older viewer interaction test is unstable. These were not counted as
passes. A prior one-off authored-pattern deletion500 did not recur in three
runs and remains unexplained. Physical-device and production release gates stay
listed below.

Earlier evidence for original-first reading, the cardigan WebKit journey,
creation retries, folder/feed permissions, stock, catalog and AI settings remains
in ST-134-REVIEW. No private pattern was sent to a model during these reviews.

## What your requests became

| Request | Where to try it |
|---|---|
| A useful import without a perfect conversion | Import a PDF, pictures, pasted instructions or a supported public page. Read the original immediately; organising it into steps is optional |
| Keep the pictures and layout | Read the original, zoom and pan. Original files and existing project versions stay intact |
| An editable copy beside the source | Choose Editable copy. Open the original alongside it on desktop or in the phone/tablet panel. Unsaved edits survive changing that panel |
| A simpler guided flow | Import shows one stage at a time. Detailed conversion controls remain under advanced tools |
| Optional AI and OCR | Personal import preferences control assistance. Suggestions remain editable, and imports remain usable without AI. OCR needs an installed language pack |
| Stronger AI guidance | Provider requests include pattern-reading/tool guidance and source references; supported output is checked before it becomes a suggestion. This is assistance, not a guarantee of correct instructions |
| Server and personal AI choices | Admin settings expose the server connection, model, thinking/reply options, usage, spending limits and personal-connection policy. Members can use the server default, including a local model. Their own hosted connections live in My Account |
| Practical configuration in the app | AI, timezone, mail and supported network choices are in settings. Docker ports, volumes and process installation stay in deployment configuration |
| Easier navigation | Home joins the feed and shares. My Workshop groups projects, patterns, stash and tools. Patterns contains My patterns, Shared with me and Community patterns |
| A calmer phone layout | Import method, Workshop section, collection, folder and view use labelled menus. File details and folder tools stay available on request |
| Use the account already created | Post, comment, like and follow under your username without another setup form. Edit your preferred name, picture, bio and visibility in My Account |
| Find received patterns | Patterns > Shared with me shows live pattern shares. View-only stays view-only, and revoked shares stop granting access |
| Supplied icon and logo | The wordmark follows the in-app theme; compact views and home-screen icons use the supplied symbol. Operator custom branding still takes precedence |
| A chosen sign-in page | Set the start page in your account preferences |
| Private folders | Create, rename or delete folders in My patterns. Deleting a folder keeps its contents. All patterns and Unfiled stay available |
| Pattern and folder checkboxes | Select individual patterns or a folder's contents, then move or share them. Limits are explained before sending |
| Send several patterns to someone | Preview the selected files and recipient. A partial retry skips patterns already sent |
| Share full patterns in a post | Choose the post's audience and preview its files. That audience can read/download the attached patterns. Folder names and unselected patterns stay private |
| Friendly permission handling | Existing sharing rights and credit still apply. Public posting requires the necessary permission; narrowing or deleting a post removes its audience access |
| Create your own pattern | Add something, then Write your own. Fill in About your pattern, Supplies and sizes, Instructions and Have a look. The result is a private native pattern with your exact wording |
| Native steps from an imported copy | Save your edited copy, then choose Organise into steps. Original wording can remain as work cards with unchecked stitch counts |
| Easier pattern actions | Common actions have labels; less frequent tools sit under More actions. The main reading view stays prominent |
| Warm, useful wording | Copy follows the voice guide, with ordinary labels, next steps and clear sharing/deletion consequences. Imported instructions are preserved |
| Barcode access in both yarn-entry paths | Scan, upload a barcode photo, type a number or look it up while adding yarn or stash. Available catalog photos can be copied; a barcode alone does not always have a photo |
| Useful CSV imports | Product catalog has a downloadable template, field mapping, units, paged review and explicit replacement choices. Extra source columns are not automatically published |
| Delete a pattern that has projects | The dialog explains the project choice. Keeping projects preserves their pinned files; deleting the source removes its feed attachments |
| See what another user sees | User Management, View as user. A labelled read-only tab opens their view. Return to my account ends it. Ordinary admin browsing still respects private ownership |
| Quick crafting references | Existing abbreviation, terminology, yarn-weight and hook-size tools remain available. Millimetres are the dependable hook measurement; letter labels vary |
| Concurrent use | The app supports separate users and concurrent requests. SQLite serialises writes, with transactions, versions and replay protection. Large-server load capacity has not been established |
| Efficient, meaningful tests | The focused audit preserves permission, data-integrity and interaction coverage. See TEST_SUITE_REVIEW.md; no tests or CI jobs were removed |

## A short test drive

1. On a phone or iPad, import the cardigan PDF. Read and zoom it before touching
   any conversion tools. Try another picture-heavy pattern too.
2. Open Editable copy, change a sentence, then open and close the original.
   Save the copy and reopen it. Check that the PDF still has its original wording.
3. Try Write your own. Go back a stage before saving, and check your text is
   still there. Open the finished pattern and start a project.
4. Put two patterns in a folder. Select the folder, preview a direct share, then
   preview a feed post. Use an invented pattern when testing public sharing.
5. Sign in as a second test member and read the shared files. Narrow or remove
   the post and check that the earlier link stops working for that member.
6. In admin settings, inspect the server import connection and personal-provider
   policy. Then use View as user and return to your own account.
7. Add yarn from both entry points. Try barcode lookup, the CSV template and the
   project choice when deleting a disposable pattern.

Please note the screen, what you tried, and what you expected when something
feels awkward. The main review question is whether adding and following a
pattern feels easy on your usual device.

## Limits to keep visible

- Original PDFs and pictures are the most faithful view. Extracted text can lose
  columns or picture placement. The editable copy is text/Markdown, not a rich
  document editor. Pictures from websites are not always copied into that text.
- Supported public pages need to contain instructions. Listings, login-only or
  blocked pages still need the actual pattern file. Ravelry API integration is
  deferred until permission and an operator's credentials are available. No
  email was sent on your behalf.
- RTF import is not supported. Your private pattern collection was sampled
  locally, not exhaustively certified. No private PDFs were sent to a provider
  during this review pass.
- AI can miss a step, size, repeat or stitch. Your editable copy and originals
  remain available. Authored work cards keep your text; they do not calculate
  stitch arithmetic. Arbitrary patterns do not become verified charts.
- Feed attachments grant the chosen audience full source-file access. They do
  not automatically add a native copy to each reader's library. Explicit direct
  sharing and supported native transfer remain separate choices.
- Browser checks include Chromium, WebKit and phone/tablet viewport layouts.
  Real iPhone/iPad/PWA use, physical camera, wake lock, remote input and your
  home-server/proxy installation still need hands-on testing.
- The 0.1.0 release checks ran on a local candidate: every backend test module,
  the package check, the everyday browser journey, an image scan and the source
  check. [Release readiness](RELEASE_READINESS.md) has the results. GitHub
  repeats most of them on the image it builds, and only that image is published.

No Git release tag, push, public publication or production/Unraid change is part
of this review build. Local recovery files, test screenshots and private fixture
evidence stay outside Git under `.agent-handoff/codex/reviews/` and `.agent-handoff/artifacts/`.

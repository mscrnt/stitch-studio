# Release plan: 0.1.0

Finish-line clarification (2026-12-20): finish the usable import process; do not
leave disconnected or unfinished steps, and do not keep expanding recognition
in pursuit of perfection. Optional AI may make a background first pass after the
person chooses it, producing editable suggestions rather than claiming a correct
pattern. Keep a comfortable manual path. Close that journey, check the app's
main flows, complete the English pass, then prepare the production candidate.
The owner walkthrough reopened local preparation. It found unclear import
guidance, hidden AI setup, CSV restrictions and awkward pattern actions.
These findings need working corrections and a fresh visual review before the
candidate can be considered ready again. Earlier checks remain historical evidence.
The current finish list is [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md). On
2026-12-21 the owner decided that 0.1.0 is ready to release; publication follows
[RELEASING.md](RELEASING.md). Real-device and home-environment checks have not
been done and are listed as limits of this release.

Current owner priority (2026-12-20): **the import experience comes first; AI is
optional help afterwards.** People must be able to bring in a pattern, arrange
and edit its native steps, compare with the original, and choose when it is ready
to use without setting up a model. Automatic recognition need not understand
every instruction before this manual path is useful. Preserve all wording, sizes
and references, keep unchecked counts honest, and make corrections comfortable.
Judge representative imports on this complete experience; record automatic and
assisted recognition separately. Earlier implementation sequencing below does
not make further model tuning a prerequisite for using or releasing that path.


The first named product release is **0.1.0**. The owner expanded its scope to
include personal ownership, explicit sharing and social features, server access
policies, attributed remixes and user Community submissions, a shared moderated
barcode catalog, SMTP recovery and native pattern conversion. The owner later
deferred the supported 3D conversion/viewing/export workflow and packaged iPhone
client until after 0.1.0; they remain planned features, not release conditions.
This supersedes their earlier inclusion in the first release. Existing core
crafting requirements remain required. Earlier calendar dates are historical
targets, not a promise about this expanded release.

The published commit-based image is an interim build, not 0.1.0. Installation
on the production server and public routing are on hold until the versioned
release is prepared and reviewed. Disposable development/test installations
remain part of implementation. No private owner dataset ships with the app.

## Implementation order and acceptance

Each row is a separately reviewed vertical slice. A row is not complete merely
because it has a ticket, an experiment, an adapter stub or a successful build.

| Order | Ticket | Required result for 0.1.0 |
|---|---|---|
| 1 | ST-009C | Personal library, yarn, stock, tools and shopping with backend ownership checks; preserve existing private projects and safely quarantine ambiguous legacy data |
| 2 | ST-111 | One product version source, consistent app/package/image identity, tested prereleases and immutable final release tags |
| 3 | ST-110 | Independent server controls for read-only guest browsing, Community visibility and open/invite/approval registration |
| 3a | ST-105 | SMTP setup, verified-email activation for open signup and self-service recovery; invitations/admin-approved accounts remain usable without mail |
| 4 | ST-107 (A/B/C) | Explicit inventory/tool/pattern sharing; opt-in profiles and photo timeline; following, likes, comments, withdrawal and basic moderation; delivered as smaller reviewed slices, all required |
| 4a | ST-112 | Independent attributed remixes of Community/shared patterns and user submissions with snapshot review and approved Community publication |
| 5 | ST-009B | Remaining crafting navigation, working steps, bookmarks, counting inputs, wake lock and personal Home/menu |
| 6 | ST-108 | Shared approved barcode catalog, private user submissions/corrections until administrator approval, and stash-first suggestions without changing stock |
| 8 | ST-101, ST-102 | Native source-linked reading and reviewed written/chart conversion; configurable local/hosted OpenAI-compatible, OpenAI and Claude adapters; optional downloadable local OCR; offline approved results |
| 8a | ST-113 | Review all on-screen English for a warm, friendly craft-companion voice, including new screens and user-visible errors; keep consent, costs, deletion and recovery wording accurate |
| 9 | ST-009 final | Exact-source/image regression, upgrade and restore, release scan and source/license completeness, refreshed walkthrough, web/mobile device checks and owner acceptance |

Barcode scanning, supported retailer-link preview/import, Community adoption,
portable exports, administrator recovery and managed backups already exist.
They must continue to work under the new ownership and access policies. A
retailer refusing automated access is reported honestly with manual fallback;
the release does not promise universal retailer scraping.

### Conversion delivery slices

The ST-101/ST-102 preflight is feasibility evidence, not completed functionality.
Deliver and review smaller slices in this order; all remain part of 0.1.0:

1. ST-101A: private source regions, column-aware text extraction, preview/export
   and honest scan/layout diagnostics, using the existing PDF tools.
2. ST-101B: a strict source-linked written-pattern document, deterministic
   checks, review and explicit approval into a new immutable pattern revision.
3. ST-101C, delivered in two bounded reviews: ST-101C1 adds private native
   size/material/gauge/step/repeat reading with source comparison and offline
   kept content. ST-101C2 carries native content through explicit sharing,
   permitted copies/remixes and Community publication/adoption with safe source
   projections. Both are required; existing project pins remain unchanged.
   C2 first reviews the transfer contract: private review notes and raw extraction
   manifests are not published merely by including an approved native document.
4. ST-101D: bounded structured colourwork/glyph-chart conversion and panels;
   unsupported symbols and schematics stay visibly unresolved.
   Define supported grids, legend/direction/repeat semantics and chart-only review
   scope before implementation. Preserve written-native versions and old pins;
   carry approved charts through the same explicit transfer and source-consent rules.
   D1 delivers private conversion/review/approval and a library panel; D2 adds
   pinned project reading, durable places and offline use; D3 adds permitted
   transfer/Community integration. Each is reviewed separately; all are required.
5. ST-102A: private/server connections, content consent, usage ledger, rate
   estimates and concurrent budget reservations, exercised with controlled fakes.
   A1 implements connection/rate/spending settings. The A2 internal accounting
   core reserves attempts atomically and retains unknown exposure. A2 now adds
   displayed text/destination consent, source checks, usage screens/export,
   checked unknown costs and an operator-selected shared default. The preview
   works with the B text executor and explicit suggestion choices.
6. ST-102B: OpenAI, native Claude, configurable OpenAI-compatible and Ollama
   execution adapters behind the consent and usage/budget gates. The text path
   now connects source-bound suggestions to ordinary native review, with
   controlled wire/API/browser evidence. Live model quality, larger pattern
   acceptance and any additional vision capabilities remain to be demonstrated.
7. ST-102C: practical conventional OCR and explicit, verified installation of
   a supported language/model data path. Evaluate heavier AI OCR against a
   demonstrated need and licence/hardware constraints; no unproved model is
   included merely to offer another option. Vision-capable providers remain
   optional and consented. The owner's practicality condition still applies.

Owner clarification: AI is included only where it improves pattern importing.
The goal is reliable import of the common written patterns, PDFs, scanned pages
and supported charts used by knitters and crocheters, with preserved originals
and reviewable results. There is no general chat or unrelated AI feature in
this scope. Evaluate import paths against a representative, licensed or invented
format matrix: knitting/crochet, US/UK wording, multiple sizes, columns, repeats,
tables, scans and chart legends. Report coverage and failures rather than claiming
universal recognition. Prefer text-layer extraction and deterministic recognition;
use OCR or an optional provider where supported-case evidence shows a benefit.
Consent, usage estimates and budget controls still apply to paid import attempts.

The owner's examples are recorded in [IMPORT_COVERAGE.md](IMPORT_COVERAGE.md).
The cardigan PDF now completes the manual-native import and pinned-project
journey, with original wording and unchecked counts. Earlier automatic and
assisted trials keep their recorded limits; they do not establish full acceptance
of the Tunisian tutorial or Gecko PDF. A Ravelry listing still needs the actual
pattern document. Tunisian work retains distinct forward/return phases. Optional
provider help and practical OCR are implemented; further model or parser tuning
is deferred under the finish-line clarification above.

Native-first import is the product goal: uploading a PDF/image/text file or
importing a permitted website starts reading and conversion automatically.
Present sizes, materials/gauge, sections, instructions, rows/repeats and supported
charts in the native system. Preserve originals for source comparison and honest
recovery; a PDF viewer or extracted-text wrapper is not completion of this goal.
ST-101E joins the existing extraction, conversion, review and revision services
into this import flow after D2/D3. Unresolved content stays visible and source-linked
for review; no guessed instructions or automatic approval. Optional OCR/AI improves
coverage inside this same flow, rather than becoming a separate general AI tool.

Earlier recognition evidence: the first joined ST-101E slice did not establish
import acceptance. A local owner-supplied community PDF trial exposed missing
size-table handling, ordinal
row/round labels and combined US/UK stitch notation. The pinned community parser
now recognizes ordinal labels, repeat references and known paired stitch names;
it rejects ambiguous size prose instead of inventing labels. A separately pinned
source-layout profile now keeps table rows beside prose and continued instructions
above diagram labels together, retaining the original order and uncertainty warnings.
That trial kept all six printed size labels but did not establish automatic
measurement or construction interpretation. The completed manual-native path
keeps this wording editable with unchecked counts; it does not claim those
automatic-recognition gaps have been solved.
Keep the private input out of source, images and fixtures. Grammar
expansion must preserve validation of existing approvals and transfers; do not
silently reinterpret their stored instructions with a changed parser.

Extraction does not certify semantic completeness. A draft with unresolved
crafting-critical content cannot become verified instructions just by ticking
diagnostics. Provider execution is not enabled before metering and budget gates.
The strict native schema and approval contract are reviewed in ST-101B; the
preflight's permissive illustrative schema is not an accepted production format.

## Product boundaries

- Resources are private by default, including against another administrator's
  normal app access. Only an explicit owner grant shares selected resources.
  Sharing a photo or following someone does not expose a private project or stash.
- Public social content requires an author choice. Anonymous reads also require
  server-enabled guests; anonymous Community reads need a separate server flag.
  Guests cannot mutate content. Registration defaults to invitation-only.
- For final 0.1.0, unrestricted open signup requires outgoing mail and verified
  mailbox ownership before member activation. Configuring SMTP alone is not
  verification. Without mail, invite-only and administrator-approved admissions
  remain available; mail failure never activates a new open account. Existing
  users keep signing in. ST-105 follows ST-110 before social work/public release.
- Community adoption and permitted shared-pattern copying create independent
  personal copies with attribution and terms. Imported copyrighted patterns do
  not become public automatically.
- Users can create independent editable remixes when the source permissions
  allow it, retaining the source version, original attribution, terms and remix
  history. Users can submit their original patterns or permitted remixes to a
  private Community review queue. Only the exact approved snapshot becomes a
  Community entry; submission does not open the user's private library.
- Approved barcode product references are shared with signed-in users; new
  contributions and corrections stay private to their author and reviewing
  administrators until approval. Inventory, quantities and purchases stay
  personal. The existing private list is an administrator-imported runtime
  baseline, not a shipped seed; a generic installation starts empty. Real lists, owner
  PDFs, extracted content, addresses and credentials stay outside Git, images,
  releases, public examples and CI fixtures. Tests use invented/licensed inputs.
- Pattern conversion declares supported written and graphical formats before
  implementation. Preserve original assets, all size alternatives, repeats,
  source links and unresolved instructions. A diagram is not automatically a
  stitch chart. Model output remains a reviewable draft; incomplete conversions
  cannot be labelled verified instructions. A remote provider is never required
  for ordinary reading, and transferring content requires explicit consent.
- Conversion provider choice includes local and hosted endpoints with explicitly
  tested capabilities, direct OpenAI and native Claude, and separate optional
  local OCR extraction. API credentials are distinct from consumer chat
  subscriptions. Administrators can explicitly install a reviewed OCR model
  with clear license, size, hardware and integrity information; weights stay out
  of source, the base image and ordinary library backups. No automatic remote
  fallback. ST-102 defines the bounded supported install path.
  Local LLM connections and use are restricted to operators (active application
  administrators), including shared local connections and the older recognition
  path. Regular members can choose their own or shared hosted providers.
  Hosted-model usage and estimated costs are visible per job/person with budget
  controls and honest unknowns; estimates are distinct from provider invoices.
  ST-102 also covers a tested Ollama path and prioritises existing PDF text and
  practical conventional OCR before heavier optional models. New extraction
  paths need supported-case evidence, not a claim of universal recognition.
## After 0.1.0

ST-301/ST-302 and ST-106 are deferred by the owner. No later version number is
assigned yet. Neither workflow blocks 0.1.0. Their eventual deliverables retain
these boundaries:

- 3D must include an actual usable viewer and a tested supported conversion
  path, not only an engine evaluation. It may reject unsupported constructions
  with diagnostics and preserve source data. A rendered model is not proof of
  crochet correctness or a physically validated garment. General simulation and
  arbitrary pattern-to-model reconstruction remain research unless separately
  proven and accepted.
- The iPhone deliverable includes project/build artifacts and server-URL setup.
  Simulator/build success does not establish physical camera, offline or signing
  success. Apple account/device provisioning is an explicit delivery dependency,
  not grounds to claim an uninstalled app works on a phone. Existing mobile-web
  and PWA checks remain part of 0.1.0; a packaged client is a separate deliverable.

MCP, extra provider discovery adapters, voice input, full structured authoring,
general image-to-chart generation, generated artwork and full physical simulation
remain later work except for a narrowly reviewed dependency needed by a row above.

## Version and release gates

Use SemVer for the product; migration/schema/export versions remain separate.
Work toward 0.1.0 using clearly identified development/prerelease builds. Final
Git tag `v0.1.0`, container tag `0.1.0`, app identity and release notes must name
the same reviewed source and tested image. Publish the exact tested digest;
never rebuild a different artifact merely to promote it. Retain commit tags and
digest pinning. An already published version is immutable.

Fixes after release use 0.1.1; subsequent feature releases use 0.2.0 and later.
Document any pre-1.0 compatibility or migration changes. Do not retag the earlier
interim image as 0.1.0, rewrite old history for versioning, or generate releases
from every in-progress commit. Release automation follows reviewed release intent.

Each implementation is reviewed before finalization. No production installation,
public routing change or final release publication is implied by a progress reply.
Keep the approved handoff active, request updates for slow work, and resolve
actual credential/device dependencies without inventing completion.

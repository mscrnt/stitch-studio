# Stitch Studio architecture

Status: approved engineering direction, 2026-12-15. Product requirements are in
[docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md). Implementation status is tracked in
[ROADMAP.md](ROADMAP.md) and [docs/RELEASE_READINESS.md](docs/RELEASE_READINESS.md).

## Current release direction

The owner-expanded first named release is 0.1.0; see
[RELEASE_PLAN.md](docs/RELEASE_PLAN.md). The private ownership and access rules
below supersede older household-sharing defaults. Optional conversion engines
remain optional at runtime. Native reading and written/chart conversion remain
in 0.1.0; 3D conversion/viewing/export and the packaged iPhone client are now
deferred by the owner until after 0.1.0 (ADR-020). Earlier P0/P1 scheduling is
historical where the release plan changes it.

## ADR-001: foundation and deployment

Adopt the MIT-licensed [ZeetLex/knitting-library](https://github.com/ZeetLex/knitting-library)
at commit `86eb5ee58ceaee98a5e48274c916bf1bead776bb`. Retain its FastAPI application,
React/Vite frontend, SQLite database, PDF viewer, local fonts, authentication,
pattern assets and inventory modules. Preserve its license and provenance.
[Candidate review](docs/UPSTREAM_REVIEW.md) records alternatives and known gaps.
This is a source-based selection; ST-001 must establish buildability and baseline
behavior before we treat inherited features as working.

One production container serves the compiled frontend and API on port 8080.
One SQLite database and all irreplaceable assets/configuration/backups live under
`/data`, mapped from `/mnt/user/appdata/stitch-studio`. Put logs under `/data/logs`.
No PostgreSQL, Redis, bundled model, GPU requirement, privileged mode or Docker
socket. Use a lightweight in-process worker backed by persisted jobs when needed.
Keep runtime non-root; support an explicitly documented numeric UID/GID.

Retain working JavaScript/CSS rather than rewriting the upstream frontend. Add
TypeScript for new substantial frontend domain modules, with incremental tooling.
Do not replace the database access layer merely to introduce an ORM. Isolate new
domain services from the upstream compatibility facades and service wiring.

## ADR-002: project identity and durable progress

Patterns, immutable revisions and projects are distinct identities. A project pins
one revision. Reuse/extend upstream `project_sessions` as project identity rather
than maintaining two competing project systems; migrate legacy records with
stable IDs. Multiple simultaneous projects may reference the same revision.
Progress, counters, notes, timer and resume position belong to project ID, not
the `(recipe_id, user_id)` key used by the inherited viewer/tools tables.

Use ordered, recorded SQLite migrations, foreign keys on every connection,
transactions and appropriate indexes. Back up before migrations. Do not grow
per-connection DDL for new features. Keep original assets immutable and separate
from extracted text, interpretations and edited revisions.

Counter changes are events with client-generated unique IDs, unique per user and
project. Apply the event and resulting state in one transaction; replay returns
the existing result. Undo references an event; redo has explicit semantics.
Use server revisions for conflict detection, not device clocks. Offline clients
persist pending events and active-project assets in IndexedDB/service-worker
storage. Sync retries must never duplicate counts. Conflicts are visible and
recoverable. Logout separates/clears user-specific offline data.

## ADR-003: privacy and correctness

Require household authentication; preserve cookie/CSRF protection and enforce
authorization in backend services. New projects and private assets require
explicit access rules. No default passwords, telemetry, automatic external
pattern transmission or secrets in frontend assets. Private deployment is the
default. Incomplete AI/MCP/QA/3D functionality stays disabled and hidden.

Inventory reservation, estimated use and measured consumption are separate
transactions. Starting a project must not silently consume stock. Reject invalid
or oversubscribed stock changes; use fixed units/decimal quantities, not binary
floating-point money or silent clamping of shortages.

Backups use SQLite's backup API plus a consistent asset snapshot/manifest.
Restoration validates a staged archive before changing live data, preserves a
recovery backup, and is proven against a disposable installation. Ordinary
copying of a live WAL database is not an accepted backup implementation.

## ADR-004: optional engines and canonical representation

Keep P0 independent of AI and experimental engines. P1 introduces a versioned
canonical pattern representation: source spans, sections/components, stitch
operations and placement, consumed/produced counts, repeats/connectivity,
colors, loop/turn/round semantics, assembly, gauge/dimensions and explicit unknown
operations. Never discard unsupported instructions or label partial parsing valid.

Adapters declare supported operations, input/output schema versions, resource
limits, diagnostics and cancellation. Domain code does not depend on an engine's
private structures. Persist long jobs with progress and structured failures.
Use deterministic validation and calculations; optional AI only proposes drafts.
Corrections create revisions and cannot replace an active/published revision
without approval. Physical records alone may confer Human Verified status.

Official MCP SDK and authenticated Streamable HTTP are the P1 direction; tools
call the same authorized services as the UI. No arbitrary shell/filesystem tools.
Provider endpoints are configurable; local/private endpoint policy is distinct
from untrusted public-URL importing. No automatic uploads of private content.

GPL engines require a component/distribution licensing review before inclusion;
process separation is not a licensing exemption. AmiGo's noncommercial license
is a separate approval gate. No engine is bundled by this ADR.

## Release gates

P0 comes first: useful library, independent projects, workbench/offline recovery,
inventory, authentication, backups and Unraid packaging. Aim for December 25,
2026; record gaps honestly rather than trade away integrity or security. A release
requires actual browser, persistence, restore and container evidence. Deployment
to the owner's host, publication, push and final acceptance require owner action
or explicit authorization.

## ADR-005: ST-002 project and progress contract

Extend upstream `project_sessions` into the single project identity; retain its
existing IDs and links. Add explicit planned/active/paused/completed/abandoned/
frogged status and immutable pattern revision references. New focused project
services/routes own this behavior; legacy start/status routes delegate or remain
explicit compatibility surfaces, not a second project database. New projects
never consume stock automatically.

An initial revision is a versioned metadata/source-asset snapshot with hashes and
immutable bytes under `/data`. It is not the P1 canonical stitch representation.
New projects may select an existing revision or capture the current source as a
new snapshot. Identical source snapshots can be reused. Pattern changes cannot
alter old snapshots, and project revision IDs are not silently changed by PATCH.
Project asset routes authorize access and resolve only recorded opaque assets.

Project-scoped counters are persisted event operations, not whole tools-JSON
overwrites. Unique event IDs and immutable request fingerprints provide retry
idempotency inside the same transaction as the counter projection. Undo/redo
append records referencing an eligible prior delta, with exactly-once state
transitions. Reject mismatched ID reuse and invalid reversals. Return current
server state/revision so a retry cannot roll the UI backward. This backend
contract supports the later offline queue; ST-002 does not claim offline delivery.

Reading position and notes are project-scoped and use server-issued revisions
for conflict detection. Metadata saves cannot overwrite counter history. Scope
client caches/resume keys to user and project; ignore stale asynchronous responses
after switching projects. Home Continue Project selects the exact project.

Run ordered/checksummed project migrations once at startup, with a consistent
database recovery snapshot before upgrading an existing database. Retain legacy
source tables and original assets. A legacy pattern/user tools blob is assigned
only to its attributable current project, never copied as fabricated history to
all past projects. Report ambiguity and retain original data. Historical revision
content cannot be inferred: label snapshots captured during migration honestly.
Failure/retry must preserve the old database and originals.

## ADR-006: offline project boundary and recovery

ST-003 adds an opt-in "Keep offline" action for individual authenticated projects.
Download their pinned assets and scoped state; show readiness only after the
download and durable storage complete. Do not copy the whole household library.
The service worker caches a versioned public application shell; private project
data, assets, pending events and drafts use IndexedDB scoped to user/project/
revision. Never cache authentication, admin, export or arbitrary API responses.
Reusing Cache Storage for private assets requires an explicitly reviewed equivalent
isolation/purge design; IndexedDB is the default. No new server or model service.

Reopening offline may resume the last locally retained identity and its downloaded
projects, clearly marked offline; this is local access, not a successful server
authentication. Explain that offline copies are readable by someone using the
same browser profile. Do not store credentials or invent an encrypted offline
login. Explicit sign-out removes private offline copies and identity, after an
unsent-work decision; session expiry instead pauses sync and preserves scoped
work for that same user to reauthenticate. Another account never receives it.
On reconnect, validate current server identity before any replay. Explicit
401/403 responses are authentication failures, not network outages to hide with
cached API results. Server deletion/revocation stops replay and is shown honestly.

One durable outbox records stable client event IDs before delivery. Acknowledge
local durability only after the transaction succeeds, and server save only after
the server accepts. Preserve existing exactly-once event/undo contracts and
version-checked notes/position conflicts. Transfer legacy localStorage queue/drafts
without changing event IDs or deleting the old copy before durable migration.
Multiple tabs, retries, dropped responses, reloads and client upgrades must not
lose work or duplicate effects. Coordinate tabs and user/logout generations so
old requests cannot restore purged data. Worker activation cannot silently reload
an active workbench or discard queued work.

Offline storage can fail or be evicted; it is not a backup. Surface quota, blocked
storage and partial downloads; do not call memory-only work durable. Request
persistent storage when supported, report denial honestly, and allow removal of
downloaded copies with an explicit decision before discarding unsent work. Sync
on foreground reconnect without requiring Background Sync support. HTTPS is
required outside trustworthy loopback origins; ordinary LAN HTTP retains online
mode with a clear capability explanation. Never suggest disabling browser checks.

Browser constraints verified 2026-12-15 against MDN:
[service worker secure contexts](https://developer.mozilla.org/en-US/docs/Web/API/Service_Worker_API)
and [storage quotas/persistence](https://developer.mozilla.org/en-US/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria).
Unraid HTTPS/reverse-proxy deployment guidance remains a release deliverable.

## ADR-007: household stock and project material transactions

Retain inherited yarn/colour catalogue and inventory item IDs. Extend lots with
explicit quantity units and structured label/storage metadata; do not invent
weights or lengths from historical free text. Inventory is shared household
stock, visible/manageable to authenticated members as before. Project material
allocations and notes remain owner-scoped, including against administrators;
shared stock views expose aggregate reserved/available amounts without leaking
other people's project details. Finer role administration remains ST-006.

Represent quantities as bounded scaled integers with three decimal places and an
explicit base unit (g, m, skein or each); each counts must be whole. API quantities
use decimal strings. Conversions require explicit known label measurements and
cannot silently mix dimensions or dye lots. Unit changes on a used lot require
a new lot, not reinterpretation of its history. Store monetary values as exact
minor-unit integers with explicit currency, retaining historical text separately
where unparseable. Never silently combine currencies or parse ambiguous prices.

Maintain append-only stock movements and a transactional balance projection.
Reservations allocate availability but do not reduce physical stock. Available
equals on-hand minus active reservations and cannot be negative. Consumption
explicitly reduces physical stock and, when used, the project's own reservation
in the same transaction; it cannot spend another project's allocation. Record
actor, operation ID/fingerprint, project linkage where authorized, reason and
units. Identical retries apply once; mismatched ID reuse conflicts. Corrections
append compensating movements, with exactly-once reversal semantics.

Release unused allocations when a project enters a terminal state or is deleted,
as one transaction with that transition. Pausing preserves them. Explain this in
the UI; frogging never automatically puts yarn back into stock. Keep consumption
history when projects or catalogue items are archived. Reject removing referenced
catalogue records or lots with active holds; archive spent/history-bearing lots.
All compatibility routes must obey the same services/invariants, including legacy
admin project maintenance and stock adjustment. No reset/negative clamping.

Add ordered migration v0002 (leave released v0001 unchanged), with the existing
whole-startup transaction/recovery snapshot behavior. Preserve original rows/logs
and migrate whole legacy stock quantities exactly into their disclosed units.
Negative/ambiguous historical records require a visible reconciliation report;
do not silently repair or discard them. Old quantity fields cannot remain a
competing authority; document and adapt compatibility surfaces truthfully.

Shopping lists track intended purchases and explicit estimates, not stock changes.
Receipt, reservation, consumption and returns are separate actions. Calculators
use declared inputs and deterministic arithmetic; estimates state assumptions and
never change inventory automatically. Inventory writes are online-only in ST-004;
preserve ST-003 offline project workflows and pending progress unchanged.

## ADR-008: library originals, derived content and portable exports

ST-005 extends the existing household pattern library, project revisions and
asset store; it does not introduce a parallel pattern/project database. Preserve
existing authenticated library visibility and enforce owner-only project data,
including against administrator access through ordinary export routes.

Record imported originals as immutable assets with stable identity, original
filename/media type, byte hash, order and source attribution. Preserve exact PDF,
image and text/Markdown bytes. Website imports retain their bounded response as
source evidence separately from the selected plain text/Markdown representation.
Never serve original HTML as an active same-origin document. For legacy records,
snapshot only what is available and disclose that earlier versions are unknown.

Mutable descriptions, searchable extracted text, rendered pages, thumbnails and
editable interpretations are derived content, separate from originals. Editing
content creates a new revision; preserve earlier source and interpreted content.
Extend existing revision fingerprints/assets to include text and provenance as
needed. Existing projects remain on their pinned revisions, including offline
copies; an edit or export must not replace project files or reset progress.
Display plain text/Markdown in the library and project workbench with safe links
and no active HTML or remote resource loading. Keep the existing PDF/image reader.

New imports use staged validation and explicit confirmation before publication;
duplicate detection offers a choice and cannot silently overwrite another pattern.
Reuse the reviewed public outbound fetcher for website/file imports, with explicit
bounded limits and redirect/type checks. Public pattern page extraction must
preview selected content/source; blocked or unsupported sites explain upload or
paste alternatives. No retailer cookies, login/payment bypass, remote script
execution or private-pattern transmission. Site-specific authenticated connectors
remain later work. Image-only scans remain readable originals, with text marked
unavailable unless actually extracted; OCR and semantic crochet parsing are not
implied by full-text search or exports.

Keep a rebuildable full-text index of authorized pattern metadata and available
text. Do not index private project notes into household library search. Retain
source/extraction status and revise the index when content changes.

Ordinary user exports are separate from administrator recovery backups: original
bytes, available text/Markdown, printable PDF and a documented versioned JSON/ZIP
package for supported pattern revisions and the caller's selected projects.
Export original and derived representations with explicit labels, hashes and
source/revision metadata. Include only authorized assets and project fields;
never the household database, other users' private progress, password hashes,
session/reset tokens, configuration or credentials. Scans do not magically become
text or structured crochet instructions. Exporting does not mutate revisions,
stock, project progress or offline pending work. Full backup/restore remains
ST-006, including stock pictures and strict preview-expiry follow-ups.

## ADR-009: household recovery and consistent backups

ST-006 reuses existing accounts, sessions and administrator screens. One shared
new-password policy applies to setup/create/change/reset/local recovery (retain
setup's minimum of 12 characters; accept existing passwords at login until they
are changed). Handle the password hash's UTF-8 byte limit explicitly without
silent truncation. Never retain or log plaintext temporary credentials.

P0 recovery does not require SMTP. An administrator issues a temporary credential
or expiring single-use reset grant, revokes the target's existing normal/challenge
sessions and older reset grants, and requires a new permanent password before
ordinary authenticated API/file access resumes. Audit actor/target/action without
secrets. Password change and account disablement also revoke applicable sessions;
last-admin protections and a local-server recovery CLI prevent accidental lockout.
Do not turn an anonymous forgot-password request into a password change. Optional
SMTP recovery remains ST-105; inherited unsafe flows must be disabled/replaced
rather than left reachable behind a hidden screen.

Authentication/authorization is enforced in services and all compatibility paths.
Shared library/inventory remains household-visible; projects, offline work and
staged imports retain their existing user boundaries. A revoked server session
cannot synchronize until the same user reauthenticates and completes any required
password change. Existing offline copies cannot be remotely erased; do not claim
that server revocation removes data already on another browser profile.

Verified recovery backups are separate from ordinary user exports. Capture one
SQLite backup-API snapshot and every referenced irreplaceable asset under a
reviewed consistency boundary shared with asset writers/deleters. Include exact
originals, pinned revision blobs, legacy pattern files, yarn/stock pictures and
branding plus persisted domain/settings data. Manifest schema/version, sizes and
hashes identify the snapshot; temporary work/logs and recursive prior backups are
excluded. Account hashes/TOTP/settings can make these archives sensitive: only
administrators manage/download them. Never include host .env/.secrets, agent
runtime or external service connection-session files. Document exact contents.

Manual and scheduled local backups use the same bounded streaming implementation,
with persisted configuration/retention and honest success/failure status. Retention
runs only after success and affects only validated managed backup entries.

P0 restore is an explicit offline CLI into a fresh empty data directory/volume,
with an administrator validation/preview UI and clear cutover instructions. A
restore validates a staged archive, database integrity/schema, entry paths/types,
limits and all asset hashes before producing a ready target. Reject a populated
or live target; do not implement a partly atomic in-place replacement. The old
volume and a verified pre-cutover backup remain the recovery copy until the owner
accepts the restored installation. On failure, the original installation is
untouched and an incomplete new target is not presented as ready. Boot the new
installation in isolation, invalidate restored sessions/challenges/reset grants,
and require sign-in; document intentional exclusions requiring reconfiguration.
Target-location changes and real restore/deployment still require owner approval.

## ADR-010: packaging and recovery execution contract

ST-007 packages the existing P0 application for a single Linux container and
Unraid. Exactly one server process owns in-process asset locks and backup
coordination; environment worker overrides cannot silently create independent
workers. Keep non-root execution from the first process, an explicit numeric
UID:GID, read-only image and persistent /data. Never auto-chown existing host
storage or add no-op PUID/PGID options. Supply real timezone support with the
schedule/time semantics documented.

A managed full backup restored through the offline CLI into fresh empty storage
is the supported complete recovery/update fallback. Database-only migration
snapshots are diagnostic aids, not a replacement for the matching assets or
restore identity handshake. The tested ST-006 restore creates a fresh random
library identity, makes cached server revisions comparable only within it,
preserves pending operation IDs and requires decisions for differing drafts.
Keep the old installation/image and downloaded backup until owner acceptance;
never run two application versions against one writable volume.

Local builds/image-save/load are truthful installation options while there is
no published registry. The Unraid XML must match actual container behavior,
with notice/source distribution material for the shipped image. Configure the
public reverse proxy only after operator authorization; ST-007 prepares
instructions and disposable proxy tests, not real public routing. Native iPhone
packaging remains ST-106 with a configurable HTTPS server URL. Detailed package
acceptance and platform limits are in docs/DEPLOYMENT.md and docs/RELEASE_READINESS.md.

## ADR-011: project privacy and independent release work

ST-008's verified preflight exposes an inherited compatibility exception:
legacy pattern/session screens let administrators browse and mutate other
people's project metadata while the new project APIs are owner-only. Close
that exception. Private project records and individual project statistics are
owner-scoped for every role, including administrators. Shared pattern/stock
metrics remain shared and clearly labelled; only anonymous usage information
needed to explain a pattern deletion refusal may cross that boundary. Do not
show individual activity rankings or count private unconfirmed imports in
household statistics. Preserve account administration/recovery and explicitly
authorized managed backups; ordinary browsing is a different capability.

Use actual project statuses consistently across compatibility and new screens.
Dirty forms cannot silently discard typed work; keyboard focus, contrast and
phone controls are release requirements, not optional polish.

ST-007's functional packaging revision 2 has passed independent review for its
code/doc corrections, but its source/license collection still needs the owner's
explicit authorization after an automatic rejection. Do not bypass it or mark
the ticket/release complete. To continue independent authorized work, ST-008 may
proceed atop the preserved ST-007-r2 working snapshot on main at 5501070, before
the packaging commit. This supersedes commit-first sequencing in the earlier
ST-008 planning. Codex saved the complete baseline and source archive outside
the repository; Claude must preserve the packaging changes,
disclose overlap, and submit a snapshot delta plus the Git-base diff. No commit
is requested until the combined reviewed state receives a specific finalization
assignment. Owner acceptance, production changes and publishing stay separate.
A verified local scanner/public database is normal authorized QA; the denied
source collector remains a distinct pending permission.

Subsequent resolution: the owner explicitly authorized that collector, it ran
through an allowed normal permission prompt, and source/notice corrections were
reviewed in ST-008 revision 3. The combined ST-007/ST-008 local commit 87c74ba
was independently verified against all 916 approved file hashes. Distribution
limitations and owner release approval remain separate from implementation.

## ADR-012: curated Community and personal pattern adoptions

ST-008A adds a local, authenticated Community catalog and an explicit Add to my
library action. It is not a public social network, federation service or retail
scraper. The existing household pattern collection keeps its IDs, access and
behavior. Previously confirmed uploads remain household patterns; this ticket
does not silently privatize them or make all future imports personal.

There are three distinct concepts: shared household patterns, curated Community
entries with immutable versions, and a person's independent adopted pattern.
Keep catalog entry/version/provenance records separate from ordinary recipes.
Adoption materializes a normal recipe and immutable revision through existing
library services, with an explicit personal owner. Do not use an unconfirmed
import as a permanent ownership flag or expose catalog originals as ordinary
shared recipes. A reader can preview the catalog without adopting it.

Store the catalog in the same SQLite database; use the existing content-addressed
revision store if assets are needed. Include catalog references in backup
validation/capture and cleanup. The first shipped collection is original text
content with local previews; it does not need a new asset directory, remote
requests or fetched imagery. Migrate additively after v0005, preserving all
released migration files/checksums and existing household/project records.

Personal adoptions are visible/editable only by their owner, including when the
other reader is an administrator. Apply a common policy to list/search/results,
counts, direct paths, request-body IDs, bulk actions, compatibility/review/chart
routes, exports, labels and background work. An inaccessible pattern must look
missing and cannot leak its title, body, assets or private-label names through
shared lists/logs/statistics. Validate all IDs before a bulk write. Existing
staged-import privacy and project ownership remain in force. Explicit managed
administrator backups may still contain all household data, as documented;
ordinary browsing and bulk maintenance do not gain that capability. Refuse
account deletion while its personal patterns remain rather than reclassifying
or orphaning them. Do not let global label removal edit somebody else's copy.

Adoption is atomic, durable and idempotent per person and entry, even for two
windows and a lost reply. Keep entry ID, adopted version and attribution with
the copy. Edits and projects belong to that independent copy; catalog updates,
other adoptions or administrator edits never replace them. Keep the version used
by existing projects immutable. A later catalog version may be previewed with
its version difference; automatic updating/merging of personal copies is outside
this slice. Deleting a personal copy follows existing in-use refusal rules.
An explicit later Add may create a new copy after deletion; replaying a previous
adoption operation cannot silently recreate it.

Administrators create/edit/publish/archive curated entries through this server.
Edits publish new immutable versions with concurrency protection. Archival hides
future discovery/adoption without invalidating existing copies or provenance.
Stable shipped entry IDs/versions are seeded once; restart, upgrade and restore
must preserve admin edits/archive decisions and avoid duplicate entries/copies.
Content provenance and redistribution terms travel with previews, copies,
supported exports and backups. The starter patterns use newly written wording
under the repository's MIT terms; they contain no owner files or scraped text.
They are English, US crochet terminology, and explicitly not physically tested.
Interface localization does not imply translated pattern content. ST-107 social
features and ST-108 private yarn-reference data remain outside this boundary.

Review clarification: when a later app supplies a newer version, an untouched,
unarchived shipped catalog entry may advance to that version automatically.
Once an administrator authors a version, later shipped content waits instead;
archival is always preserved. This changes the catalog default only, never a
person's adopted copy or pinned project. The common label policy must preserve
other people's private waiting imports as well as their personal adoptions.

## ADR-013: private project records and durable working time

ST-009A extends an existing project, not its pinned pattern revision. Parts,
reminders, work intervals and progress photos belong to that project's owner;
administrators get the ordinary missing response. Use focused project-domain
services and an additive v0007 migration, keeping v0001-v0006 unchanged. Existing
project IDs, statuses, counter events, notes and source fingerprints keep their
meaning. Do not add a cloud service, inference dependency or second database.

Parts and reminders use stable IDs and versioned mutations with durable request
identity. Repeating completion or dismissal sets the intended state once; it is
not an unguarded toggle. Retain unsent work before sending, scope it by person
and library, and surface genuine stale conflicts without losing either version.
The same person's intentional durable replay can survive a new sign-in; an old
confirmation, transient callback or another person's work cannot. Reuse the
existing local store, sync/error handling and owner/library headers, with a
compatible device-store upgrade if needed.

The timer measures explicitly requested elapsed work, not input activity. A
running interval and its stable ID are recorded locally before the UI claims
durability. Coordinate this owner's same-project timer across windows of one
browser. Completed intervals are idempotently recorded and can be deliberately
corrected/removed with a recoverable history. Do not double-count overlapping
intervals for a project; document the authoritative total and provisional local
time separately. A backward/discontinuous clock or untrustworthy recovered run
must be shown for review, not silently turned into invented or negative time.
Restarts, offline work, sign-in expiry and restored-library identity need explicit
semantics and tests. Ended sign-in pauses the transient run while preserving
its legitimate recorded/unsent work. No old run is silently restarted after a
context switch. A running local interval not yet sent is not claimed to be in a
server backup. No background activity monitoring or cross-account timer exists.

Progress photos are bounded, validated, redrawn locally with location metadata
removed, and served only through the owning project. Store their immutable bytes
in the existing content-addressed revision blob store with separate project-photo
references; do not add them to the immutable pattern revision. Use the LIBRARY
asset lock before the database transaction, durably promote bytes, and delete
unreferenced files only after commit under the same lock. Reference validation,
garbage collection, project deletion, backup capture/preview/restore and project
ZIP export must include these references. Older backups without the new tables
must remain readable; table-aware validation precedes the normal upgrade.
Pattern-only exports never acquire project records or photographs.

Photo addition may require a connection in this slice, with that stated before
selection. Never label an unpersisted upload as queued or saved. The owner can
choose to keep existing project photos offline with a size estimate; selected
photos must actually be stored and hash-checked before that state is claimed.
New server photos are not silently prefetched as large background downloads;
show what needs refreshing and what was not kept. Local copies remain private
and follow the existing sign-out purge/restore boundary.

Reminders are in-app project records with explicit due times, UTC storage and
local display, completion/dismissal and an owner-only upcoming view. No email,
push or microphone permission is implied. Explain how parts supply the displayed
completion fraction without guessing progress from photos or arbitrary PDFs.
Account deletion, private activity logs and all auxiliary APIs retain the same
ownership policy. Implementation choices within this contract are proposed in
the first UPDATE; an incompatible architecture change needs Codex review.

## ADR-014: personal resources and explicit publication

ST-009C supersedes household sharing in ADR-007/008/009/012. New patterns,
yarns, colours, lots, purchases, tools, shopping rows, photos, drafts and operation
records have authenticated owners. Keep existing project and adopted-pattern
owners. A single visibility service must govern lists, direct and body IDs,
assets, background jobs, exports, counts, barcode suggestions and cleanup.
Another administrator's normal app access is subject to the same ownership
rules as a member. Managed full-installation recovery backups remain a separate
privileged operation, not a personal export or a browse-all feature.

Use an additive numbered migration; do not change released migration files.
Preserve stable IDs, immutable revisions, project pins, balances and ledger
history. Reuse pattern_owners and existing visibility/domain services. Concrete
owner columns/mapping tables, constraints and API projections are proposed in
Claude's first UPDATE against the actual schema, then implemented within this
contract. Owner fields are server-assigned. Cross-owner or mixed-owner writes
must fail before any side effect. Hidden objects answer as unknown ones.

Recorded unambiguous owners survive upgrades. Ambiguous legacy household rows
are quarantined with their connected dependencies, never made shared by default,
assigned to the first signer-in, assigned silently to an administrator or copied
to every user. Preserve private pinned project snapshots without exposing a
different person's original. A validated offline recovery command operates from
an explicit owner mapping, with backup, dry run, count/ID-only reporting and one
transaction. Normal app endpoints cannot browse quarantine. Existing full
backups must restore and upgrade coherently, including ambiguous old data.

ST-107 later adds explicit, revocable grants and public content projections;
following, a Public photo, moderation or an administrator role never implicitly
grants library, inventory or private-project access. Community catalog versions
are shared under separate curation rules; adopted copies belong to their users.
ST-110 independently governs anonymous browsing, anonymous Community visibility
and open/invited/pending registration. These controls default to private access
and invitations. Delayed reads/writes and offline replay preserve person, library
and Visit boundaries. Resource ownership is enforced in the backend regardless
of UI visibility or future client implementation.

## ADR-015: first named release and immutable artifact identity

The owner-expanded 0.1.0 scope is [RELEASE_PLAN.md](docs/RELEASE_PLAN.md).
Product SemVer has one canonical root VERSION file propagated to UI, API, frontend package
metadata, OCI metadata and release automation. Development builds identify
themselves as prereleases; final 0.1.0 is reserved for the accepted complete
scope. Schema/migration/export versions are independent. Immutable Git/container
release tags map to reviewed commits and exact tested image digests. Promotion
does not rebuild and silently replace the tested artifact. Keep commit-based
tags, complete corresponding sources/notices and digest-pinned deployment.
ST-111 starts at 0.1.0-dev.1. A future final candidate must already carry its
intended 0.1.0 metadata before artifact verification; promotion publishes that
tested artifact without changing its bytes. Development commit builds do not
claim final release, and named version tags require explicit release intent.
No historical rewrite, automatic release of unfinished slices or production
installation is required to establish versioning.

## ADR-016: shared product references with moderated contributions

The owner clarified ST-108: approved barcode product references are accessible
to all signed-in users on the installation. They are a deliberate shared catalog,
separate from private yarn ownership, stock, purchases, tools and scan drafts.
The existing private input list supplies a reviewed administrator runtime import,
never shipped seed data. A generic installation starts with no owner-specific
catalog. This supersedes the earlier per-user reference design, not personal
inventory isolation in ADR-014.

Users explicitly submit selected descriptive fields as a new entry or correction.
Pending submissions are visible only to the contributor and reviewing admins.
That limited moderation access is part of submission, not permission to browse
the contributor's private inventory. Lookup uses approved revisions only, after
checking the requester's own stash; another person's stash or private submission
never becomes a barcode match. Guest access to the reference is not implied.

Explicit administrator approval atomically creates or revises a catalog entry.
Corrections leave the current approved revision active until approval. Normalize
barcode identity, prevent duplicate/stale approvals, preserve review provenance
and enforce idempotency. Review, imports and lookups never affect stock balances.
Approved product projections exclude private account and inventory metadata.
Managed backups preserve catalog and moderation integrity. Public code, images,
release artifacts and fixtures contain no actual owner catalog rows or raw input.
ST-108 implements this separately after ST-009C; it does not widen current
private inventory or resource endpoints.

## ADR-017: attributed remixes and explicit Community submissions

ST-146 simplifies the presentation of these decisions. A person explicitly
presses Share or Send to Community after a short reminder about permission to
share. For an owned pattern with no inherited terms, the latter records their
permission statement using the existing permitted basis. Defaults credit the
saved designer or say Shared by the username, preserve original creator terms,
and grant no remix rights. Custom permissions, terms and the detailed preview
remain available under More options. Existing inherited restrictions, backend
snapshot checks and moderator approval still apply. Bulk submission is a set of
independent existing requests with per-item outcomes and stable retry keys.

ST-112 adds first-class remixes as independent private pattern identities with
their own revisions, not edits to parent patterns or adopted copies. Capture
the exact immutable parent version, attribution, permission/terms and derivation
chain; later source edits do not rewrite the fork. Preserve original credit and
add the remixer's chosen credit/change notes. Shared-pattern view permission is
distinct from copy, derivative and republication permission; source terms bound
all of them. Unknown rights require an explicit decision, not inferred consent.

Community submission is an explicit owner action that grants curators access
only to a selected immutable content/metadata snapshot. Pending content stays
private to submitter and reviewers. Library edits after submission cannot change
reviewed bytes; publish only the approved revision under the existing stable
Community/version system. An independent remix gets a separate Community entry,
not control over its parent. Retain attribution/terms in previews and supported
exports. Public lineage must not expose private source routes, account metadata
or project assets; blocked publication retains the private draft and explanation.

Enforce fork/submission/review idempotency and stale version checks in backend
services. Preserve lineage, review states, source references and isolation across
backups, account/asset cleanup, Visit changes and share withdrawal. Already
permitted independent copies have the same honest revocation limits as ST-107.
This follows ownership/access/sharing work and does not expand ST-009C now.

## ADR-018: admission and optional public browsing

ST-110 extends the existing accounts and Community services in the same app and
database. Existing accounts keep their admission, disabled state, passwords,
roles and private resources. Server policy has three independent controls:
allow_guest_browsing=false, community_visible_to_guests=false and
registration_mode=invite_only by default. Other modes are open and
approval_required. Changes to new admissions never silently disable existing
accounts or approve pending ones. Policy mutations require a current active
administrator, concurrency checks and an audit of policy fields without secrets.

Registration creates only ordinary members. Open registration activates an
eligible new account; approval-required creates a pending account with no member
session or access until explicit administrator approval. Invitations are explicit
prior admission approval, expiring/revocable/single-use and stored hashed. An
administrator can copy the once-shown link/code without SMTP. Define pending
applicant status through a separate scoped opaque receipt or equally private
flow; never issue a member session merely to show pending/rejected status.
Bootstrap remains the existing first-administrator flow, protected against races;
signup cannot become that flow or lock setup out by making the first member.

Use additive v0009 if the actual baseline confirms v0008 is latest. Store new
admission state independently from ordinary account disable/enable. All session,
query-token, challenge and legacy auth paths must enforce active admission.
Approve/reject, invite redemption, revocation and mode changes are rechecked in
one transaction before membership/session side effects. Preserve last-admin,
password recovery, 2FA, CSRF, rate limits and person/library/Visit boundaries.

Public routes expose deliberately allowlisted projections, not synthetic members
or bypasses into private APIs. ST-110 initially delivers published Community
browse/preview only when both guest flags are on; drafts and archived entries
remain unknown. Approved signed-in members retain their Community access.
Adoption always requires active membership. Public profiles/posts arrive in
ST-107 and will also require author-selected Public plus server-enabled guests;
no social feed or placeholder publication is implied by ST-110.

The public frontend must be able to browse the permitted catalog before sign-in,
while private library/projects/stash and another account's offline copies remain
inaccessible. Policy settings expose only the minimal signup/public-page values.
Recheck visibility on each public read including conditional/media responses;
use cache controls that support withdrawal. Do not prefetch private content or
promise deletion of previously downloaded bytes. Keep identity/health/setup/login
and eligible enrollment reachable independently of guest-data browsing policy.

Managed restore preserves admission/policy history but invalidates outstanding
invitation/applicant grants so an old backup cannot resurrect redeemed access.
Include old-backup upgrades, failed/crashed migration and grants/review replay in
evidence. Public names never include applicant lists, emails, private counts,
raw invitation secrets, draft data or personal resource metadata. This slice
uses invented identities and disposable environments; SMTP/social/moderated
catalog/remixes and production installation stay in their own steps.

## ADR-019: mail verification before unrestricted signup activation

In response to the owner's question about SMTP for self-registration, the release
policy requires working outgoing mail and verified mailbox ownership for open
signup. Merely configuring SMTP does not confirm the applicant controls an
address. ST-105 delivers this gate immediately after the current ST-110 admission
slice. ST-110's basic open-admission path is an intermediate implementation, not
the complete public registration contract for final 0.1.0.

Administrator-approved requests and administrator-issued invitations can remain
mail-free; those already have an explicit admission decision. Keep administrator
creation/reset usable without SMTP. Do not force existing or invited accounts
with no email to verify one merely because open enrollment is enabled. Unverified
addresses cannot become email recovery destinations. Mail outage blocks new open
admissions/delivery rather than granting active access or disabling existing users.

Verification is a separate, bounded, hashed, expiring one-use grant bound to the
exact account/address/action. Rate-limit registration and resending and preserve
admission/disabled/2FA/Visit checks. Establish password and mailbox control in the
same intended registration: a standalone email proof must not enable an earlier
attacker-chosen password. Verification does not automatically create a member
session. Preserve validated existing credentials when changing an established
account's email; a pending replacement is not its recovery address.

Use an explicitly configured public origin for links, protect tokens from logs/
referrers and keep credentials server-side. Managed restore invalidates pending
verification/recovery grants. Prove mailbox delivery with a disposable mail
fixture, failure, expiry/replay, account/address changes, mode changes and
registration/approval combinations. No real mail or credentials are needed to
finish the current ST-110 slice; complete the gate before release activation.

## ADR-020: defer 3D and the packaged iPhone client

The owner moved supported 3D conversion, viewing and exports (ST-301/ST-302)
and the configurable-server iPhone app (ST-106) until after 0.1.0. Preserve their
specified deliverables and dependencies in the backlog; no later version number
is assigned. They are no longer conditions for first-release acceptance or
production installation. Native pattern reading and reviewed written/chart
conversion (ST-101/ST-102), existing portable pattern exports and mobile-web/PWA
validation remain required. This changes scheduling, not claims of implementation
or authorization for a deployment. The canonical scope remains RELEASE_PLAN.md.

## ADR-021: verified mail identities and recovery boundaries

ST-105 builds on schema 9 and the existing mail/account services. Existing
accounts remain admitted; their stored addresses are not retroactively verified.
Distinguish open enrollment awaiting mailbox proof, administrator approval
requests, and established accounts adding/replacing a recovery address. Generic
approval, role changes, password resets and email edits cannot accidentally
activate unverified open enrollment. Administrator-issued invitations and
explicit approval requests retain their separate mail-free admission paths.
Open-enrollment completion rechecks the current registration policy; a stale
verification flow cannot bypass a later invitation/approval requirement.

Use one documented address comparison policy throughout. Preserve original
spelling, normalize domains consistently, and make no provider-specific alias
guesses. Enforce unique verified recovery ownership transactionally; legacy
duplicate unverified addresses do not become recovery identities. Unverified
attempts must not permanently reserve somebody else's mailbox. Proof of the
intended signup credentials, or a fresh-credential completion that revokes all
old pending credentials/grants, accompanies open-enrollment verification. An
established account's email replacement instead requires its existing account
authority and preserves the old verified recovery destination until completion.

Security mail uses a validated administrator-configured public origin, never a
request Host or untrusted forwarded origin. Use bounded TLS delivery with normal
certificate validation, write-only credentials and safe failures. A trusted
unencrypted local relay, if retained for compatibility, needs explicit setup and
clear limitations; never silently downgrade encrypted delivery. Public effective
signup availability must describe a disabled/unconfigured mail path truthfully.

Verification and recovery grants are random, hashed, purpose/account/address/
library-bound, expiring and one-use. A link opening/preview does not consume one;
secrets are removed from browser addresses and sent only in intended request
bodies. Apply account/address/client rate limits and bounded retry. Recovery
requests return generic feedback; a valid reset changes only the intended
password and revokes sessions/challenges and conflicting grants atomically,
preserves MFA, and requires normal sign-in afterward. Requesting recovery alone
does not revoke an account's working sessions or change its password.

Expire/revoke stale grants on relevant account, address and admission changes.
Managed backup copies contain neither usable grants nor mail credentials;
restore invalidates grants again while preserving member/approval decisions.
Keep administrator/CLI recovery available and preserve private unsent work with
the existing Visit and library separation. No real mail, credentials, public
routing or deployment is part of the implementation fixture evidence.

## ADR-022: incremental sharing and social delivery

ST-107 is delivered as three reviewed implementation slices to bound change and
verification cost. All three remain required for 0.1.0. ST-107A provides explicit
named-recipient inventory/tool/pattern shares, rights-aware independent copies
and revocation. ST-107B provides opt-in profiles, publication snapshots, timeline,
following, likes/comments and audiences. ST-107C adds blocking, reporting and
bounded moderation across both preceding slices. ST-112 follows the complete
social/sharing contract. A completed subtask is not acceptance of the parent.

In ST-107A all resources remain private through their existing owner-only APIs.
Shared data uses dedicated authenticated projections and asset routes, backed
by one grant/access policy. A grant names the owner, active recipient, selected
resource or fixed pattern revision, allowed fields, rights and current state.
Never broaden a private route to make a share work. No anonymous resource share
or account-wide collection grant is introduced in this first slice.

Recipient discovery uses an explicit shareable identity, not a general account
directory or disclosure of emails, admin roles and private login details. Propose
a usable exact-match opt-in handle/code in the first design update. The initial
identity is a sharing mechanism, not an implemented public profile or feed.
Display who receives access and exactly which fields/assets are included before
grant creation. No implication of quantity-changing, project, purchase, history
or unrelated-resource access follows from a read grant.

Viewing, independent copying, derivatives and republication are distinct rights.
An owner declaration cannot silently expand inherited source terms. A permitted
copy creates a new recipient-owned pattern with source revision, credit and
terms retained; retrying the same operation does not make another copy. View-
only content does not acquire a copy action. ST-112 will consume the derivative/
republication rights for actual remixes and submissions. Revocation stops future
shared reads and actions, including conditional/media reads, but cannot erase a
previously permitted independent copy or bytes already downloaded.

Shared work requires a connection until explicitly designed otherwise. Keep
existing private offline crafting unchanged. Reuse asset locks, immutable blobs,
database transactions, exports, reference cleanup and managed restore. Source
deletion/disable and grant withdrawal must not leave an address that bypasses
the same current policy. Optional chosen fields and asset scope are explicit
allowlists; new source fields stay private by default.

Use one candidate build per reviewed slice and targeted behavior tests with
source/input/output identity checks. Reuse applicable prior results. Avoid an
automatic duplicate clean rebuild and whole mutation/suite matrix on every
correction; broaden only for a concrete dependency or failure. Keep check batches
under 20 minutes and report unfinished evidence honestly. Full release gates
remain required on the final release candidate.

## ADR-023: profiles, publication snapshots and timeline audiences

ST-107B adds opt-in social profiles and photo/text posts without changing private
resource ownership or the named grants of ST-107A. Upgrade creates no profiles,
posts or follows for existing users. A sharing name is not consent to a public
profile. Display names, avatars and biography are chosen explicitly; no login
name/email or private profile field becomes a public author default. A Public
post may deliberately show its chosen author identity while the rest of that
person's profile remains private. Profile and post visibility are separate and
their effective audiences are explained before publication.

Post audiences are private, selected active people, followers and Public. Public
anonymous reads additionally need allow_guest_browsing; Community visibility is
independent and never gates or publishes social content. Guests read only the
minimal permitted projection and cannot follow, react, comment or publish.
Require current eligible accounts and one audience policy across feeds, detail,
profiles, comments/counts and every original/thumbnail/conditional media read.
Following grants no library, stash or private project access. Default to owner-
approved follows for follower-only content; if open following is offered it is
an explicit author choice, never a silent broadening of private content.

Publishing text or a chosen private project photo creates an independently
referenced, reviewed content snapshot. It does not point readers into the private
project or attach its notes, source instructions, counters or other photographs.
Retain only bounded redrawn images without location/comment metadata, using
existing immutable blobs and asset locks. Source project/photo edits or deletion
do not rewrite the published snapshot. Withdrawal stops subsequent reads but
cannot erase bytes a visitor already saved. Dedicated media routes recheck
audience before bytes or 304; no unrestricted blob address or public offline cache.

Comments are explicitly submitted to the post's current audience. Do not widen
someone else's comment audience silently when its post is edited: prefer a new
post without previous interactions for a broader publication, while allowing
narrowing in place. Define changing selected lists and approved followers
consistently. Comments remain bounded safe text with author edit/delete; like
counts are aggregate and unique per person/post, not a public identity list.
All interactions recheck access and use retry/stale-write semantics. An author
can remove their own comment after losing view access without thereby gaining
the hidden post's contents.

Profiles/feed are chronological and opt-in, without a global private-account
directory. Query visibility before pagination/counts. Personal social exports
contain that person's chosen profile, posts/media and own interactions, not
other people's private comments, account fields or source projects. Define
deletion/disable/profile-off semantics and media reference cleanup in the first
design update. Preserve managed full backups and older restores separately from
personal exports. No blanket administrator browse permission is introduced.
Blocking/reporting/moderation remains ST-107C before social acceptance; keep the
central policy ready for that later restriction. No public deployment is implied.

## ADR-024: blocking and moderation of specifically reported content

ST-107C completes the social slice without granting general access to private
crafting data. Blocking belongs to an eligible signed-in account, including one
without a social profile. Targets are identified through a currently visible
social identity or a share the caller can actually see, not a private-account
directory. Only the blocker sees their block list. For signed-in viewers a block
in either direction removes mutual profile/post/comment/avatar/media visibility,
follows, interactions and resource grants through the common policies. Filter
before pagination, counts and conditional reads. Do not identify who blocked
whom in another person's refusal. An anonymous visitor cannot be identified as a
blocked account; explicitly Public content remains publicly readable while the
server permits guests. State that limit before confirming a block.

Blocking removes follow relationships and chosen-recipient access in both
directions and ends existing direct shares. Unblocking does not restore these
grants or follows; new sharing/follow approval requires new consent. Existing
independent library copies and their attribution are retained, as are lawful
personal export/deletion operations. Previously saved bytes cannot be recalled.
Unblocking can make otherwise Public content visible again. Private crafting
resources remain private and unchanged.

Eligible signed-in users may report a post, comment, profile or received share
they can currently see. A report is not a way to query hidden objects. The server
captures only that permitted projection and its bounded necessary media, under
the existing asset locks and transaction rules. It records the source version
and cannot silently follow the source into later edits or private instructions.
Report text, immutable evidence and reporter information are never public, never
part of ordinary activity/log views and never copied into another person's
personal export. A reporter may see their own submitted reason and disposition,
not moderator notes or subsequently collected private information. Reporting
does not require making one's profile public, and guests must sign in to report.

Administrators gain a separate report queue with access to that report's frozen
evidence only. Access is role-checked again inside the read/write transaction;
evidence media is rechecked before bytes or 304. No report can open a general
user library, project, live private revision, purchase record or account secret.
Decisions are bounded to dismissing a report, hiding the reported social object,
or ending the reported grant, with explicit reasons and version checks. Stale
reports cannot silently authorize action against changed content. A social hide
is separate from its author's own state: editing or toggling a profile cannot
silently undo it, and lifting it cannot publish withdrawn/private content or
reopen an ended grant. Ordinary account-administration rules remain separate.

Report evidence remains available after source withdrawal/deletion only for this
limited review purpose, disclosed at submission and in deletion notices. Open
reports retain their bounded evidence until decided; evidence/reasons/notes of
closed reports expire after 90 days and can be purged earlier by an administrator.
After purge retain only minimal action/date/outcome identifiers and effective
restrictions, not content or reporter detail. Account deletion detaches live
account references while an existing report's disclosed evidence follows the
same retention period; it grants no further live-resource access. Capture and
purge must include evidence blob references, backup/restore and cleanup. Personal
exports exclude other people's report snapshots and moderator notes. Restore
preserves blocks/restrictions and purges expired evidence before serving it.
Limits, purge triggers, stale/retry semantics and deletion/export projections
must be concrete in the first implementation design update. Every new API and
screen must obey the existing account/visit/library boundaries. No new public
deployment or external notification service is part of this slice.

## ADR-025: permission-bound remixes and reviewed Community publication

ST-112 implements ADR-017 after the completed sharing/social slices. A remix is
an independent private library pattern made from an accessible exact version,
with ordinary immutable revisions and project pins. Its immutable provenance
records the parent version/content identity, complete earlier credit and terms,
the creator's explicitly chosen credit and change notes. Editing or removing a
source cannot rewrite a fork. Ordinary edits never erase that provenance or
restore permissions the source did not grant. A remix is not automatically
tested merely because its parent was tested or a curator approved publication.

View, ordinary copying, derivative creation and redistribution are distinct
recorded permissions. Do not infer rights from a title, attribution, format,
model conversion, license-name string or a library import. Centralize effective
rights across Community, direct shares, existing permitted copies and remix
lineage; new grants cannot widen inherited restrictions. Old shared "Pass it on"
choices did not explicitly explain public Community publication. Preserve their
existing onward-sharing meaning but require fresh explicit public-publication
scope or already recorded applicable public terms before a Community submission.
New permission UI must explain Community visitors and retain the exact asserted
scope/version. Unknown terms need a recorded authorized decision; no automatic
license interpreter is introduced. The six shipped starters' exact unchanged
instructions and bundled terms can receive trusted structured permissions;
do not assign those rights to a similarly named or modified curated version.

Community submission is a separate explicit owner action. The person previews
an exact selected revision, instructions/files, chosen author/credit, terms and
lineage, language/terminology and effective member/guest audience. A server-built
immutable snapshot is private to its contributor and eligible curators. It
never includes a private project, inventory, annotations, unrelated originals
or account identity by default. Support the existing PDF/image/text/Markdown
pattern forms through the existing revision/blob and Community entry/version
services, with dedicated audience-checked media routes. Do not replace a PDF or
image submission with a title or summary while claiming its instructions were
published. Public lineage uses authorized public references and chosen credit,
never private share/library/account IDs or a private author profile. If required
credit cannot be presented with permission, keep the fork private and explain.

Submission states are pending, changes requested, rejected, withdrawn and
approved. Resubmission is an explicit new immutable review snapshot. Approval
rechecks current curator role, submitter eligibility, submission/version and
the applicable publication authority inside the transaction, and publishes only
the reviewed snapshot. Source edits after submission cannot change those bytes;
an ended original grant cannot authorize new copying or fresh live-source access.
Existing lawful independent copies keep their recorded terms. An independent
remix publishes as its own stable Community entry; updates to an entry require
that entry's authorized contributor and a fresh approved version. Preserve all
existing entry IDs, version hashes, adoptions, shares and project pins on upgrade.

Pending submissions can be withdrawn; account deletion withdraws their pending
reviews. Disabled or unadmitted contributors cannot have pending work approved.
After approval the catalog version and its evidence are independent of private
files and account existence, and chosen attribution stays with permitted copies.
The contributor can stop their accepted entry being offered on this server;
that archives the publication and its media for new readers/adoptions without
erasing existing independent copies or revoking their recorded terms. Restoring
an author-withdrawn publication requires fresh contributor consent. Administrators
can archive inappropriate published entries without opening unrelated private
patterns. Preserve normal server guest/Community flags, mutual block boundaries
for live private sources and the existing moderation holds. A separate curator
review exception opens only an explicitly submitted snapshot.

Closed unpublished submission content/reasons are retained for 90 days, or
purged sooner on the contributor's deletion request, then reduced to minimal
operation/outcome tombstones so retries cannot recreate them. Approved catalog
versions and required attribution persist as catalog records; source/account
deletion never creates a hidden route into newer private data. Define curator
notes, deletion notices, purge triggers, personal export and backup references
in the design update. Managed restore preserves lineage, review decisions,
permissions and media, excludes sign-ins as before and applies expiry before
serving review evidence. No curator approval is a claim of legal verification,
physical testing or owner release acceptance. No public deployment is implied.

## ADR-026: private working cues and device-safe crafting controls

ST-009B closes the remaining original workbench/Home/navigation requirements
after ST-112. Working cues and bookmarks belong to an owner and project pinned
to an immutable pattern revision. They are personal working aids, never edits
to original instructions or automatically verified conversion. User-written
steps and explicitly chosen source text/page anchors work without an AI service;
general written/chart conversion remains ST-101/102. Source anchors are validated
against the project's pinned assets. A later source change cannot silently move
a cue to another pattern. Unavailable/stale anchors are shown honestly.

Large current-step text, next/previous, cue highlighting, adjustable reading size,
bookmarks and a focus/full-screen crafting view coexist with current counters,
notes, records and timers. Changing a step or bookmark never implicitly changes
counts, marks work complete, edits the source or advances another project. Reuse
the existing reading-place representation and offline durability/operation IDs
and conflict machinery. Cues/bookmarks are durable on the device before success
is shown, replay safely, reconcile field conflicts and remain part of unsent
work, sign-out decisions, restore handling, export and project cleanup. Do not
invent a second authority or silently clear existing outboxes/timers on upgrade.

Keyboard counting targets an explicitly visible selected counter in the active
crafting region, through the same durable counter service as taps. Ignore repeat
and composition events, text-editing and other interactive controls, dialogs,
menus, background windows and ended/replaced visits. Plain keyboard/HID events
support an already paired remote; the app does not scan or pair Bluetooth devices.
Optional wake lock uses capability detection and explicit opt-in, with a truthful
unavailable/refused state. Release on hidden/left/ended/account-changed views.
Reacquisition requires the same still-current explicit intent and capability;
no background or cross-account lease. A viewport focus view is a valid fallback
when browser full screen is unavailable, labelled accurately and easy to exit.

Home shows only the current person's shopping and project data; the obsolete
shared-household shopping wording no longer applies. Menu visibility is a
per-user preference, never permission, and cannot reveal feature-disabled or
role-restricted functionality. Home and Settings remain reachable, defaults can
be restored, and current project recovery remains accessible. Persist preferences
with a versioned owner-scoped contract and a correctly scoped cached view;
routine navigation saves must not overwrite menu choices. Specify whether
preference editing queues offline or clearly requires a connection before edit.
Private project reading/cues/bookmarks/counting must continue offline regardless.

The local stitch abbreviation reference labels US/UK terminology and documents
its factual sources; it never silently converts a pattern or assumes a symbol's
meaning. Six-language controls and phone/tablet/desktop layouts use the current
dialog/contrast/touch foundation. Preserve stable counter targets during saves
and timer updates. New server/device migrations and read/write contracts must
be concrete in the first design update, with active-owner/Visit/library checks,
bounded data and historical row/version preservation. A necessary CHECK rebuild
must be proposed explicitly and preserve existing rows/sequences/triggers; old
migration files remain untouched. Final real-device/remote/wake-lock validation
remains an owner/device gate, not inferred from synthetic browser events.

## ADR-027: bounded catalog review, import and private retention

ST-108 implements ADR-016 after the reviewed personal crafting foundation. It
adds approved installation-wide product descriptions to signed-in barcode
lookup, without broadening stock ownership, anonymous access or social sharing.
Existing barcode rules retain ambiguous-reading choices and leading zeros.
The requester's own stash is the first result; approved references are separate
editable suggestions. Suggestions, review and import never create a lot or alter
balances. No approved data is shipped as a seed.

Only a declared descriptive allowlist is shareable. Purchases, prices paid,
quantities on hand, dye lots, notes, personal images, location, source-private
URLs and account identities are not product references. Submission is explicit
consent to narrow administrator review of an immutable proposed snapshot, not
access to its source stash. Corrections bind the approved revision reviewed;
two decisions, an import and a correction cannot silently overwrite one another.
An administrator's own proposal also requires an explicit publish confirmation.

Submissions have immutable review revisions. Editing or resubmitting invalidates
an earlier preview; approval binds the exact current round and target revision.
Pending may be withdrawn. Rejected, withdrawn and superseded unpublished rounds
and feedback expire after 90 days or earlier author purge. On account deletion,
purge pending/unpublished material immediately and detach identifying links.
Already-approved product versions survive independently, without exposing who
contributed or reviewed them. Minimal request/outcome tombstones prevent retries
from recreating purged content. Retention runs on start/restore and before private
review reads, following the existing bounded retention pattern.

An administrator import is an uploaded, bounded preview with explicit field and
unit mapping, per-row validation, normalized duplicates and exact confirmation.
No HTTP file path or arbitrary remote URL is accepted. Raw uploads and review
data stay in protected runtime storage and managed backups, never in app logs,
source or images. Incomplete previews expire after 24 hours; confirmed raw import
uploads expire after 90 days while approved normalized versions and provenance
remain. Existing approved corrections are not overwritten by reimport. Preview,
confirm and chunk/retry behavior must have a concrete idempotent contract before
implementation; after restore no stale confirmation is silently resumed.

All member/admin eligibility is re-read inside each relevant transaction and
scope includes person, library and Visit. Catalog projection, private contributor
history and admin review projection are distinct. Ordinary users receive no
contributor/reviewer identity, private pending counts, raw uploads or stash links.
Personal exports do not become a catalog dump. Backups preserve catalog versions,
valid private review state, protected import data and replay integrity; cleanup
is transaction-safe. Existing schema-15 and earlier data upgrades without making
any product reference or guessing a contribution from private inventory.

Use invented fixtures for implementation, documentation and CI. The real owner
input stays ignored and untouched; real import requires a separate explicit
runtime action with permission/source review. No provider lookup, image fetch,
scraping, cross-server publication, AI call or offline bulk catalog is added.
Focused scan/stock/privacy/backup checks and one prior-image upgrade/restore are
sufficient for this slice; full release/device acceptance remains separate.

## ADR-028: conversion contract before bounded implementation

ST-101/ST-102 now follow the completed crafting and catalog slices in 0.1.0.
ADR-004's canonical representation and adapter boundary remain the direction;
its earlier P1 scheduling is superseded by the owner-expanded release plan.
Before implementation, a bounded preflight must inspect the actual source and
declare a versioned native-pattern contract, a supported written and chart
subset, source coverage/anchor validation, review/diagnostic states, migration
and pinned-revision/export/offline integration. A diagram preserved as an image
does not count as structured chart conversion. Unknown instructions and every
size alternative remain represented and reviewable.

The contract includes independent extraction and interpretation stages: existing
PDF text first, practical conventional OCR for scans, and optional tested AI
OCR/vision and language-model adapters. It must accommodate local/hosted OpenAI-
compatible endpoints, native OpenAI/Claude and Ollama, explicit per-job destination
and content consent, private personal connections or explicitly offered server
connections, and per-attempt usage with rate-based estimated costs and budget
reservations. Provider billing is not an inferred exact invoice. Ordinary native
reading and approved content remain usable with every model turned off.

Use invented/licensed fixtures, primary-source capability/license research and
small local feasibility probes. Do not read owner patterns, catalogs or credentials,
call live providers, install dependencies or download weights in the preflight.
Choose a practical installable OCR path only after evaluating size, license,
runtime and hardware requirements. The result is a concrete sequence of reviewed
vertical implementation slices, not one speculative parser/provider rewrite.
No feature is marked delivered by a design or feasibility artifact. Production
release, physical-device acceptance and publication remain separate gates.

## ADR-029: source extraction first, with explicit limits

The reviewed ST-101 preflight supports an initial source-region slice using
installed Poppler tools and UTF-8 text/Markdown. It is feasibility on invented
fixtures, not an accepted native document schema or complete coverage proof.
ST-101A adds private durable jobs, source manifests and preview/export alongside
the existing flat text path. It does not rewrite saved/extracted text, search,
old revisions, crafting positions or project pins, and does not call a model.

Every result names an immutable owned source revision/asset and validated hashes.
Geometry uses declared page numbering and finite, bounded top-left coordinates;
text spans use one explicit character-offset convention shared across Python
and JavaScript, including supplementary Unicode characters. All extracted words
and uncertain orders remain available. Headers/footers are candidates with a
reason, not silently discarded instructions. One/two-column inference must
retain a diagnostic and original order when confidence is insufficient. A page
with no text is preserved as unresolved/needs-OCR, never an empty successful
conversion. Text-layer coverage is not proof that graphical source instructions
were understood; preserve page references and disclose unexamined graphics.

Use a separately versioned source manifest with server-derived source identity,
tool/settings provenance and bounded pages/regions/words/output. It is distinct
from a structured or approved stitch document. Jobs and results are owner-only,
including against administrators; authorization checks actual confirmed ownership
and active membership inside transactions. visibility.own_pattern creates an
ownership row and must never be called as an authorization check. Background
completion is version/library/owner/cancellation checked. No source path from
HTTP, fetching URLs from a PDF, or exposing raw filesystem locations.

Source manifests and retained job state participate in protected exports,
backups, interruption/restart, expiry and cleanup. Existing account/source deletion
rules remain intact. Future native documents will need strict validation of
every source span and unresolved interval, sizes, repeats and diagnostics;
anchoring one character in a region does not prove the region represented.
Unresolved crafting-critical instructions cannot be acknowledged into a complete
or verified state. Native approval never grants physical Human Verified status,
and existing project pins are not rebound by an implicit conversion operation.

ST-102 consent, metering and budget reservations precede any execution adapter.
OCR component/model selection remains a later practical, licensed and tested
choice. The accepted slice sequence is in RELEASE_PLAN; no P1/P2 engine, MCP,
3D, voice or packaged iPhone work is pulled into this extraction slice.

## ADR-030: source-linked written drafts and explicit native approval

ST-101B builds on the completed ST-101A source extractor. It introduces the first
strict production stitch-native/1 contract, bounded deterministic written-pattern
parsing, source comparison/editing and explicit approval into a new immutable
revision. It does not call a model, install OCR, interpret charts, provide the
project native reader or change an existing project pin. ST-101C/D and ST-102
remain separately required. The preflight schema and parser are illustrative,
not an accepted implementation or completeness criterion.

Every draft is bound to a validated immutable source manifest and source assets.
Creation must obtain a still-available extraction belonging to the same active
confirmed pattern owner. Retain a protected source snapshot independently of
the extraction job's 30-day lifetime. A later extraction expiry/deletion must not
break a retained draft or approved revision. Approved content carries portable
hash-based source references; private ownership/job identifiers and storage paths
must not become published attribution or source content.

The document has a strict versioned shape, explicit sizes and terminology,
source-linked sections, materials/gauge where stated, rows/round ranges, symbolic
operations and nested repeats, and original unsupported passages. Every source
interval is accounted for as represented, explicitly excluded non-instructional
material, or unresolved. A single anchor does not establish region coverage.
All size alternatives survive; missing alternatives, undefined terms, ambiguous
repeat counts, inconsistent counts and unknown instructions remain visible.
Count arithmetic is deterministic per size with consumed/produced semantics;
unknown is never zero, and declared source counts are never silently repaired.

Source uncertainty, omitted graphical instructions and crafting-critical unknowns
block complete approval. Merely acknowledging a diagnostic cannot remove it.
Source-linked deliberate human edits/reclassifications are versioned and checked
again, with the original and reason retained. Uncertainty in a calculable count
is distinct from a fully retained human-readable prose step: specify exactly
which diagnostics are advisory and which prevent approval. Conversion approval
means that the person reviewed this exact document, never physical Human Verified
status, a new licence, Community approval or a promise that the pattern works.

Draft edits, review decisions and approval bind server versions, source identity
and document hashes; every mutation has an owner-scoped replay identity. Approval
revalidates in its transaction, refuses stale state and stores an immutable native
sidecar for a new pattern revision. An old source cannot silently receive today's
files. Existing non-native fingerprints remain byte-compatible. New projects may
choose the new revision explicitly; existing projects retain all pinned bytes,
counts, notes, cues, positions and offline work. Current-library selection versus
approval of an older source must have an explicit consistent design.

Native sidecars live alongside revision assets rather than widening their CHECK
with an unrelated rebuild. Source/native blob references participate in cleanup,
personal export, backup, restore and retired-revision retention. Unapproved drafts
are owner-only, online-only, bounded and expire with tombstones preventing replay
resurrection. Approved content remains while its revision remains. Existing share
and Community projections continue their declared PDF/image/text behavior in this
slice; native reading and transfer through those projections must be explicitly
handled in ST-101C/D before the final release can claim those capabilities.

Parsing/validation use the supervised resource boundary established in ST-101A,
or an equally bounded process; no unbounded repeat expansion or CPU-heavy work
inside a database transaction. Draft and approved-content access re-check active
membership, actual ownership or the existing pinned-project permission, library
and Visit. Administrative roles grant no access to private drafts. Logs contain
identifiers/outcome codes only. No prompts, source text or private filenames.

## ADR-031: pinned native reading and durable private progress

ST-101C1 presents approved stitch-native/1 bytes without a model, using the exact
immutable revision selected by the project or library reader. It never substitutes
the latest library draft or approval, reinterprets the source on opening, rewrites
an approved document with a newer parser or changes project pins. A kept project
includes hash-verified native bytes and the source data its comparison view needs.
Native reading remains usable when conversion services and all models are off.
Drafts remain confined to the separate online review flow.

The native view preserves all size alternatives and source wording/terminology.
It presents stated materials/gauge, numbered ranges, supported clauses and symbolic
repeats, reviewed prose, corrections and advisory limits. Step navigation, size
selection and repeat position do not count stitches or change any counter, timer
or completion record. Unbounded expansion is never required; unresolved arithmetic
is labelled and source comparison stays available. Human review of conversion
does not become physical Human Verified status.

Reading places, repeat paths, native cues and bookmarks belong to the project
and its pinned document hash. Validate node, size, range and repeat positions
against that document on the server and device. Reuse existing durable local
storage, conflict, replay, Visit, sign-out and restore boundaries. An older app
must not read and rewrite newly extended reading state or queued records; use a
preserving compatibility boundary where needed. No migration clears queues,
drafts, kept files, timer review or older reading places. A necessary CHECK-table
rebuild must be explicit and preserve old columns, rows, keys, sequences, indexes,
triggers and foreign keys, or use equally clear additive sidecars.

Native/source downloads and offline cache admission must be tied to the actual
authorized pinned revision, including a project whose library pattern is retired.
Source comparison names the selected original asset/hash, not a different PDF
merely stored in the same revision. A missing, damaged or unavailable file/place
is shown explicitly; never fall back to unrelated source bytes or a first step.
Protected source projections omit private job/account identifiers and paths.
Personal project export and managed backup/restore preserve progress and native
references, and final deletion removes only genuinely unreferenced blobs.

ST-101C is split into C1 private reading and C2 native transfer so privacy and
permission propagation can be reviewed independently. C1 does not widen shares,
Community, guest or administrator access. C2 is required before 0.1.0 can claim
native sharing/remix/publishing/adoption; it must retain permissions, attribution,
source provenance and immutable approved bytes without disclosing private review
notes or ownership. Chart panels follow in ST-101D. Provider/usage/OCR work and
real-pattern/device release acceptance remain separate requirements.

## ADR-032: explicit native transfer snapshots and private review boundaries

ST-101C2 extends existing shares, permitted personal copies/remixes and reviewed
Community publication/adoption to native content. It does not silently add native
bytes to an old grant or published version. Conversion approval, permission to
copy/derive/publish, the sender's transfer confirmation and Community review are
separate decisions; none implies physical Human Verified status.

The private stitch-native/1 document includes complete selected-source regions,
free-text correction reasons, classification notes and page-review notes. Its
protected stitch-source/1 companion includes internal extraction and ownership
identities. Raw private review notes and that companion must not reach a recipient,
Community reviewer or public route merely because the native reader is enabled.
Define and review an explicit transfer projection and its validator before code.
Preserve the original private approval, bytes and hash. A changed projection has
its own hash and declared relationship to the reviewed source; do not claim that
different bytes are the original approval. Keep effective instructions, all sizes,
source wording, corrections, honest diagnostics and applicable credit/terms.
Any recipient-visible rationale is deliberately chosen for that audience.

Preview and confirmation bind the exact selected revision, native/projection hash,
permitted source files, rights and audience. Source text and media themselves may
contain private material: offer an exact preview and explicit consent, never an
incomplete redaction claim. Do not transfer another original or excluded asset
because its hash appears in the native document. If the conversion's actual source
is outside the grant, refuse native inclusion or offer an explicit authorized
source choice; never substitute another PDF or silently widen the grant.

Reuse existing share liveness, block and account rules, Community offered/guest
policy, contributor approval and permission ceilings on every native/source read,
download and conditional response. Copies authorized while a grant is live become
independent owned revisions with retained provenance. Later editing does not attach
an old native document to changed instructions. Existing project pins and progress
stay unchanged; recipients choose a revision explicitly. Preserve native snapshots,
allowed sources and blob references through personal exports, managed recovery,
retention and moderation evidence without exposing a private library as a side
effect. Old non-native records and fingerprints remain compatible.

C2's implementation contract, migration and bounded checks follow a short design
review of these representation and consent boundaries. This checkpoint requires
no provider/model/OCR use, new dependency or real owner file. Charts, model usage
and execution, practical OCR and final release acceptance remain separate work.

The accepted representation is stitch-native-transfer/1, an immutable allowlist
projection with its own hash. It excludes private free-text review notes, the raw
extraction manifest, other-files references and private approval identifiers or
hashes; a sender may supply a separate explanation for the chosen audience. The
original private approval stays untouched. Transfer validation and any private
re-derivation run in the bounded conversion child before a short transaction
re-checks the frozen identities and permissions. A received conversion never
claims its recipient performed the original review. Native inclusion is refused
when the actual selected source is not already among the permitted transferred
files; no additional original-file exposure is introduced in this slice.

## ADR-033: bounded chart conversion and source-linked chart reading

ST-101D implements a declared subset of structured charts, beginning with regular
rectangular colourwork grids and PDF text-glyph symbol grids with a source legend.
Raster colourwork uses detectable ruled grids and explicitly confirmed palette
labels. This is not general diagram recognition: schematics, radial charts,
unsupported symbols and ambiguous layouts retain their source and a visible
unresolved status. A page image alone is not a structured conversion.

Before implementation, review one concrete chart contract and its integration
with strict existing native/transfer versions. Do not add new node shapes to a
released closed schema without a compatible declared version or sibling contract.
Source file hash, page/region geometry and coordinate conventions, cell locations,
legend definitions, row numbering, reading direction, sides and repeat bounds must
be explicit. Keep unknowns and all size/panel alternatives; do not guess stitch
meaning from a colour, mirror a chart or silently fill omitted rows. A cell count
is not automatically a stitch count. Human corrections are source-linked and
checked, and approval names the exact immutable chart snapshot and its scope.

Chart review is review of the selected chart conversion, not approval of every
other instruction or physical Human Verified status. Derivation, raster/vector
decoding and validation use supervised bounded processes with explicit limits,
cancellation and failure states. Ordinary approved chart reading is local and
requires no parser, provider, OCR or model. Structured row/cell navigation does
not create counter, timer or completion events.

Bind chart places, cues and bookmarks to the project's pinned chart identity.
Preserve older written-native documents, project pins and queued work through any
server/device compatibility boundary. Kept projects verify chart and exact source
bytes and show missing or stale content explicitly. Personal export, references,
retention, deletion and managed recovery must preserve genuinely used snapshots.

Approved chart sharing/remixing/publishing/adoption follows C2's existing explicit
permissions, chosen snapshot, source consent and private-review projection rules.
Old grants and published versions gain no visibility automatically. Private notes,
raw manifests and private approval hashes do not become public provenance. Every
new read/download/conditional response uses the actual owner, live share or
offered Community version and applicable guest policy.

The design checkpoint reuses the invented preflight evidence and current runtime
tools; no new engine, dependency install, external call or owner file is implied.
Practical OCR and provider usage/execution remain ST-102 work, followed by ST-113's
warm English pass and final release/device/owner acceptance.

Charts are delivered as D1 private conversion/review/library reading, D2 durable
pinned project panels, and D3 explicit transfer/Community. A later slice uses a
new migration rather than changing an earlier accepted one. Complete chart
approval refuses unsupported or ambiguous multi-cell symbol semantics; preserving
them as unresolved source is not conversion. Repeat axes and size alternatives
are explicit. Carried written/chart components must resolve without unbounded
indirection and remain referenced while any pinned revision uses them.

## ADR-034: durable places in pinned charts

A chart place names its exact document hash, selected size, drawn row/column and
the turns of the containing reviewed repeats. It is reading progress only.
Known zero has no working place; unknown turns remain labelled and bounded at
999. Absent/no-stitch cells are not working positions. Row navigation follows
the reviewed numbering and direction; repeat turns use explicit controls rather
than silently recording completion. A size change that invalidates the place
asks before choosing a new start. Missing or stale content never jumps elsewhere.

v0022 adds a separate chart JSON value to positions/cues and widens the bookmark
CHECK through a preserving rebuild. File, written-native and chart anchors form
one conflict group and cannot mix. Old position requests preserve omitted fields;
old queued anchor requests retain their operation fingerprints. Checks and writes
re-read the owning active member and pinned component in the write transaction.
Project file reads re-check ownership, membership and pin before bytes or 304.

The existing DraftSync/RecordSync, sign-out, restore and library identity rules
carry chart places. IndexedDB 4→5 preserves all stores, queues, drafts, files and
running timers, while older windows close their connections and become outdated.
Kept projects include hash-verified chart JSON, its exact source and source crop;
missing files cannot be called ready. No parser or provider runs during reading.

Native-first importing remains a required later integration: uploading a file or
importing a permitted website leads into source-linked conversion/review and the
native crafting system. Source files are retained for comparison, not treated as
a completed native conversion. AI is considered only for demonstrated import
benefits, with the same review, consent and usage controls.

## ADR-035: explicitly passing native charts on

`stitch-chart-transfer/1` is a sibling of the accepted private chart contract.
It preserves material detection, wording, legend, sizes, corrected cells, repeats
and counts. Private review notes and correction reasons are removed; optional
fresh explanations belong to the chosen audience. Actor-free provenance says
reviewed before transfer, without claiming a new review or physical testing.
Projection and strict byte-comparing re-derivation run in the bounded child;
ordinary received reading serves stored, hash-checked bytes only.

Additive v0023 stores immutable projections and ordered share, received-revision,
submission-round and Community-version sidecars. No old grant gains a chart.
An explicit choice binds the selected carrier and source-only snapshot, exact
source files, explanations, rights, recipient or Community target and preview.
The source file must already be among the files being passed. Preview warns
that original source content is not redacted; sharing requires confirmation.
Outward composite fingerprints use the source-only fingerprint and chosen public
transfer hashes, never private approval identities or unselected components.

Existing copy, derive, republish and publication ceilings still apply. Permitted
copies, remixes and adoptions receive independent composed revisions with their
own source assets. Received chart rows have no source-revision cascade dependency;
combined written components preserve their existing source dependency and pinned
retention rule. Source-only edits never change a composed revision or a project
pin. Every shared or Community chart/crop read rechecks current visibility before
bytes or 304. Reports keep the recipient's transfer and essential files within
their existing atomic limits. Sweeps, export, backup and restore include the new
references; purged rounds release their chart pointers. Reading remains local to
the native reader, with no counting implied by navigation.

## ADR-036: pinned written-parser profiles

The written validator re-derives a document, including instructions and accounting,
so parser improvements must not silently reinterpret an existing approval. The
absence of `review.profile` continues to select the unchanged classic grammar.
The optional, closed value `community-en/1` selects the first community syntax
profile. Its implementation is retained when later profiles are added. Unknown
profiles are refused. The native AST schema remains `stitch-native/1`: this profile
adds syntax, not new operation/node shapes or new meanings for existing stitches.

The profile is selected at draft creation, recorded in its existing settings
snapshot and included in the review bytes. Saving decisions cannot switch or
remove it. New import and manual-drafting UI requests opt in; legacy API requests
retain their old default and replay digests. Approvals preserve their exact bytes,
so no new database migration or device-store boundary is needed.

Transfers carry the selection in optional `grammar.profile`. Projection, validation
and re-sharing re-derive with that same profile; absence still means classic.
Private review notes remain private. Copies, Community versions, project pins,
exports and backups continue to reference the exact validated document/transfer.
Readers consume its existing AST and hash-checked bytes rather than parsing again.

The profile supports valid ordinal row/round labels, ordinal repeat references,
standalone section headings and known US-first/UK-second paired crochet names
such as `dc(tr)`. Paired names are preserved as written and their shared stitch
meaning is explicit. Invalid pairs and ordinal suffixes remain unresolved.
Size headers under a Sizes heading require recognizable lettered labels; a lone
label, measurement numbers or prose are not silently treated as size choices.
Geometry-dependent tables, stitch-space construction and other unsupported wording
remain source-linked and block approval. A software heading guess must not excuse
a construction instruction. No recognition path creates review decisions for the
person, changes existing approvals or declares that a pattern was physically tested.

Standalone references retain the existing distinction from inline repeats:
repeating a previously worked row/round `N more times` adds exactly `N` passes
(zero adds no work), while an inline repeat prints its body once and then adds
the requested repetitions. The profile uses the existing reference AST and reader
rules; it does not change either interpretation for classic documents.

## ADR-037 — Pin source layout separately from written syntax

Status: adopted for ST-101E3 (2026-12-18).

`stitch-source/1` keeps its shape. Extractor `1.0` and its exact settings stay
supported. Modern extraction and native-import starts explicitly choose
`community-layout/1`, recorded as extractor `1.1` with a separately hashed settings
document. Existing extraction job columns bind that choice before the child runs;
no schema migration, silent retry or reinterpretation of an older manifest occurs.
Absent-profile API requests retain their digest and 1.0 behavior. Unknown profiles,
versions and mismatched settings are refused. Native approvals and transfers accept
both known extractor versions and keep their original source hashes.

The new geometry policy separates horizontal areas at a blank gap greater than
2.5 usual line heights, then proposes column order within each area. Within a
proposed column, cells on the same visual row stay together and interrupt adjacent
paragraphs. A cell near the page edge stays in its row when aligned with at least
two body segments. Isolated marginal notes retain their old treatment. No rule
examines pattern vocabulary, designer identity, filenames or a particular source.

Tables and ambiguous columns remain uncertain even when a proposed order is
available. Consecutive geometric neighbours can form a paragraph within an
ambiguous area; sideways or overlapping text remains separate. Original tool lines
and every word stay in the manifest. The preview offers proposed and tool order,
and its warning does not claim that the proposed view follows tool order.
Geometry does not infer measurement meanings, sizes, diagram semantics or stitches.
Those still need the native parser and explicit source-linked review.

The existing supervised child, caps, ownership, retention, tombstones and backup
path remain the execution boundary. No OCR/model download or provider request is
introduced. Invented mixed-layout cases and the owner's local-only PDF trial guide
verification; the private source and its derived wording do not ship.

## ADR-038 — Preserve crochet destinations without inventing a space lattice

Status: adopted for ST-101E4 (2026-12-18).

The pinned `community-en/2` profile reuses `community-en/1` and adds explicit
crochet space destinations in `native/crochet_spaces.py`. File names describe the
responsibility; persisted profile identifiers bind behavior. Classic and the first
community profile remain unchanged and supported. Modern starts choose the new
profile explicitly. It is immutable per draft and travels in the transfer grammar
descriptor, as before.

Only this profile allows an op's optional `target` with closed fields
`{kind: "space", where: "next"|"same"|"each"|"as_written", chains: null|positive int}`.
`n` names the number of destination spaces (or `to_end` only for `each`); `into`,
when present, names stitches made per space. `same` has one destination. Chain
length is bounded by the existing numeric limit. A destination not qualified in
the source is `as_written`, never silently `next`. Existing ring/skip/turning
modifiers cannot be combined with a space target.

The stitch-count evaluator returns unknown whenever a space-target op affects the
row. A preceding stitch count cannot establish how many spaces exist or their
arrangement. Stated counts remain source facts, never computed confirmations.
The reader retains exact source wording; corrected clauses can say their complete
space target from structured data. Unknown shapes fall back to the full correction
instead of a shortened instruction. Existing position/record shapes and bounds do
not change, so no schema or IndexedDB upgrade is needed.

These are individual space-target operations, not group-wide placement, a diagram
interpreter or general joining/assembly support. Unsupported wording stays blocking.
Approval is still a person's explicit review; no automatic approval, model call or
claim of physical testing. Shared invented phrase/AST/display vectors verify both
server meaning and client wording, with existing classic cases retained.

## ADR-039 — Separate import connection settings from execution

Status: adopted for ST-102A1 (2026-12-18).

Import assistance has its own configuration, behind `STITCH_AI_ENABLED`. It never
adopts an existing global AI key or changes the existing optional integration.
Personal connections belong to one full member; administrative status grants no
access to another person's connection. Administrators manage server-funded
connections and approved local origins. Members see their allowance, not the
operator's total monthly pool. Current membership and administrative authority
are checked in each transaction.

Owner clarification: local LLMs, including Ollama and self-hosted compatible
endpoints, are operator-only. Here an operator has the current active administrator
role. This applies to personal and server connections, saved legacy connections,
exports and queued attempts. Regular members can use personal or shared hosted
providers. Local choices and addresses are omitted from their settings. Known
local destinations and explicitly approved local origins stay restricted even if
labelled hosted. Saving performs no DNS lookup; the eventual import transport
must also enforce the rule against the connected peer. The older recognition
routes check the same operator policy, including before each local model request;
the separate hosted subscription approval flow remains unchanged.

Schema 25 adds connections, write-only keys, personal limits, local-origin policy
and replay receipts. Settings use optimistic versions and per-person operation
identities. A retained key cannot follow a changed provider or destination.
Money is an exact decimal string converted to integer millionths; missing rates
are unknown. Rates are dated user entries, not fetched prices or invoices.

Saving performs no network activity, DNS lookup, model listing or download.
Connections remain explicitly untested. This slice records spending settings;
consent, usage accounting and atomic budget reservations must be implemented
before the new settings can drive a provider attempt. No settings-only action
starts an import, and the original pattern remains unchanged.

Backup copies remove keys and replay receipts, disable connections and clear
local-origin approval. A pure SQL helper avoids importing application startup
during empty-root restore. Personal exports contain own configuration and limits
without keys; managed backups retain configuration for all accounts.

## ADR-040 — Reserve import spending per provider attempt

Status: adopted for the ST-102A2 accounting core (2026-12-18).

Schema 26 adds immutable accounting snapshots and mutable attempt outcomes. It
stores destination, model, dated rates, source/payload hashes and usage, without
source text, titles, prompts, responses or credentials. Consent hashes bind the
person, job, period and exact snapshot. The current core is internal: source
ownership/retention and displayed-content consent must be integrated before any
public endpoint can create an attempt. It introduces no transport or execution UI.

Reservations run in short `BEGIN IMMEDIATE` transactions. Personal connections
share the person's monthly allowance and cumulative job limit. Server-funded
attempts count against connection, member and cumulative job limits. Concurrent
requests include existing reservations. New operation identities are distinct
attempts; replay returns the existing receipt. Currency changes cannot hide
current-period spending or unresolved exposure. Rates per million tokens and
integer currency millionths produce an estimate rounded upward once.

A worker must recheck the feature switch, membership, current connection and
limits, operator role for local models, local-origin approval and source consent before claiming an unsent
attempt, then commit before its one network request. It must never send while
holding the database transaction. Cancellation before that claim releases the
reservation; cancellation after it keeps unknown exposure. Late usage can settle
accounting without undoing cancellation or publishing a result. Missing, malformed
or unpriced usage is unknown, not a zero bill. Unknown exposure with a zero quote
blocks further hosted reservations until resolved. Local compute has no invented
API invoice. Estimates do not guarantee a provider's eventual charges.

Restart and backup-copy recovery cancel definitely unsent reservations and mark
in-flight outcomes unknown. Nothing retries automatically. The live installation
is unchanged when making a backup. Account deletion removes personal accounting
and detaches the account and operation identity from server-funded accounting;
the server's spent allowance remains. A trusted late worker can settle that
detached receipt. No public client may submit its own reported usage.

The consent/payload service, usage screens/export, unresolved-cost reconciliation
and provider adapters remain follow-up work. No import uses this core yet.

## ADR-041 — Bind displayed source consent to one import attempt

Status: adopted for ST-102A2 controls (2026-12-18).

Schema 27 adds private expiring consent bodies, durable operation tombstones,
a versioned shared default and separately recorded checked costs. A preview is
derived from a validated, retained extraction of an owned confirmed pattern.
Only the chosen pages' region text enters the payload; file names, account ids,
private database ids and source images are excluded. The screen shows the exact
payload, destination, funding, dated rates and conservative token reservation.
Text-only scope and pages needing OCR are explicit. Bodies are capped at 64 KiB,
2,000 regions and 20 open previews per person, and are available for 15 minutes.

Confirmation binds the owner, source/manifest/payload hashes, connection version,
rates, budgets and UTC period. One body can reserve one attempt; replay returns
its receipt. A trusted worker rechecks current membership, local-operator policy,
source retention and configuration, then commits the one send claim before
receiving credentials. Queue failure cancels definitely unsent work. Completion
removes the body; expiry, deletion, restart and backup-copy recovery discard it
without allowing old operation identities to create fresh spending. Sending
bodies have a 30-minute hard retention cap and keep unknown exposure on removal.

Own usage is paged by stable time/id cursor and exported separately. Operators
see funded aggregates and unresolved receipts without other people's titles,
source bodies or personal configuration. An explicit checked amount can resolve
a terminal unknown hosted cost once, with optimistic matching and replay safety.
Raw usage and settlement are preserved; budget calculations use the checked
amount. It is a user-entered reconciliation, not an invoice integration.

A shared default is only a selection aid. Regular members never receive a local
default, and disabled or unavailable connections cannot become an effective
member default. Existing personal choices remain available.

The execution registry currently has no transport installed. Previews and usage
are usable, but confirmation refuses before reservation when execution is absent.
The following slice must implement bounded provider transport and validate
source-linked native proposals; it must not silently fall back to legacy keys.

## ADR-042 — Keep provider suggestions source-bound and explicitly chosen

Status: adopted for the ST-102B text path (2026-12-18).

The executor makes one stateless request per consented attempt: OpenAI Responses,
native Anthropic Messages, compatible Chat Completions or native Ollama Chat.
The wire formats and usage fields follow the official [OpenAI reference](https://developers.openai.com/api/reference/python/resources/responses/methods/create),
[Claude Messages reference](https://platform.claude.com/docs/en/api/messages) and
[Ollama Chat reference](https://docs.ollama.com/api/chat), checked on 2026-12-18.
No web subscription credentials, remote tools, uploaded files, automatic model
listing/pulling or automatic fallback are used. OpenAI requests set store=false.
Compatible endpoints may omit credentials; direct OpenAI and Claude require them.

Two worker slots supervise separate limited child processes. The existing
extraction supervisor bounds DNS, connect, TLS, body reads, JSON decoding and
validation together at 180 seconds, ending the whole process group on stop or
loss of access. Child input is private stdin, not command-line arguments. The
request resolves once and connects to the chosen address while keeping the
original TLS hostname and Host. Hosted destinations must resolve entirely to
public addresses; a local destination requires current operator authority and
explicit origin approval. No redirect, environment proxy or TLS downgrade is
followed. Reply envelopes are capped at 512 KiB, proposals at 256 KiB. There is
one network attempt, so an ambiguous reply never triggers a second charge.

The exact consent payload now includes bounded source units with original words,
page/region and target hash. stitch-ai-proposal/1 has a closed shape: at most 400
entries, each bound to a supplied target/hash, either a suggested rewrite or an
unchanged prose passage, plus explanation and uncertainty. Unknown references,
duplicate targets, hidden fields, tool calls, truncated completions and malformed
output are refused. The model supplies no native AST, count, exclusion or approval.
Unmentioned source remains in the full native draft and its accounting.

Schema 28 adds private results, safe outcome codes and an explicit target-draft
binding. A retained result queues a standard native draft from the exact source
snapshot, under the existing native limits. Each suggestion must be chosen by
the person; the server turns only those choices into ordinary review entries,
retaining AI provenance and uncertainty in their notes. The limited native child
re-derives and validates instructions and counts. Applying never approves. A
target must be owned and have identical source revision, manifest and settings;
separate page requests can improve the same draft while preserving other edits.
Optimistic versions and native operation receipts prevent stale/lost replies from
silently overwriting work or applying twice. Existing approvals and pins stay put.

Results are private even from other administrators. Their 30-day source snapshot
uses the native draft's existing blob references; extraction deletion does not
break it. Draft/pattern/account deletion removes result sidecars. Backups retain
results and chosen target bindings with native snapshots, but retain no sendable
consent bodies or provider credentials and resume nothing on restore. Expired
results are unavailable before cleanup. Financial receipts outlive suggestions.

Usage is normalized per dialect. Missing usage and extra billing units keep costs
unknown rather than pretending they are free. Cache and reasoning units and local
durations remain visible as reported units; only the declared two-rate case is
estimated. A recent successful validated text attempt at the same connection
version can mark text as confirmed. This does not infer image, OCR, structured-
output extensions or model quality from a name. Live model quality and practical
OCR remain separate acceptance work; only controlled fixtures run in this slice.

## ADR-043 — Preserve round joins in the native instruction sequence

Status: adopted for ST-102 import quality (2026-12-19).

Local-model evidence exposed a representation gap after a repeat was clarified:
round-ending slip-stitch joins still became unread clauses. The separately pinned
`community-en/3` profile in `native/crochet_joins.py` extends the existing space
profile with join destinations. Prior parsers and their approved bytes remain
unchanged. New native starts use this profile; a draft's choice stays immutable.

The existing op target gains `kind: join` only in this profile. Its closed fields
are `kind`, `where` and `chains`: an unspecified destination is `as_written` with
null chains; the top of a stated beginning chain is `beginning_chain` with its
positive count. The op is one `slst`, with no `into`, ring, skip or turning field.
No space arrangement, join stitch-count effect or unstated destination is inferred.
The count evaluator already treats destination-bearing work as unknown; stated
counts remain visible. Corrected wording is serialized with the complete target.
Yarn attachments and other unsupported join locations remain unread.

AI previews may name the existing owned draft. Before consent, its source and
settings must match, and its parser becomes part of the exact consented payload.
Fragment boundaries and result derivation use that same parser. New independent
requests use the latest profile; retained requests without a parser field keep
the previous `community-en/2` behavior. Applying still requires identical source
and settings, preserves prior edits, and never approves or changes project pins.
No migration, new record field, model download or provider retry is introduced.

## ADR-044 — Give compatible import models a bounded native-library tool

Status: adopted for ST-102 guided import (2026-12-19).

Live Qwen4 checks showed that a successful JSON reply could still make a passage
less readable, and that fetching a guide through additional model turns added
latency without improving the source contract. An optional `native_tools` reply
mode therefore attaches the current draft's actual parser examples as a resource
and requests one `plan_native_import` function call. It is explicitly selected
for a compatible Chat Completions endpoint; no model name enables it implicitly.
Other reply modes and provider dialects retain their previous wire contracts.

The closed `stitch-native-plan/1` input has one slot per displayed source target,
containing either null or an operation with wording/chain evidence, explanation
and uncertainty. Builder-specific shapes prevent irrelevant arguments; fixed
slots prevent competing choices for the same passage. Duplicate JSON keys are
refused before decoding the typed plan. The function declares `strict: true`
as described in the [vLLM tool-calling contract](https://docs.vllm.ai/en/stable/features/tool_calling/):
newer vLLM versions do not necessarily constrain argument fields for a named tool
unless strictness is explicit. The host still validates every field and target.

Two conservative builders produce canonical wording: a beginning-chain join
requires an exact source quote and matching count, and a same/next-space group
is rebuilt from its original stitch operands, preserving intervening chains and
paired stitch names. An each-space group is refused by that builder. Other
rewrites must parse in the pinned grammar; unsupported wording becomes an exact
keep with a limitation, never an exclusion or a prose bypass. None of these
checks proves that an arbitrary model rewrite is semantically or physically
correct. Suggestions still need the person's choice and ordinary native review.

This is an internal, read-only tool adapter, not an MCP server or a tool with
access to other accounts, files or network destinations. The limited provider
child executes it after the single billed reply; no additional model call is
made to execute a builder or copy its result. Existing attempt receipts, token
limits, consent, cancellation and result retention remain authoritative.

Compatible connections may also explicitly request thinking on or off through
`chat_template_kwargs.enable_thinking`, or retain the provider default. This is
a declared server capability, not a universal OpenAI parameter. The setting and
reply mode are included in the displayed destination and accounting snapshot;
changing them invalidates old consent. Unsupported requests are refused without
fallback. Raw reasoning is not stored as a suggestion. No migration, bundled
model, automatic server reconfiguration or change to approved revisions occurs.

## ADR-045 — Preserve ordered groups worked in each chain space

Status: adopted for the next native import slice (2026-12-19).

The native reader must distinguish repeating a complete shell in each space from
working each component in all spaces separately. Pinned `community-en/4` extends
the unchanged join profile with bracketed simple stitch/chain groups followed by
`in each ... space`, optionally `around`. It uses the existing repeat-to-end AST:
one iteration works the first stitch into the next space, later stitches into
that same space, with intervening chains and all per-size operands preserved.
The original stitch amount becomes the op's `into` quantity; its destination
count is one. This preserves order instead of flattening the group.

Neither the number of spaces nor a stitch count is inferred. The repeat has an
unknown number of turns and keeps the existing bounded navigation and expansion
rules. Destination-bearing work still has an unknown computed count; the
author's stated count remains separate. A body with an unknown clause, its own
destination, ring, skip, turn, turning-chain annotation or non-fixed operand is
left unread. Nested and unsupported group arrangements are not flattened.

In a native working view, profile 4 says each inherited space destination
explicitly, even though the author placed its words on the parent group. Exact
source wording is retained for comparison. The same display rule applies to
received native documents. No other clause wording or older profile changes.

New conversions, manual starts and independent AI requests select profile 4;
an existing draft continues with its pinned profile. Approved versions and
project pins are never re-derived in place. The existing document/transfer
schema can already carry this AST, so there is no migration, IDB change or new
model dependency. This removes a representation gap rather than asking an LLM
to disguise unsupported work. Overall pattern acceptance remains separate.

## ADR-046 — Keep wrapped instruction passages complete

Status: adopted for new native imports (2026-12-19).

PDF line ends are not necessarily instruction ends. Profile 4 can cut an open
group before a line beginning with a chain operation, or cut a closing group
from a destination or repeat tail. Fragment-based AI choices cannot repair a
passage whose parent statement is already incomplete.

Pinned `community-en/5` inherits the unchanged profile 4 syntax and merges its
candidate statement spans while brackets remain open, or when a closing group
is followed by an `in`/`into` destination or a supported repeat tail. Original
characters and code-point offsets are retained. Explicit next numbered rows,
headings and setups provide recovery after malformed brackets; the preceding
broken instruction stays unread. There is no cross-region joining or new stitch
meaning, prose classification, page exclusion or approval.

New conversions, manual starts and independent AI requests select profile 5.
Existing drafts and approved files retain their earlier profile and bytes. The
AI request and native draft use the same pinned statement boundaries, so a
chosen fragment still binds the complete parent instruction by source hash.
Schema, persistence, IDB, accounting and provider request counts are unchanged.

## ADR-047 — Retain crochet loop placement in native instructions

Status: adopted for new native imports (2026-12-19).

Back/front-loop-only work changes placement and cannot be normalized to an
ordinary stitch. Pinned `community-en/6` inherits the unchanged profile 5 and
adds an optional closed `loop: front|back` modifier to simple crochet stitch ops,
including per-size quantities and to-end work. `blo`/`flo` and explicit
front/back-loop-only forms map to it. Count effects remain those of the stitch;
unknown available counts stay unknown. Corrected and received working views
say the loop modifier explicitly and keep paired US/UK names.

Combining loop placement with space/join targets, ring, skip, turning or `into`
modifiers is outside this slice. Such wording stays unread. Chain, skip and turn
ops cannot carry a loop modifier. The each-space and AI shared-space builders
refuse loop-bearing bodies rather than placing a loop stitch into a chain space.
The document validator permits the field only in profile 6 and verifies it by
re-deriving the complete source-bound document.

The profile also recognizes common single-stitch chain-from-hook wording with
an optional leading `1` and `and in each ch to end`. It uses the existing bounded
`skip` field and quantity semantics, preserving the selected chain position.
Larger prefix amounts and unsupported positions remain unread.

New starts select profile 6; old drafts and approved revisions keep their pinned
profile and bytes. No database migration, device-store change or dependency is
needed. AI guidance and examples come from the same pinned parser. Suggestions
still require selection and review; no import becomes approved automatically.

## ADR-048 — Version whole-document import tools and preserve review choices

Status: adopted for new assisted-import previews (2026-12-19).

Stitch-only tools leave supplies, gauge and genuine assembly passages outside
native review. New compatible-tool previews use `stitch-import-library/2` and
`stitch-native-plan/2`. Version 1 remains executable for retained requests with
its original schema and system instructions. Both use one metered, consented
request, exact source targets and the same pinned native grammar.

Version 2 adds a `details` builder with a bounded native field choice. The host
adds the field label to the exact source facts; the model cannot replace their
numbers, units or names. Materials/tool/gauge evidence is required. Known
rows, setups, references, instruction fragments and detected crafting work cannot
be reclassified as details. A `manual_step` may keep genuine assembly text as an
existing reviewed prose step, but numbered rows, stitch work and repeats of rows
stay unresolved. Long unchanged passages remain in source review rather than
being truncated. These are suggestions to select and review, never approvals.

The proposal/result storage contract remains version 1. The UI distinguishes
pattern details from manual assembly steps. Source snapshots, counts, rights,
project pins and approval rules are unchanged. No migration is required.
Applying a suggestion refuses to overwrite a different whole-passage correction
or classification already made by the person. Identical choices are no-ops;
fragment changes keep the existing source-bound merge and conflict rules.

## ADR-049 — Optional operator-installed local OCR for scanned sources

Status: implemented locally for image-only PDFs (2026-12-19).

Tesseract's CPU LSTM engine is in the image, with Leptonica's licence notice.
Language weights remain outside source, images and backups. Only an explicit
operator CLI action installs one of six allowlisted `tessdata_fast` packs from
an immutable upstream commit or an offline file, after bounded size/hash
verification and atomic replacement. Recognition downloads nothing. The normal
non-root app user can read packs installed by the CLI. Read-only operator status
is independent of the provider feature flag; member extraction may use installed
data only for that member's own sources.

New PDF import jobs choose a language-specific extractor 1.2 profile. Text-layer
pages keep their text; pages without text try local OCR. Profiles 1.0/1.1 remain
unchanged. The supervised child snapshots and verifies the chosen pack in its
own temporary workspace. Rendering, recognition and layout share the existing
process-group, memory, CPU, output and wall-clock limits; cancellation removes
that workspace. OCR is page-scoped at 200 dpi, 20 MP and at most 50 pages, with
explicit unread-page diagnostics beyond supported bounds.

OCR words keep confidence and geometry; manifests bind the model hash and engine
version. Every recognised page remains uncertain, requiring page/source review
before native approval. No OCR confidence threshold is used to invent or silently
approve stitch instructions. Native instructions, transfer and reading continue
to use their existing immutable, source-bound contracts. No database or device
migration is needed. Standalone image inputs and sparse text-layer scans remain
separate coverage work; heavier AI OCR is not added without demonstrated benefit.

## ADR-050 — Native reading from frozen picture sources

Status: implemented and checked on the local candidate (2026-12-19); broader import acceptance remains.

Additive v0029 stores one immutable `image_readings` sidecar per frozen picture
revision: ordered source asset identities/hashes, their digest, the reading PDF,
renderer profile `image-pages/1` and tool versions. It changes no existing rows,
assets, fingerprints, project pins, source/transfer grammar or device schema.

The supervised `image_pages` child verifies static PNG/JPEG/WebP inputs before
decoding. One orientation-corrected whole picture becomes one PDF page, without
cropping or added text. Header pixel limits, total input limits, the 120-second
deadline and inherited process/memory/output limits bound rendering. Cancellation
and ownership are checked again before landing. No provider or download is used.

Extraction/native foreign keys still anchor the frozen first image. Their public
source identity explicitly names `reading-<id>`, role `reading`, PDF media type
and the actual derived PDF's hash/size. It never claims the PDF was an upload.
Original pictures supply page comparison. Existing PDF/OCR manifests and native
review remain the validation path, including every uncertain-page blocker.

Only explicit approval creates a new carrier revision with the reading PDF and
its page previews beside unchanged pictures. A source-equivalence check ignores
only the sidecar-verified additions to that approved carrier. Source-only shares
gain nothing. Explicit native sharing/remix/publication carries the needed PDF;
Community keeps `images` as the instruction kind. Portable native content and
permission ceilings remain unchanged. A ZIP includes an otherwise missing native
source under `native/source.pdf`, labeled `native_source`, never as an original.

Reading blobs are included in reference accounting and managed backups. Deleting
their source revision drops its sidecar; an approved/project-pinned carrier still
holds its own file references. Restore needs no OCR pack to read stored content
and restarts no work. Missing language data for a new request explains how to ask
the operator for it. Sparse-text-layer scans and distorted photographs remain
quality work; this does not establish general pattern-import acceptance.

## ADR-051 — Source-bound work that is not stitch-count checked

`community-en/7` preserves profile 6's stitch grammar and adds an explicit review
classification for as-written work. A person can classify unresolved prose or an
unknown clause as `work`, with its exact target hash and a private note. The
document retains the original id, text and spans, accounts for the text as
represented, and emits `work_as_written`. No calculated stitch effect is implied.
Top-level work clears known counts; a row containing it has unknown computed
counts. Known parsed work, arithmetic errors, missing sizes and bad references
cannot be reclassified through this choice. Profiles 1–6 and all their approved
bytes retain their semantics.

Work is a native reader step, or a clause in its structured row. It retains sizes,
source comparison, saved places and offline data through the existing contracts;
no device schema change. Profile 7 writes native/transfer format version 2, so
older readers refuse it instead of silently omitting a new node kind. Current
readers accept both formats with their matching known profiles. Additive schema
30 records only new version-2 hashes in immutable `native_formats`; absent rows
mean version 1. Existing content is never read again or relabelled on upgrade.
Descriptors/export identify the actual version, and orphan metadata is swept.
Transfers rederive exactly the same work
without private notes. The reader labels the unchecked count scope explicitly.

Compatible-provider plan/library 3 and JSON proposal 2 may suggest exact work,
but never supply replacement wording for it or approve a pattern. Eligibility is
limited to unread clauses and conservative instruction cues, not arbitrary prose
such as titles, credits or measurement cells. Every validation boundary checks
the consented request and exact source. A previous review choice is preserved.
Fragment work is refused when its row also has wording edits, rather than
guessing how old spans map to generated clauses. Native review handles that case.
Model proposals need explicit selection and ordinary source review. A reduced
diagnostic count alone is not evidence of successful whole-pattern conversion.

## ADR-052 — Website structure and explicitly chosen source sections

The website text serializer preserves short HTML headings and leading bold
labels ending in a colon. It pins profile 7's classifier for the preparation
decision: known instructions/facts and imperative wording are not hidden in
headings. Bare row labels join the next paragraph. Label inspection is bounded;
crochet asterisks remain literal plain text, not rendered Markdown. Original
HTML bytes are unchanged, scripts are not run and other resources are not fetched.
This changes newly prepared sources, not earlier captured/approved content.

Prepared headings offer optional section scopes, at most 200. A scope contains
its children and ends at the next heading of the same or higher level. Offsets
are Unicode code points in the prepared text. The staged API offers scopes only
when that text exactly matches its retained preview. Older or edited staged
sources therefore keep their text without guessed offsets. The default is all
text. Choosing a scope uses the existing explicit text-edit/version mechanism;
full original HTML and prepared text remain in history. Replacing custom edits
asks first, and a late confirmation checks the current Visit. No database or
native format changes are needed for scopes.

AI work cues are shared pure helpers. Numbered instructions, shaping and operative
YO wording are eligible; an abbreviation definition is not an instruction just
because it contains YO. A retained plan-3/JSON-2 request may have offered a more
conservative subset of the current cues. Its exact declared choices remain in
force; fixed library/schema/source fields and any true capability are still
checked. Updating hints never silently grants an old request a new choice.

## ADR-053 — Source-bound reference notes in native patterns

Profile `community-en/8` inherits profile 7's stitch syntax and adds an explicit
`reference` classification for whole unresolved prose. It keeps the wording,
source spans and node identity, with a required private review note. Known work,
obvious imperative prose and unread instruction fragments cannot become
references. Recognized abbreviation definitions in their source glossary are
eligible, while named working rows and stitch operands elsewhere remain work.
The eligibility rules are frozen in the profile; evolving AI cues cannot
reinterpret approved bytes. Profiles 1–7 keep their existing semantics.

Reference nodes stay represented in source accounting and transfer. They appear
under Pattern notes, with original-source comparison and reviewed corrections,
outside working-step navigation and bookmarks. Reading them changes neither
the working place nor counters. They do not participate in stitch arithmetic;
known arithmetic errors remain blocking. Private review notes stay out of
transfers. Profile 8 adds `instructions_missing`: metadata, references or generic
reviewed prose alone cannot be approved as a pattern. Parsed work, explicitly
chosen as-written work or reviewed finishing/assembly is still required.

Profile 8 uses native/2 and transfer/2. The profile guard makes older readers
refuse it explicitly. No existing content, database or device storage is
rewritten. New imports use profile 8; requests bound to earlier drafts retain
their profile. Source-only exports and previously pinned projects stay as before.

Optional AI plan/library 4 and JSON proposal 3 offer `keep_reference` only for
eligible, exact source text. Existing builders remain source-bound; invalid
details suggestions keep their source for review. Free rewrites cannot introduce
numeric values absent from their own passage/context, allowing common spelled
numbers. This is a conservative bound, not proof of faithful interpretation.
Declared conservative capability subsets stay fixed for retained requests.
Applying suggestions preserves earlier human choices and still requires native
review and explicit approval. No model chooses or approves a user's pattern.

## ADR-054 — Explicit section boundaries in wrapped source prose

Profile `community-en/9` retains profile 8's stitch and reference semantics. Its
statement splitter isolates short uppercase label candidates outside bracketed
groups. A candidate must be a single English label of 3–80 characters and at
most eight words, with letters/spaces/hyphens/ampersands, a word of at least
three letters, no recognized instruction and no operative wording cue. Known
headings retain their previous interpretation. Candidates remain unresolved
prose until reviewed; capitalization never silently establishes a section.

An eligible prose item may carry `heading_candidate: true`. A source-bound
classification `as: heading`, with exact target hash and a required private
note, creates an ordinary section from that label. Its following paragraph is
still read and reviewed separately. Invalid or stale choices remain unresolved.
The review screen explains that numbering may restart at 1 in a new part.
Existing counts, known work and arithmetic failures are never relabelled away.

New automatic imports and manually created drafts use profile 9. Retained drafts
keep their original profile. Native/2 and transfer/2 retain the exact choice,
source and section while dropping private notes as usual. Older readers refuse
the unknown profile. No database or IndexedDB upgrade is required.

Optional tool plan/library 5 and JSON proposal 4 add the exact-source heading
choice; prior plan 4/proposal 3 contracts remain unchanged. The current builders
reuse their unchanged instruction/reference builders, retain conservative
capability subsets and earlier review choices, and still require native review
and explicit approval. This is a source-role choice, not automatic phase or
diagram interpretation. It does not establish general import correctness.
Profile-9 readers omit explicitly excluded prose from working steps and places;
the original source and exclusion still travel in the approved document.
Earlier profiles keep their existing places and interpretation.


## ADR-055 — Retained source schematics beside native written instructions

Profile `community-en/10` adds reference figures to profile 9 without changing
written grammar, counts or earlier profile bytes. A figure is an explicitly
chosen PDF page crop, with a public caption and private review note. It is not
a stitch chart and never enters navigation, bookmarks or arithmetic. The owner
must separately confirm that page graphics are supporting schematics; at least
one retained crop on that page is required. Removing it restores the blocking
graphics warning. OCR, text and reading-order failures remain independent.

The supervised native child renders the source-hashed crop using the same
displayed CropBox/Rotate coordinates as chart previews. PNGs are bounded by
count, dimensions and encoded/decoded size and validated with Pillow and hashes.
They are embedded in the existing native/2 content-addressed JSON blob. Stored
pixels are never silently regenerated on reads, checks, approval or transfer.
Caption/note edits reuse an identical crop. This preserves copies, project
pins, offline files, exports and backup references without new database tables,
IndexedDB versions, dependencies or separate sidecar image lifecycles.

The strict portable projection retains PNGs, source identity, crop and caption,
and removes private figure and page notes. Public captions are clearly labelled
in review. Readers for earlier profiles refuse profile 10 rather than dropping
figures. Current readers continue to accept profiles 1–9. New drafts use 10;
retained drafts keep their bound interpretation. Plan/library 5 and JSON 4
retain the same text operations and respect the actual profile; the model is
not sent figure images or private review notes.

This enables useful original schematics alongside native instructions. It does
not establish that every figure is included, interpret diagram symbols, or
prove whole-pattern conversion or physical making. Website images are not
fetched automatically. Supported stitch charts use their existing review path.


## ADR-056 — Source-aware glossary lists and reviewed phase headings

Profile community-en/11 extends 10 without reinterpreting earlier approved bytes.
Known list/marked instructions keep the original source spans, quantities and
arithmetic; formatting prefixes belong to their labels rather than becoming
unread clauses. Asterisks are never stripped as list punctuation. Glossary pairs
in a source glossary can have bullets or ordinal list markers. Explanatory
supplies prose is distinct from imperative continuations, including a command
after a comma or semicolon. References remain outside working navigation.

Web preparation retains short ambiguous HTML phase labels as marked source text.
The current parser requires an explicit, exact-hash heading decision for an
ambiguous marked action label. Known rows/setups still win over the marker;
forward/return pass labels keep their existing section meaning. A chosen section
title omits the marker while source/accounting retain every character. No heading
tag alone establishes that a command is non-working.

Plan/library6 and JSON5 use these actual role capabilities, with the existing
structured instruction builders delegated only for syntax-equivalent operations.
Earlier plan/library1–5 and JSON1–4 stay unchanged. Capability narrowing, exact
source roles, numeric fidelity, preserved prior edits and explicit approval gates
remain. No new database, offline-store version or dependency is required; the
existing native/2 and transfer/2 shapes carry profile11 and retained figures.

This addresses observed glossary/explanatory/phase errors in the owner-requested
Tunisian tutorial. A draft with zero unread text still needs semantic review;
unsupported Tunisian counts remain unknown and no physical-making claim follows.

## ADR-057: Resumable guided import with atomic metadata capture

The default written import presents details, supplies/sizes, instructions and
preview, with the original alongside on desktop and in a panel on small screens.
Advanced review remains available. Guidance is presentation over the existing
source-cards/1 contract, preserving earlier decisions, exact source spans and
unknown stitch counts. It does not add a grammar, provider request or native
document version. A final explicit action still chooses the resulting revision.

Additive v0034 stores private native_import_guides attached to native_drafts.
Optimistic versions protect stage/details saves; a digest guards current pattern
metadata. Intermediate saves do not change the pattern or draft document version.
Final approval binds the guide version and, in the existing SOURCE_LOCK and
write transaction, verifies current source files before applying metadata and
capturing its source snapshot. Previous revisions and project pins are immutable.
Image-reading sidecars can inherit the same stored PDF for the identical images;
their asset references are rebound, never re-rendered. The selected revision's
charts keep their original approvals. Guide rows follow draft expiry/deletion
and managed backup, and never become part of a public transfer.

Reference placement suggestions reuse the native grammar's eligibility rules
in the existing supervised child, after full document/source validation. The
owner-only response names eligible nodes and is bound to the draft's hash and
version, checked again after the child finishes. The browser never substitutes
its own approximation for the parser's definition of a reference note.

The phone layout keeps compact stage navigation and a separate original button
above the editor; controls never float over working text. A focused original
panel has zoom/pan and an explicit return action. iPad landscape uses two panes
under a horizontal stage bar. These are responsive presentation changes with
no offline-store, source, job, consent or approval contract change.

For the first release, source reading is the default for unapproved imports:
PDFs/images open their original and website/pasted instructions open readable
text. The existing saved-text editor provides a separate editable copy, with
original pictures alongside or in a phone panel. Native organisation is optional.
When the owner explicitly requests steps from a changed saved copy, conversion
selects its revision text asset (origin edited) rather than the PDF text layer.
Earlier drafts, originals and project pins stay retained under existing rules.
No schema, provider, grammar or approval boundary changes for this simplification.

## ADR-058: Private folders and audience-bound pattern files

Additive v0035 stores personal folders separately from shared pattern labels,
with one folder per owned pattern. Folder removal only removes membership.
Selection and moves check every owned, confirmed pattern before changing any.

Posts may explicitly attach up to eight source revisions (40 MiB and 100 source
files per selection). A preview binds versions, files, permissions and audience;
confirmation rechecks it in the existing library lock and write transaction.
Every download, including 304, checks the current social policy for the post.
Public sharing requires the applicable public permission and credit. Private
copies retain their existing pass-on limits. Folder names, library identifiers
and unrelated pattern facts are absent from the audience projection.

Post attachments reference immutable source revisions. They do not silently
follow later edits or carry private native approvals. Deleting a source removes
its attachment links. Reports retain one independent ZIP per attached pattern,
within the existing report limits; current post attachments are included in
personal social exports. Backups already reference their revision files. The
existing post rules for audience narrowing, withdrawal, blocks, holds and account
state apply equally to the files. No per-recipient materialised grants are made.

## ADR-059: One file for the same bytes, and shared patterns among one's own

ST-187, owner-directed while Codex was unavailable. A pattern's own PDF and pictures
in /data/recipes are hard links to the read-only (0o440) revision blob with the
same SHA-256, also across people and copies; where no link can be made (another
file system) they stay copies. Linking happens when an original is stored, when a
version is recorded, and once at every start for what is already there
(`python -m app.cli link-files` runs it by hand, with the app stopped: the
library lock is the app's own). Nothing writes into a library
file: an edit writes a new file and replaces it (core/assets.replace), so the
stored blob and every other link keep their bytes; a write into a linked file is
refused by its mode. The store keeps a sound existing blob, with its links,
instead of replacing it, and replaces one whose bytes no longer match its name.
Remixes and edited files are new files. A picture keeps its time of change,
which says whether a pattern's pictures changed (the source fingerprint behind
outdated text, AI jobs and review): a blob with no link yet takes the picture's
time, and a picture whose time differs from a blob already in use stays a copy.
A PDF links whatever its time. The start pass only looks at files linked already,
remembers the files it could not link (/data/.links-tried.json, by inode, size
and time) so that it does not read them again, and stops for good at the first
sign that the file system has no hard links. Trade-off: a file damaged on disk
is damaged for every pattern that shares it, where a copy used to be a second
copy; backups are that copy. Backups are unchanged: they hold both names, and a
restore writes copies that the next start links again.

Sharing a pattern gives access, never a copy; a copy is still the recipient's
own choice where the owner allows it. Patterns shared with a member are shown in
My patterns, under their own patterns, following the same folder and words, and
open as a share. A member may file a share in one of their own folders
(share_folder_members, v49): one folder per share, kept when the owner changes
the share, gone with the share or the folder, never seen by the owner.

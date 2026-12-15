# Stitch Studio architecture

Status: approved engineering direction, 2026-12-15. Product requirements are in
[docs/PROJECT_SPEC.md](docs/PROJECT_SPEC.md). Implementation status is tracked in
[ROADMAP.md](ROADMAP.md) and [docs/PROJECT_STATE.md](docs/PROJECT_STATE.md).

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

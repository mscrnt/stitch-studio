# Roadmap

Current release: **0.1.1**, published and deployed on 2026-12-21. Its simpler
sharing, bulk Community submissions and empty-Projects suggestions are available
for feedback. See [CHANGELOG.md](CHANGELOG.md) for the delivered behavior.

Next release: **0.2.0**, beginning with an optional Ravelry connection, discovery
and personal-library imports. The [0.2.0 plan](docs/RELEASE_0_2_0.md) records the
permission boundaries, implementation order and checks. Development starts from
0.1.1 on `feature/0.2.0-ravelry`; it does not update the live site.

The original [0.1.0 plan](docs/RELEASE_PLAN.md) and the table below retain the
earlier implementation history. Their dates and pre-publication states describe
those checkpoints rather than the current deployed release. Current requirements:
[PROJECT_SPEC.md](docs/PROJECT_SPEC.md). Tickets, reviews and checkpoints are kept
outside the repository.

| Ticket | Priority | Complete vertical slice | Dependencies | Target | State |
|---|---|---|---|---|---|
| ST-001 | P0 | Pinned foundation runs as Stitch Studio: authenticated import/view/start project/counter persistence; safe local container; baseline tests | None | Dec 15 | Complete: 2870328 |
| ST-002 | P0 | Independent project instances, immutable pattern revision pinning, project-specific workbench counters/events, undo/redo and exact resume | ST-001 | Dec 16–17 | Complete: bec2280 |
| ST-003 | P0 | Installable PWA; active project available offline; durable event queue, conflict handling and duplicate-free reconnect | ST-002 | Dec 17–18 | Complete: b479477 |
| ST-004 | P0 | Yarn/tools management, reservations versus actual consumption, shopping list, deterministic basic calculators | ST-002 | Dec 18–19 | Complete: 9118b2e |
| ST-004A | P0 | Phone barcode scanning, existing-stash lookup and reviewed retailer product/link imports | ST-004 | Dec 19 | Complete: 76113e1 |
| ST-005 | P0 | PDF/image/text/Markdown library, permitted website imports, original preservation, search/revisions and portable exports | ST-002 | Dec 19–20 | Complete: d7e26df |
| ST-006 | P0 | Household authorization, admin user management/password recovery, upload limits and consistent backups/tested restore | ST-003, ST-004, ST-005 | Dec 20–21 | Complete: 5501070 |
| ST-007 | P0 | Single-container production image, Compose, Unraid XML, UID/GID, migration/restart/shutdown/health and upgrade documentation | ST-006 | Dec 21–22 | Complete: 87c74ba (combined with ST-008) |
| ST-008 | P0 | Craft-studio visual polish, accessible desktop/tablet/mobile flows, dark mode, hidden advanced modules and full release regression | ST-007 | Dec 22–24 | Complete: 87c74ba (combined with ST-007) |
| ST-008A | P0 owner addition | Curated Community starter patterns, preview, Add to my library and independent personal adoption | ST-008 | Before walkthrough | Complete: dcaf8e7; one correction round |
| ST-009A | P0 original scope | Private project components, progress photos, working-time timer and in-app reminders | ST-008A; after ST-009 preparation commit | Before final acceptance | Complete: 622524b; ADR-013 |
| ST-009C | 0.1.0 | Personal patterns, inventory, tools and shopping; owner isolation, migration and private defaults | ST-009A | Before real household data | Complete locally: 0453bd8; not pushed |
| ST-111 | 0.1.0 | Canonical product version, prerelease identity, consistent app/OCI/package metadata and immutable release promotion | ST-009C | Before named release | Versioning and local 0.1.0 candidate identity verified; final immutable release tags await owner acceptance |
| ST-110 | P0 owner addition | Optional read-only guest browsing, independent public Community policy, open/invite/approval registration | ST-009C, ST-006 | Before social public access | Complete locally: ff71711; not pushed; email gate follows in ST-105 |
| ST-107 | P0 owner addition | Explicit resource sharing, opt-in profiles, project-photo timeline, likes/comments and following; author-selected Public visibility | ST-009C, ST-110, ST-105 | After ownership/access controls | A/B/C complete locally through 96905db; not pushed; release acceptance pending |
| ST-107A | 0.1.0 | Selected inventory/tool/pattern sharing, explicit recipient identity, rights-preserving independent copies and revocation | ST-009C, ST-110, ST-105 | First sharing slice | Complete locally: c7c71f4; not pushed |
| ST-107B | 0.1.0 | Opt-in profiles, photo/text timeline, follows, likes/comments and author-selected audiences | ST-107A | After resource sharing | Complete locally: 68381cb; not pushed |
| ST-107C | 0.1.0 | Blocking, reporting and bounded moderation of shared/public content | ST-107A, ST-107B | Before social acceptance and ST-112 | Complete locally: 96905db; not pushed |
| ST-112 | 0.1.0 | Attributed remixes of Community/shared patterns; user submissions, private review queue and approved Community publication | ST-009C, ST-107, ST-110 | After explicit sharing | Complete locally: c12cd20; not pushed |
| ST-009B | P0 original scope | Row/step crafting views, bookmarks, project full screen, abbreviation lookup, counting keys/wake lock, Home shopping and menu preferences | ST-009C | Before final acceptance | Complete locally: 7134760; not pushed; physical-device checks remain |
| ST-009 | 0.1.0 final | Release candidate, restore rehearsal, owner walkthrough and final acceptance | All 0.1.0 slices in RELEASE_PLAN.md | After product/device work | Local candidate, regression, upgrade/restore and source/license checks complete; owner/device acceptance and publication pending |
| ST-108 | 0.1.0 | Shared approved barcode catalog; private user submissions/corrections, admin review and runtime baseline import | ST-004A, ST-006, ST-009C | After ownership and crafting | Complete locally: eeb2bcb; not pushed; real catalog untouched |
| ST-101 | 0.1.0 | Native pattern reader from source-linked structured drafts: sizes, sections, rows/repeats, supported written/chart parsing and deterministic QA | ST-009B/C | Before final release | Complete locally: written/chart readers, joined editable imports, source comparison, offline places and explicit transfer verified; owner/device acceptance pending |
| ST-101A | 0.1.0 slice | Private source-linked PDF/text extraction, honest layout/OCR diagnostics, preview and export without a model | ST-108; ST-101 preflight | First conversion implementation slice | Complete locally: a578e66; not pushed; no interpreted instructions or native approval in this slice |
| ST-101B | 0.1.0 slice | Strict source-linked written-pattern drafts, bounded deterministic parsing/checks, source comparison and explicit approval into an immutable revision | ST-101A | Before native reader/chart slices | Complete locally: 3f1f48b; not pushed; no provider/OCR execution or project re-pinning |
| ST-101C1 | 0.1.0 slice | Private approved-native reader, size/step/repeat places, source comparison, cues/bookmarks and offline kept projects | ST-101B | Before native transfer and charts | Complete locally: f9b8a3f; not pushed; no share/Community expansion or provider calls |
| ST-101C2 | 0.1.0 slice | Native content through explicit pattern shares, permitted copies/remixes and reviewed Community publishing/adoption with safe source projections | ST-101C1, ST-112 | Before final release | Complete locally: eff34cd; not pushed; exact approved transfer with private notes excluded |
| ST-101D | 0.1.0 slice | Supported structured colourwork/glyph chart conversion, explicit review and pinned chart reading, source comparison, offline places and permitted transfer | ST-101A/B/C | Before provider/OCR slices and final release | D1/D2/D3 complete locally; chart conversion, reading, transfer and release browser checks pass; owner/device acceptance pending |
| ST-101D1 | 0.1.0 slice | Private structured chart conversion, source-linked review, immutable approval, library chart panel, export and recovery | ST-101C2 | Before D2/D3 | Complete locally: reviewed chart conversion/library panel; D2/D3 and release checks also complete; not published |
| ST-101D2 | 0.1.0 slice | Pinned project chart reading, durable size/row/cell/repeat places, cues/bookmarks, offline and old-window preservation | ST-101D1 | Before D3 | Complete locally; upgrade/offline/restore and account-switch checks pass; not pushed |
| ST-101D3 | 0.1.0 slice | Explicit chart sharing, permitted copies/remixes, reviewed Community publication/adoption and source consent | ST-101D2 | Before provider/OCR slices | Complete locally; chosen chart transfer, native copies, upgrade/offline/restore and six-language browser checks pass; not pushed |
| ST-101E | 0.1.0 slice | Native-first import: uploaded files and permitted websites automatically enter extraction/conversion, source-linked review and an explicitly chosen native revision | ST-101D2/D3 | Before final import acceptance | Complete locally: joined manual-native import, batch source-word preservation, resumable optional help and pinned-project reading verified, including the owner cardigan PDF. As-written counts remain unchecked; automatic recognition limits are in IMPORT_COVERAGE.md |
| ST-102 | 0.1.0 | Strong pattern importing using text extraction, practical OCR and optional local/hosted OpenAI-compatible, OpenAI, Claude or Ollama assistance where it improves supported imports; usage/cost controls | ST-101 contract | Before final release | Complete locally: optional provider/Ollama assistance, consent, usage/budgets, operator-only local models and installed-language OCR verified. Assisted results remain editable suggestions; automatic-recognition limits are in IMPORT_COVERAGE.md |
| ST-113 | 0.1.0 | Full English UI voice pass: warm, natural and welcoming copy across all screens, with precise consent, costs, warnings and recovery | Remaining 0.1.0 feature screens | Before final walkthrough and owner acceptance | Complete locally: English screens, help, errors, import/OCR and operator settings reviewed; frontend/six-locale and release browser checks pass; owner walkthrough pending |
| ST-103 | P1 | Authenticated MCP tools over shared services, asynchronous jobs, authorization/cancellation tests | ST-101 | After P0 | Planned |
| ST-104 | 0.2.0 | Optional Ravelry discovery, member sign-in, personal PDF imports and optional AI assistance within the approved access boundaries | Existing account/import services; official API contract | After 0.1.1 | Planning on feature/0.2.0-ravelry; see RELEASE_0_2_0.md. A separate MCP server is not a prerequisite |
| ST-105 | 0.1.0 | SMTP configuration, verified-email activation for open signup and safe self-service password recovery | ST-006, ST-110 | Immediately after ST-110 | Complete locally: e823a73; not pushed; mail-free invitations/admin approval remain available |
| ST-106 | After 0.1.0 | Packaged iPhone client with configurable HTTPS server URL, shared web UI/backend, Mac/Xcode and private-device delivery | Stable web/API candidate, ST-004A | Later release, version not assigned | Owner-deferred; feasibility recorded; no iOS build yet |
| ST-109 | P1 optional | Opt-in voice counting and spoken instructions with permission, privacy and offline-capability review | ST-009B, stable input/session guards | After core release | Backlog; original optional capability |
| ST-201 | P2 | Revisioned structured editor, terminology-aware exports and printable PDFs | ST-101 | After P1 | Planned |
| ST-202 | P2 | Deterministic image/colorwork chart conversion, gauge/palette/yarn mapping and supported-technique exports | ST-201 | After P1 | Planned |
| ST-203 | P2 | Optional ComfyUI concept art/branding and explicitly labeled generated imagery | ST-102 | After P1 | Planned |
| ST-301 | After 0.1.0 | CrochetPARADE/Remesher adapter review, actual supported conversion path and known-good/incorrect benchmark | ST-101 | Later release, version not assigned | Owner-deferred; specified; not integrated |
| ST-302 | After 0.1.0 | Interactive imported/generated 3D models, mesh inspection/preparation and supported exports | ST-301 for conversion; standalone viewer independent | Later release, version not assigned | Owner-deferred; specified; not integrated |
| ST-303 | P3 | Simulation diagnostics/geometry comparison, bounded correction and physical sample records | ST-302 | Experimental | Planned |

Each ticket receives a concrete acceptance specification before assignment.
Owner additions for website imports, export formats, 3D viewing, password recovery,
private ownership and sharing are in the table above.
Planned modules must not be presented as implemented. A failed upstream baseline
is a blocker for Codex to resolve, not permission for Claude to change foundation.
Only blockers, failed criteria, material risks and architectural decisions need
owner escalation; routine implementation/review continues through the handoff.

Tracked inherited release gaps: standard Symbol/ZapfDingbats rendering/diagnosis
belongs to ST-005; consistent password rules and access boundaries to ST-006;
locale/currency defaults and complete crochet wording to ST-008. These remain
explicit work, not capabilities established by the foundation smoke test.

The commits were made again on 2026-12-16, before the first push: docs/COMMIT_IDS.md has the
first and the final IDs, and this table the final ones. The owner authorized publishing the
sources and an interim image. Images from before ST-009C (database version 7 and older) let everybody
with an account use one pattern library, stock and shopping list, so no real data belongs in those.

# Roadmap

Target: Christmas-ready P0 on December 25, 2026. Dates below are targets, not
completion claims. Codex coordinates and reviews; Claude implements. Current
checkpoint: [docs/PROJECT_STATE.md](docs/PROJECT_STATE.md).

| Ticket | Priority | Complete vertical slice | Dependencies | Target | State |
|---|---|---|---|---|---|
| ST-001 | P0 | Pinned foundation runs as Stitch Studio: authenticated import/view/start project/counter persistence; safe local container; baseline tests | None | Dec 15 | Complete: 27428c2 |
| ST-002 | P0 | Independent project instances, immutable pattern revision pinning, project-specific workbench counters/events, undo/redo and exact resume | ST-001 | Dec 16–17 | Complete: a870552 |
| ST-003 | P0 | Installable PWA; active project available offline; durable event queue, conflict handling and duplicate-free reconnect | ST-002 | Dec 17–18 | Complete: 73884a2 |
| ST-004 | P0 | Yarn/tools management, reservations versus actual consumption, shopping list, deterministic basic calculators | ST-002 | Dec 18–19 | Complete: 5c50688 |
| ST-004A | P0 | Phone barcode scanning, existing-stash lookup and reviewed retailer product/link imports | ST-004 | Dec 19 | Complete: 928419e |
| ST-005 | P0 | PDF/image/text/Markdown library, permitted website imports, original preservation, search/revisions and portable exports | ST-002 | Dec 19–20 | Complete: 907daab |
| ST-006 | P0 | Household authorization, admin user management/password recovery, upload limits and consistent backups/tested restore | ST-003, ST-004, ST-005 | Dec 20–21 | Complete: 2648b40 |
| ST-007 | P0 | Single-container production image, Compose, Unraid XML, UID/GID, migration/restart/shutdown/health and upgrade documentation | ST-006 | Dec 21–22 | Complete: c6db863 (combined with ST-008) |
| ST-008 | P0 | Craft-studio visual polish, accessible desktop/tablet/mobile flows, dark mode, hidden advanced modules and full release regression | ST-007 | Dec 22–24 | Complete: c6db863 (combined with ST-007) |
| ST-008A | P0 owner addition | Curated Community starter patterns, preview, Add to my library and independent personal adoption | ST-008 | Before walkthrough | Complete: acb57ff; one correction round |
| ST-009A | P0 original scope | Private project components, progress photos, working-time timer and in-app reminders | ST-008A; after ST-009 preparation commit | Before final acceptance | Implementing; baseline 753d0cd; ADR-013 |
| ST-009B | P0 original scope | Row/step crafting views, bookmarks, project full screen, abbreviation lookup, counting keys/wake lock, Home shopping and menu preferences | ST-009A | Before final acceptance | Queued; original sections 6/7 gaps |
| ST-009 | P0 | Release candidate, restore rehearsal, owner walkthrough and Christmas acceptance | ST-008A, ST-009A, ST-009B | Dec 24–25 | Preparation committed: 753d0cd; acceptance after core follow-ups |
| ST-108 | P1 | Private household yarn barcode reference, admin CSV preview/import and editable scan suggestions; invented fixtures only | ST-004A, ST-006, ST-009 | First post-core-release inventory feature | Reviewed backlog; no real data in Git/image |
| ST-101 | P1 | Native pattern reader from source-linked structured drafts: sizes, sections, rows/repeats, supported written/chart parsing and deterministic QA | ST-009 | After P0 | Specified: tickets/ST-101.md; not integrated |
| ST-102 | P1 | Optional local/remote provider adapters, OCR/vision conversion drafts, privacy consent, bounded correction and AI-outage resilience | ST-101 | After P0 | Local-model private feasibility trial only; not integrated |
| ST-103 | P1 | Authenticated MCP tools over shared services, asynchronous jobs, authorization/cancellation tests | ST-101 | After P0 | Planned |
| ST-104 | P1 | Optional authorized Ravelry/amigurumi discovery with source/license/privacy policy | ST-103 | After P0 | Planned |
| ST-105 | P1 | Optional administrator SMTP configuration and safe self-service email password recovery | ST-006 | After P0 | Planned |
| ST-106 | P1 | Packaged iPhone client with configurable HTTPS server URL, shared web UI/backend, Mac/Xcode and private-device delivery | Stable core, ST-004A | After core release | Feasibility recorded; no iOS build yet |
| ST-107 | P1 owner idea | Opt-in profiles, crafting/photo posts, following feed and follow/unfollow on existing server accounts | ST-008A, stable privacy | After Community/core release | Backlog; requested Dec 16 |
| ST-109 | P1 optional | Opt-in voice counting and spoken instructions with permission, privacy and offline-capability review | ST-009B, stable input/session guards | After core release | Backlog; original optional capability |
| ST-201 | P2 | Revisioned structured editor, terminology-aware exports and printable PDFs | ST-101 | After P1 | Planned |
| ST-202 | P2 | Deterministic image/colorwork chart conversion, gauge/palette/yarn mapping and supported-technique exports | ST-201 | After P1 | Planned |
| ST-203 | P2 | Optional ComfyUI concept art/branding and explicitly labeled generated imagery | ST-102 | After P1 | Planned |
| ST-301 | P3 | CrochetPARADE/Remesher engine adapter evaluation, license review and known-good/incorrect benchmark | ST-101 | Experimental | Planned; not integrated |
| ST-302 | P3 | View attached/imported 3D models, mesh inspection/preparation, supported model exports and construction viewer | ST-301 for conversion; standalone model viewer independent | Experimental | Planned |
| ST-303 | P3 | Simulation diagnostics/geometry comparison, bounded correction and physical sample records | ST-302 | Experimental | Planned |

Each ticket receives a concrete acceptance specification before assignment.
Owner additions for website imports, export formats, 3D viewing and password
recovery are recorded in [docs/REQUIREMENT_UPDATES.md](docs/REQUIREMENT_UPDATES.md).
Planned modules must not be presented as implemented. A failed upstream baseline
is a blocker for Codex to resolve, not permission for Claude to change foundation.
Only blockers, failed criteria, material risks and architectural decisions need
owner escalation; routine implementation/review continues through the handoff.

Tracked inherited release gaps: standard Symbol/ZapfDingbats rendering/diagnosis
belongs to ST-005; consistent password rules and access boundaries to ST-006;
locale/currency defaults and complete crochet wording to ST-008. These remain
explicit work, not capabilities established by the foundation smoke test.

Before the first push/publication: revise local commit messages and remove Claude
Co-Authored-By trailers, as requested by the owner on 2026-12-16. Preserve content
and actual authors, retain recovery refs and an old/new commit-ID mapping, and
verify the rewritten trees. This is scheduled after current finalization.

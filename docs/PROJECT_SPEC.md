# Stitch Studio — Project Specification

## 1. Objective

Build a polished, self-hosted, AI-assisted crochet studio, targeting an initial release on December 25, 2026.

The application should combine:

- Pattern library and project management.
- Interactive crochet workbench.
- Yarn and tool inventory.
- Pattern creation and editing.
- AI-assisted design.
- 2D and 3D pattern conversion.
- Crochet simulation and automated QA.
- MCP integrations.

The application must be useful for everyday crocheting without requiring AI.

Working name: **Stitch Studio**.

Prioritize existing open-source software over reinventing established functionality. Build a cohesive application rather than a collection of disconnected tools.

## 2. Engineering team

We have an existing bidirectional chat handoff system, Context Memory MCP and ComfyUI MCP.

### Codex — Project Manager / Engineering Lead

You are responsible for:

- Requirements, research and architecture.
- Evaluating upstream repositories.
- Engineering decisions and technical specifications.
- Prioritizing and assigning tickets.
- Independent code review.
- QA, security and licensing reviews.
- Managing milestones and release readiness.

Claude is the primary software engineer. Delegate implementation through the existing handoff system.

### Claude — Software Engineer

Claude is responsible for:

- Implementing assigned tickets.
- Integrating upstream components.
- Frontend and backend development.
- Tests and documentation.
- Docker packaging and deployment.
- Resolving defects identified by Codex.

Claude must not independently change approved architecture or expand project scope.

### Development workflow

Codex plans → Claude implements and tests → Codex independently reviews → Claude resolves issues → Codex approves and assigns the next task.

Prefer complete vertical slices over partially implemented modules.

## 3. Token efficiency — mandatory

Both agents must minimize unnecessary token consumption without compromising correctness.

- Treat repository documentation and shared memory as the single source of truth.
- Do not repeatedly transmit this master specification.
- Reference ticket IDs, file paths, commits and relevant requirements.
- Retrieve only context relevant to the current task.
- Do not repeatedly scan the entire repository.
- Prefer targeted searches, diffs and relevant file sections.
- Limit command output and logs to useful results.
- Do not paste entire files into handoff messages.
- Avoid duplicating research or implementation.
- Batch related small tasks where appropriate.
- Preserve existing working code instead of rewriting it unnecessarily.
- Do not generate lengthy explanations of routine engineering decisions.
- Use concise structured handoffs.
- Store durable decisions in Context Memory MCP and detailed specifications in repository documentation.
- Summarize completed work and continue from the recorded checkpoint.
- Run targeted tests during development and broader regression suites at milestones.
- Use deterministic tooling instead of expensive AI reasoning for mechanical checks.
- Escalate only blockers, risks, meaningful architectural decisions or failed acceptance criteria to me.

Token efficiency must never justify skipping essential tests, security reviews or correctness checks.

### Handoff formats

Codex assignment:

```yaml
ticket: ST-001
objective:
requirements:
constraints:
acceptance_criteria:
tests:
references:
```

Claude completion:

```yaml
ticket: ST-001
status:
commit:
changed_files:
tests_run:
test_results:
limitations:
blockers:
```

Codex review:

```yaml
ticket: ST-001
decision: approved | changes_required
findings:
required_changes:
next_ticket:
```

Omit empty fields. Avoid restating information already available in the repository.

## 4. Open-source repositories

Evaluate these before committing to an architecture.

### Application foundations

- https://github.com/ZeetLex/knitting-library
- https://github.com/titandrive/yarnl
- https://github.com/pinkpixel-dev/stitchlet
- https://github.com/aaronphaneuf/stitch_tracker

Knitting Library is the preferred initial candidate because of its FastAPI and React foundation, pattern library, inventory management and project tracking.

Select the actual foundation based on maintainability, feature coverage, security, licensing and integration difficulty.

Reuse other repositories selectively. Do not merge multiple complete applications or competing databases.

### Crochet engines

- https://github.com/stassev/CrochetPARADE — pattern parsing, rendering, simulation and debugging.
- https://github.com/stassev/CrochetPARADE_Remesher — 3D mesh-to-pattern conversion.
- https://github.com/karinsifri/AmiGo — computational amigurumi generation.
- https://github.com/timhutton/crochet-simulator — alternative crochet simulation.
- https://github.com/katxiao/crochet-design — image-assisted amigurumi design.

### Validation

- https://github.com/HeetRanpura/stitchproof — pattern interpretation and deterministic validation.

### Chart creation

- https://github.com/theoleuthardt/stitch-chart-creator
- https://github.com/coooolfire-hub/crochet-chart

### External MCP integrations

- https://github.com/gpaul-mcp/MCP_ravelry
- https://amigurumi.ai/apps
- https://amigurumi.ai/mcp

Validate actual upstream capabilities. Do not assume every repository is production-ready.

Use documented engine adapters so individual components can be replaced.

Review and preserve all license obligations, particularly GPL components. Maintain third-party attributions. Do not assume separating components into processes or containers automatically resolves licensing requirements.

## 5. Preferred technology

- React, TypeScript and Vite.
- Tailwind CSS or suitable existing components.
- FastAPI and Python.
- SQLite with migrations.
- PDF.js.
- Three.js or React Three Fiber.
- Official MCP SDK.
- Pytest, Vitest and Playwright.
- Docker and Docker Compose.

Retain suitable existing architecture rather than performing unnecessary technology migrations.

Avoid Kubernetes, unnecessary microservices and infrastructure that provides little value to a household deployment.

## 6. UX and visual design

Create a welcoming craft studio, not an engineering dashboard.

Use a warm, customizable aesthetic with ivory, sage, dusty rose, lavender and natural tones.

Support:

- Desktop, tablet and mobile.
- Installable Progressive Web App.
- Light and dark modes.
- Accessible typography.
- Large touch targets.
- Distraction-free crafting mode.
- Customizable navigation.
- Offline access to active projects and counters.

Use ComfyUI MCP for original branding, icons, illustrations and design concepts where appropriate.

Navigation:

1. Home
2. Projects
3. Patterns
4. Yarn Stash
5. Tools & Supplies
6. Design Studio
7. 3D Studio
8. Pattern QA
9. AI Assistant
10. Settings

Allow users to hide advanced modules.

## 7. Application functionality

### Home dashboard

Active projects, visual progress, recent patterns, shopping list, completed projects and a Continue Project button that restores the exact previous position.

### Pattern library

Import PDF, images, scanned patterns, Markdown, text, permitted website content and authorized Ravelry content.

Support:

- Search, tags, collections and favorites.
- Automatic thumbnails and duplicate detection.
- PDF viewing, page bookmarks and annotations.
- Full-text search.
- Metadata extraction and OCR.
- Designer, source, difficulty, materials, gauge, hook sizes and dimensions.
- US/UK terminology.
- Pattern revision history and QA status.
- Printable exports.

Always preserve original files separately from generated interpretations.

Respect purchased pattern licenses and user privacy.

### Projects

Support multiple independent projects from one pattern.

Track:

- Planned, active, paused, completed, abandoned and frogged states.
- Current page, section, row, round, stitch and repeat.
- Component completion.
- Progress photographs and notes.
- Materials and pattern modifications.
- Working time and completion dates.

Pin projects to specific pattern revisions.

Automatically save and synchronize progress without duplicating counter events.

### Crochet workbench

Build a dedicated crafting interface with:

- Large current-row instructions.
- Next/previous controls.
- Multiple stitch, row and repeat counters.
- Undo and redo.
- Current-row highlighting.
- Adjustable text size.
- Stitch abbreviation lookup.
- Notes and reminders.
- Project timer.
- Full-screen PDF and structured pattern views.
- Automatic progress recovery.
- Optional screen wake lock.
- Bluetooth keyboard and remote support.
- Optional voice commands and spoken instructions.

Core functionality must work without AI or internet-dependent services.

### Yarn inventory

Track brand, product line, color, dye lot, fiber, weight, yardage, skein quantity, remaining stock, purchase price, storage location, barcode and photos.

Implement:

- Project reservations.
- Consumption tracking.
- Yarn substitution.
- Pattern-to-stash matching.
- Shopping lists.
- Optional AI-assisted label scanning.

Distinguish estimated consumption from actual measured usage.

### Tools and supplies

Manage hooks, hook sets, markers, needles, scissors, safety eyes, stuffing and other supplies.

Provide deterministic calculators for:

- Gauge conversion.
- Hook size conversion.
- Yarn estimates.
- Increases and decreases.
- Resizing.
- Blanket dimensions.
- Granny squares.
- Hats.
- Basic amigurumi shapes.

## 8. Design studio

Provide a structured pattern editor supporting:

- Rows, rounds and repeat blocks.
- Crochet symbols and charts.
- Materials and abbreviations.
- Colors and multiple sizes.
- Assembly instructions.
- Reference images.
- Version history.
- Printable PDF export.
- US/UK terminology conversion.

### Image-to-pattern conversion

Support graphghan, tapestry, C2C, filet and other formats when supported by the selected engines.

Include:

- Image resizing.
- Color quantization.
- Palette selection.
- Yarn color mapping.
- Gauge-aware proportions.
- Editable stitch grids.
- Written instructions.
- Material estimates.
- Chart exports.

Clearly identify unsupported techniques.

### Canonical pattern representation

Define a versioned machine-readable intermediate representation describing:

- Sections and components.
- Stitch operations and placement.
- Consumed/produced stitches.
- Repeats and connectivity.
- Increases/decreases.
- Color changes.
- Front/back loop operations.
- Turning chains and round types.
- Assembly relationships.
- Gauge and dimensions.
- Source references.
- Ambiguous or unsupported operations.

Use this representation for validation, simulation, editing and export.

Never silently discard unsupported instructions.

## 9. 3D studio

Support STL, OBJ, GLB and GLTF import, interactive inspection, stitch graph overlays, construction playback and export.

Prepare imported meshes by checking scale, orientation, manifold geometry, watertightness, complexity and thin features.

Integrate evaluated procedural crochet engines for mesh-to-pattern conversion.

Support adjustable gauge, finished size, stitch dimensions and component separation.

For complex objects, allow individual crochetable parts and explicit assembly instructions.

Do not claim that arbitrary meshes can reliably become valid crochet patterns.

Use ComfyUI for optional original concept art and compatible image-to-3D workflows.

## 10. Pattern QA — primary differentiator

Implement a multi-stage QA pipeline.

### Parsing

Convert instructions into the canonical representation. Flag ambiguity and unsupported operations.

### Deterministic validation

Check:

- Declared versus calculated stitch counts.
- Consumed and produced stitches.
- Repeat expansion.
- Invalid stitch references.
- Row and round continuity.
- Missing instructions.
- Contradictory dimensions.
- Terminology inconsistencies.

Use StitchProof or suitable deterministic components.

### Simulation

Execute supported patterns through CrochetPARADE or alternative simulation adapters.

Produce stitch graphs, approximate geometry, dimensions, shaping diagnostics and available tension warnings.

### Geometry comparison

Where an original target mesh exists, compare reconstructed geometry using suitable metrics:

- Bounding dimensions.
- Surface deviation.
- Silhouette similarity.
- Symmetry.
- Component alignment.
- Volume where applicable.

These are diagnostic measurements, not guarantees of physical accuracy.

### Correction workflow

AI may propose changes based on validation failures.

Each modification must create a new revision, show a diff, rerun applicable tests and preserve prior versions.

Require approval before replacing an active or published pattern revision.

Bound correction retries and resource consumption.

### Physical testing

Allow human testers to record actual gauge, yarn, hook, dimensions, photographs, problems, corrections and outcomes.

QA statuses:

- Draft.
- Parsing incomplete.
- Validation failed.
- Mathematically validated.
- Simulated.
- Human testing.
- Human verified.

Only genuine physical testing can assign Human Verified status.

Never misrepresent simulated geometry as proof of real-world correctness.

Benchmark against original or appropriately licensed known-good patterns and deliberately incorrect variants.

## 11. AI integration

Connect to my existing infrastructure through configurable endpoints.

Providers:

- OpenAI-compatible APIs.
- vLLM.
- Ollama.
- ComfyUI.
- Optional cloud providers.

Do not install duplicate inference services or bundle models in the application container.

Support configurable model names, endpoints, API keys, timeouts, token limits, concurrency, vision and embedding models.

Capabilities:

- Metadata extraction.
- OCR-assisted transcription.
- Pattern explanations.
- Troubleshooting.
- Original design assistance.
- Pattern revisions.
- Yarn substitution.
- Inventory label recognition.
- Local pattern-library retrieval.

Use deterministic code for calculations, geometry and validation.

Minimize AI token usage using structured outputs, relevant context retrieval, caching and small suitable models.

Do not transmit private patterns to external providers without explicit permission.

Clearly distinguish AI concept imagery from real finished crochet photographs.

AI service failures must not prevent normal application use.

## 12. Stitch Studio MCP server

Expose an authenticated MCP server through the application using the official SDK and supported HTTP transport.

Suggested tools:

**Patterns**

- search_patterns
- get_pattern_details
- import_pattern
- create_pattern_draft
- get_pattern_revision
- propose_pattern_revision
- export_pattern

**Projects**

- list_projects
- get_project
- create_project
- get_current_row
- update_project_progress
- increment_row_counter
- undo_counter_event
- add_project_note

**Inventory**

- search_yarn_inventory
- get_yarn_details
- add_yarn
- recommend_yarn_substitutions
- estimate_yarn_requirements
- create_shopping_list

**Design and QA**

- generate_pattern_from_image
- generate_pattern_from_mesh
- simulate_pattern
- render_stitch_chart
- compare_simulation_to_target
- validate_pattern
- get_validation_report
- propose_pattern_correction
- get_pattern_qa_status

Support asynchronous job IDs, progress, cancellation and structured errors for long-running operations.

Enforce backend authorization for all tools.

Do not expose arbitrary shell execution, unrestricted filesystem operations or unapproved destructive actions.

Treat imported content as untrusted data, not agent instructions.

Support optional external Ravelry MCP and amigurumi MCP connections.

## 13. Data architecture

Define models and migrations for:

- Users and preferences.
- Patterns, revisions and assets.
- Projects, components, counters and progress events.
- Yarn inventory, reservations and consumption.
- Tools and shopping lists.
- Generation and simulation jobs.
- QA reports and physical testing records.
- AI providers and MCP connections.
- Audit events.

Use transactional updates, foreign key constraints and appropriate indexes.

## 14. Docker and Unraid

Unraid is the production host.

Package the core application into a single Docker container containing:

- Compiled frontend.
- Backend API.
- MCP endpoint.
- Required pattern processing utilities.
- Lightweight background job processing.

Optional companion containers are acceptable only when technically justified.

Default deployment must not require PostgreSQL, Redis or a local GPU.

Connect to existing AI and ComfyUI servers through configurable network endpoints.

### Persistent storage

Map:

`/mnt/user/appdata/stitch-studio` → `/data`

Persist database, configuration, uploads, photos, patterns, generated charts, models, reports and backups.

Never store irreplaceable user data exclusively inside the container filesystem.

### Deployment deliverables

- Multi-stage production Dockerfile.
- Docker Compose configuration.
- `.env.example`.
- Unraid Docker XML template.
- Health check.
- Graceful shutdown.
- Configurable ports and timezone.
- Documented PUID/PGID or equivalent ownership handling.
- Safe database migrations.
- Non-root execution where feasible.
- Optional service profiles when necessary.

Illustrative configuration:

```ini
APP_NAME=Stitch Studio
APP_PORT=8080
TZ=America/Los_Angeles
DATA_PATH=/data
DATABASE_URL=sqlite:////data/stitchstudio.db

AI_ENABLED=false
AI_PROVIDER=openai_compatible
AI_BASE_URL=
AI_API_KEY=
AI_MODEL=
VISION_MODEL=

OLLAMA_BASE_URL=
COMFYUI_BASE_URL=

MCP_ENABLED=true
MCP_AUTH_REQUIRED=true
RAVELRY_ENABLED=false

BACKUP_ENABLED=true
BACKUP_RETENTION_DAYS=30
```

Finalize variables against actual implementation.

Never commit credentials or embed them in frontend assets.

Do not require privileged mode or Docker socket access.

Document deployment, updates, reverse proxy/HTTPS, private access, configuration and restoration.

## 15. Security and portability

Implement authentication, role-based permissions, protected sessions, upload validation, request limits, safe URL importing, MCP access controls, credential protection and redacted logging.

No telemetry by default.

Provide:

- Scheduled/manual database-consistent backups.
- Configurable retention.
- Downloadable backup archives.
- Tested restoration.
- Portable pattern, project and inventory exports.

Keep the initial deployment private until adequately reviewed.

## 16. Testing

Automate tests for:

- Imports and persistence.
- Project creation and revision pinning.
- Counters, undo and synchronization.
- Offline progress.
- Inventory transactions.
- Gauge and stitch calculations.
- Invalid/unsupported patterns.
- Simulation adapters.
- AI service failures.
- MCP authorization.
- Background job cancellation.
- Docker startup.
- Backup and restoration.

Clearly distinguish implemented, experimental, unsupported and unverified capabilities.

Never report a feature as complete without appropriate evidence.

## 17. Development milestones

### P0 — Christmas-ready application

- Foundation selection.
- Branding and responsive UI.
- Pattern library.
- Project tracking.
- Crochet workbench.
- Yarn/tool inventory.
- Authentication.
- Persistent storage.
- Unraid deployment.
- Backups.

### P1 — AI and QA

- Existing inference service integration.
- AI pattern assistance.
- OCR and structured parsing.
- Deterministic validation.
- QA reports and revision management.
- MCP server.
- Ravelry discovery.

### P2 — Design tools

- Pattern editor.
- Colorwork charts.
- Image-to-pattern conversion.
- Resizing.
- PDF generation.
- ComfyUI integration.

### P3 — Experimental 3D pipeline

- Mesh-to-pattern conversion.
- Pattern simulation.
- Interactive geometry viewer.
- Geometry comparison.
- Bounded correction workflow.
- Physical sample benchmarking.

Complete P0 before risking the Christmas release on experimental technology.

Use feature flags for incomplete functionality. Do not sacrifice data integrity or usability to meet the date.

## 18. Documentation and agent memory

Maintain:

- README.md
- AGENTS.md
- ARCHITECTURE.md
- ROADMAP.md
- CHANGELOG.md
- THIRD_PARTY_LICENSES.md
- SECURITY.md
- TESTING.md
- docs/UNRAID.md
- docs/MCP.md
- docs/AI_PROVIDERS.md
- docs/PATTERN_QA.md
- docs/SIMULATION_LIMITATIONS.md

Use Context Memory MCP for concise durable project checkpoints, architecture decisions, current tickets, approved changes, unresolved blockers and release state.

Do not store redundant copies of entire documents in memory.

## 19. Immediate instructions for Codex

Begin now:

1. Inspect available workspace and MCP capabilities.
2. Evaluate candidate upstream foundations.
3. Select the most appropriate foundation.
4. Record architecture and licensing decisions.
5. Create a prioritized, dependency-aware backlog.
6. Establish repository and testing conventions.
7. Send Claude the first implementation ticket using the existing handoff system.
8. Continue coordinating implementation, review and release.

The desired outcome is a working Christmas-ready application, not merely a design document.

Keep communication concise, preserve progress between sessions and optimize token consumption throughout development.
# Upstream evaluation — 2026-12-15

Evidence: GitHub repository metadata, default-branch commits, actual READMEs,
license files, dependency manifests and targeted source/tests. Source review is
not a security audit or proof of runtime behavior. GitHub `pushed_at` may describe
another ref; the immutable commit below defines the selected foundation.

## Application foundations

| Candidate / reviewed commit | Fit and licensing | Decision |
|---|---|---|
| [Knitting Library](https://github.com/ZeetLex/knitting-library/tree/86eb5ee58ceaee98a5e48274c916bf1bead776bb) `86eb5ee58ceaee98a5e48274c916bf1bead776bb` | Actual MIT LICENSE, FastAPI/React/Vite/SQLite, pattern assets, accounts, viewer progress, inventory, backend tests and viewer/browser tests. Existing frontend is JavaScript. | Selected, subject to ST-001 build/runtime gate. |
| [Yarnl](https://github.com/titandrive/yarnl/tree/d294d6aa7cede90af2242f5fe28b00049e6dd5e8) `d294d6aa7cede90af2242f5fe28b00049e6dd5e8` | Actual MIT LICENSE. Rich crochet viewer/counters/backups; Express and PostgreSQL (`pg`, Compose database service); passwordless default documented. | Not the foundation: contradicts default database/deployment requirements and would require a migration. Consider isolated ideas only. |
| [Stitchlet](https://github.com/pinkpixel-dev/stitchlet/tree/598e3f16becbbdd0cf1b52172fccda051730034a) `598e3f16becbbdd0cf1b52172fccda051730034a` | Actual Apache-2.0 license despite metadata NOASSERTION. TypeScript React/Hono/SQLite, counter/PDF tests and PWA shell. README explicitly says no authentication and describes deleting current DB/uploads on restore. | Not the foundation: adding auth and correcting restore/inventory coverage costs more than extending selected base. Apache notices needed if code is reused. |
| [StitchTracker](https://github.com/aaronphaneuf/stitch_tracker/tree/848d5cb5ab30e76e58f4eb5d585a66f4b119d6b4) `848d5cb5ab30e76e58f4eb5d585a66f4b119d6b4` | Django/React/PostgreSQL; README claims MIT, but root LICENSE fetch returned 404 and metadata had no license. | Not selected: architecture mismatch and incomplete license evidence. No code copying. |

### Selected-base findings and required work

- `app/backend/app/main.py` wires modular routers, while several modules are
  compatibility facades over `core/foundation.py` (1,468 lines at the reviewed
  commit). Retain working behavior; add focused domain modules, not a rewrite.
- `core/foundation.py` uses bcrypt, HttpOnly/SameSite cookies and a CSRF guard.
  This is positive source evidence, not certification. Test auth boundaries and
  uploads; harden unsafe/unused externally reachable routes before release.
- `recipe_viewer_progress` and `recipe_knitting_tools` use recipe/user keys.
  `recipes/repository.py:start_project` rejects a second active instance for the
  same recipe/user. ST-002 must provide independent project-specific state.
- That function also debits/clamps stock when starting a project. ST-004 separates
  reservations, estimates and measured use with transactional stock invariants.
- Foreign keys and WAL are enabled in `get_db`, but it performs legacy migration
  DDL on connections. New migrations require recorded, ordered execution.
- Upstream Docker defaults retain root at runtime and world-writable data/log
  setup. Fix the local default and document bind-mount ownership; do not merely
  relabel PUID/PGID chown as privilege dropping.
- README backup guidance is not an online database-consistent backup feature.
  ST-006 needs SQLite backup API, consistent assets and an actual restore test.
- Upstream pinned dependencies/container digests must resolve and be scanned.
  Preserve lockfiles initially. Report failed pins; no silent broad upgrades.

## Engines and integrations: evaluated, not incorporated

| Upstream | Evidence and integration limit | Planned disposition |
|---|---|---|
| [CrochetPARADE](https://github.com/stassev/CrochetPARADE) | Custom grammar, graph/3D/chart rendering; actual GPLv3 license. README notes large patterns can be slow. | P3 adapter candidate; bounded benchmark, supported-operation mapping and distribution/license review first. |
| [CrochetPARADE Remesher](https://github.com/stassev/CrochetPARADE_Remesher) | Actual `LICENCE` is GPL-3.0-or-later; Rust CLI/WASM. README requires watertight STL and round-based construction; web build omits validator. | P3 candidate only; no arbitrary-mesh guarantee, no assumption of browser validator parity. |
| [AmiGo](https://github.com/karinsifri/AmiGo) | Actual LICENSE is CC-BY-NC-SA-4.0. README warns branching meshes fail and describes interactive GUI steps. | Excluded from default bundle; noncommercial/license and headless adaptation gates. |
| [crochet-simulator](https://github.com/timhutton/crochet-simulator) | Actual GPLv3 license, browser shape demonstrations. | Alternative research benchmark; no production endorsement. |
| [crochet-design](https://github.com/katxiao/crochet-design) | Metadata MIT, drawing/blob detection plus optional Ollama vision and procedural component shapes. | P2/P3 ideas after license/source tests; reuse no bundled inference service or models. |
| [StitchProof](https://github.com/HeetRanpura/stitchproof) | Metadata MIT; README separates model transcription from deterministic stitch arithmetic. Reported accuracy is upstream's own benchmark. | Evaluate deterministic core in P1, with original/licensed fixtures. Do not download/require its 4B model or repeat accuracy claims as our results. |
| [stitch-chart-creator](https://github.com/theoleuthardt/stitch-chart-creator) | Metadata MIT, but current root contents contain only LICENSE; README paths return 404. | No usable implementation observed at reviewed default ref; do not plan an integration on the description alone. |
| [crochet-chart](https://github.com/coooolfire-hub/crochet-chart) | Metadata MIT; README documents deterministic pixel-to-colorwork chart, alternating row directions, written instructions and SVG. | Strong P2 library candidate, pending pinned-source/license/tests. Does not establish C2C/filet support. |
| [MCP_ravelry](https://github.com/gpaul-mcp/MCP_ravelry) | Metadata MIT; README distinguishes public discovery from account-authorized private data. | Optional P1 connector after protocol/auth/privacy and Ravelry access-policy review. No purchased-pattern scraping. |
| [amigurumi.ai apps](https://amigurumi.ai/apps) / [MCP](https://amigurumi.ai/mcp) | Docs list Streamable HTTP, three read-only search/detail/shape-calculator tools. Direct browser GET of MCP endpoint was unavailable; no live MCP handshake performed. | Optional discovery/calculation connector, not an arbitrary mesh generator or pattern redistribution permission. |

Only the selected foundation has an approved immutable import pin. Other entries
are research candidates; verify an immutable source and actual license before
copying code or shipping. Separate processes/containers do not automatically
settle copyleft obligations. Keep third-party content and private patterns out of
external services unless the owner explicitly authorizes the transfer.

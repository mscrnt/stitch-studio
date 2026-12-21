# Test suite review for 0.1.0

Read-only audit, 21 December 2026. Scope: this repository, with detailed
inspection of the library, social, creation, admin preview and browser checks
touched by the owner review work. No tests were removed or sampled, and no CI
selection changed. Repairs to obsolete UI selectors and real regressions are
part of feature verification, separate from this audit.

## Ownership and execution

The repository's AGENTS.md gives the owner acceptance authority. A hidden-file
search found no CODEOWNERS or maintainer file declaring separate package
owners. That does not establish ownership of dependencies or other repositories;
those were outside this audit. There are no BFD packages or DCC test hosts here.

The relevant execution paths are:

| Layer | Actual selection | Distinct signal |
|---|---|---|
| Backend | `.github/workflows/image.yml`: `python -m unittest discover -s tests` inside the candidate, with disposable data and an explicit OCR pack | API contracts, permissions, migrations, process cleanup, retained files |
| Scenario subprocesses | Wrappers such as `test_social.py` and `test_library.py` launch fresh Python processes | Clean startup, persistent state and real routes without module-state leakage |
| Frontend unit checks | Explicit `test:identity`, `test:projects`, `test:library`, `test:stash`, `test:household`, `test:viewer` commands in `app/frontend/package.json` | Synchronisation, parser/reader bounds, identity, source policy and calculations |
| Browser | `scripts/smoke_compose.py`; image CI selects the default everyday suite | Rendered controls, input, focus, media loading and application joins |
| Focused browsers | Library, native, AI controls, catalog, stock and scan were also selected locally for this work | Feature-specific journeys, account switching, upgrade and restore |
| Packaging/publication | `scripts/test_release.py`, `scripts/test_publication.py`, `scripts/check_package.py`; image/release workflows | Artifact identity, source completeness, refusals, installation and publication mechanics |

The Docker frontend build runs `npm run build`. It does not imply that the
separate unit tests or TypeScript checks ran. Those were run explicitly for this
review. The focused browser suites are not all selected automatically by CI.

Static AST inventory at source `c8218ee`: 49 discoverable backend test modules
contain 390 named test methods. Thirty scenario modules contain another 516
named methods. These are inventory counts, not an executed total: subprocess
wrappers, inherited methods, subtests, skips and configuration affect execution.
In particular, one wrapper is not one scenario. `test_social.py` has three
wrappers, with 20 cases in `social_scenarios.py`; `test_library.py` has five
wrappers, with 28 cases in `library_scenarios.py`. The two admin preview scenarios
run through the household wrapper. A full expanded CI-case census was not run.

The six frontend unit commands collected 204 cases for this review. The separate
navigation browser checks six languages, two themes, four widths and three main
views: 144 layout combinations, plus interaction checks. These combinations are
not 144 additional unit test functions. No matrix reduction is proposed.

## Recommendations

| File / test | Behavior | Decision | Evidence / reason | Risk |
|---|---|---|---|---|
| `test_stitch_foundation.py::test_every_private_route_rejects_anonymous_requests` and `privacy_scenarios.py` | Signed-out refusal versus another member's private resource | Keep both | A 401 route sweep cannot establish owner isolation or identical missing-resource answers | High |
| `test_library.py::test_v34_upgrade_keeps_every_row_and_file_and_adds_empty_private_folders_and_post_links`, household v36 upgrade, and browser upgrade phases | Rollback/crash preservation versus continued work after an image change | Keep | Equal database rows do not prove that a cached browser resumes safely | High |
| `social_scenarios.py` attachment/deletion scenario | Audience access, source deletion, retained project and report bytes | Keep, extend in place | The existing scenario now has both a pinned and an unpinned source. It failed before the deletion fix; no extra scenario was needed | High |
| `test-pattern-creation.cjs` | Stage changes, keyboard submit, retained input and retry after an unknown reply | Keep | Server replay tests cannot catch the UI creating a fresh operation id after a network error | High |
| `test-admin-preview.cjs` and `admin_preview_scenarios.py` | Browser storage/media isolation versus server read-only authority | Keep both | A denied PUT does not prove that the ordinary tab's offline work stayed separate or the target's PDF rendered | High |
| `test-scan-browser.cjs` | Real barcode frames, form suggestions and camera cleanup | Keep, repair stale selectors | The suite caught lost barcode hints; a parser-only test would miss that display regression. A transient scanning state is observed without depending on screenshot timing | Medium |
| `test-mobile-navigation-browser.cjs` full language/theme/width matrix | Overflow, accessible navigation and contextual Add | Keep | No evidence establishes equivalence of the layout combinations. Smaller sampling would be a separate owner decision | Medium |
| `test_publication.py` shell cases and `test_release.py` Python planner cases | Shell artifact checks versus planning/API boundaries | Keep both environments | Windows passed 20 publication cases with five shell-tool skips and 34 release cases with one skip. Linux CI must retain the bash/jq checks | High |

No removal or rescoping shortlist meets the evidence bar, so no cleanup pilot is
proposed. Net case reduction: zero. Sampling: zero. Moves between layers: zero.
Fewer CI executions: zero. Backend process tests remain in standalone Python.

Practical efficiency comes from extending the nearest scenario and selecting
affected suites after a change. Earlier green evidence keeps its original source
and image identity; it is not relabelled as a fresh full regression. The complete
release matrix, third-party test internals, mutation coverage and live-provider
quality were not exhaustively audited here. No CI speed improvement is claimed.

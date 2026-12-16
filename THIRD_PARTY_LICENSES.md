# Third-party licenses and provenance

ST-001 imported 211 files from Knitting Library at
`86eb5ee58ceaee98a5e48274c916bf1bead776bb` under its actual MIT license:
<https://github.com/ZeetLex/knitting-library/blob/86eb5ee58ceaee98a5e48274c916bf1bead776bb/LICENSE>.
Preserve the full license and copyright notice (2026 Kjetil Ihrstad), and record
the imported files, source commit and local modifications. Do not copy upstream
secrets, Git history, agent instructions or local configuration over ours.

The import manifest records source paths/blob IDs and source/local SHA256 hashes;
Codex independently checked all 211 entries against the pinned source during
review 1. Local modifications are recorded, not represented as upstream bytes.
ST-001 implementation revision 2 passed correction review; its finalization
commit is pending. This is not distribution approval for the whole release.

## Current dependency inventory

Inventory snapshots from the first ST-001 image/build are under
`docs/licensing/`. They are evidence of declared licenses, not a claim that every
distribution obligation has been completed. Backend environment metadata can
include development tooling; the final release inventory must distinguish the
actual shipped packages and record native package versions/source packages.

| Component | Observed version | License / treatment |
|---|---|---|
| Knitting Library source | pinned commit above | MIT; full original notice in LICENSE |
| react-pdf | 10.4.1 | MIT; preserve package notice |
| pdfjs-dist | 5.4.296 | Apache-2.0; retain license and applicable notices |
| zxing-wasm | 3.1.9 | MIT; retain notice. Barcode reader, shipped as its own `.wasm` file |
| zxing-cpp | compiled into zxing-wasm 3.1.9 | Apache-2.0; retain license and applicable notices. Only the reading part is used, without zint |
| @types/emscripten | 1.41.6 | MIT; types only, not shipped |
| lucide-react | 0.379.0 | ISC; retain copyright/permission notice |
| DM Sans / Playfair Display (@fontsource) | 5.2.8 | OFL-1.1; retain font licenses and any reserved-name conditions |
| font-liberation | image package snapshot | OFL-1.1; preserve font license |
| font-dejavu | 2.37-r6 | Bitstream Vera license, with changes in the public domain; retain the notice. Embedded in part in the PDFs that the app makes from text |
| Foxit Symbol and Dingbats fonts | from pdfjs-dist 5.4.296 | BSD-3-Clause (PDFium authors); `LICENSE_FOXIT` is shipped beside them |
| reportlab | 5.1.3 | BSD; retain notice. Its sample fonts are removed from the image |
| markdown-it-py / mdurl | 4.3.0 / 0.1.2 | MIT; retain notices |
| charset-normalizer | 3.5.3 | MIT; needed by reportlab |
| Poppler / poppler-utils | image package snapshot | GPL-2.0-or-later; native programs are actually shipped in the image |
| cairo | image package snapshot | LGPL-2.1-or-later OR MPL-1.1, as declared by the package |
| nss / certifi | image/environment snapshot | MPL-2.0, as declared by package metadata |
| libjpeg-turbo | image package snapshot | BSD-3-Clause AND IJG AND Zlib |

The application's MIT notice does not make its complete container MIT-only.
ST-007's packaging/release gate must include the complete applicable license and
notice bundle, versioned native/runtime inventory, and corresponding-source or
other required distribution arrangements for the actual shipped components.
Keep this gate explicit before distributing an image; do not assume invoking a
GPL program in another process/container removes its obligations. Experimental
engine integration remains a separate review and is not authorized by the
presence of the inherited Poppler utility.

For every shipped direct/transitive package or copied asset: record package,
version/source, license, required notice and incorporation method. Include
frontend dependency/PDF.js notices, fonts and container/native utilities. A
repository's top-level license does not establish all dependency/asset licenses.
Generate dependency inventories from the actual installed locks, not guesses.

No other candidate is approved for copying yet. See
[docs/UPSTREAM_REVIEW.md](docs/UPSTREAM_REVIEW.md). GPL components require a
specific source/distribution/notices plan before inclusion. AmiGo is
CC-BY-NC-SA-4.0, not a permissively licensed replacement. StitchTracker's README
claim alone is insufficient license evidence. Purchased patterns and reference
images are user assets with their own restrictions, not application source.

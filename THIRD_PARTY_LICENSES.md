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
This is not distribution approval for the whole release.

## Current dependency inventory

The image itself carries the inventory: `/licenses/inventory.tsv` is written while
the image is built, from what is installed in it and from the modules that the
frontend build really used. It names 193 packages with version, license and source.
[licenses/README.md](licenses/README.md) explains the folder and is part of it.
`scripts/check_package.py IMAGE --part image` compares the list with the image and
the lock files, and the notices and sources that `scripts/third_party.py` collected with both. The snapshots under `docs/licensing/` are from the first ST-001
image and include development tools; they are history, not the release inventory.

Alpine's repositories move: between two builds on 2026-12-16 `sqlite-libs` went from
3.54.1-r0 to -r1. Python and npm packages, both base images and the sources of the app
are fixed. So an inventory belongs to one image, never to a commit.

| Component | Observed version | License / treatment |
|---|---|---|
| Knitting Library source | pinned commit above | MIT; full original notice in LICENSE |
| react-pdf / pdfjs-dist | 10.4.1 / 5.4.296 | MIT / Apache-2.0. In the lock file, but no code of theirs is in the build; only the two Foxit fonts below are |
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
The image has no `licenses` label for that reason, and its description says so. Do not
assume invoking a GPL program in another process/container removes its obligations.

## Gate before an image is given to anybody else

Running the image in the owner's own household distributes nothing. Passing it on, also by
a registry or as a file, does. State on 2026-12-16:

| Requirement | State |
|---|---|
| App license and Knitting Library notice | In the image |
| Notices of the 84 npm packages, fonts and the barcode reader | In the image |
| Notices of the 38 Python packages and of Python | In the image, as their packages ship them. Pillow's includes the libraries inside it |
| Full text of every license that an Alpine package names | In the image, from Alpine's SPDX package |
| Own copyright notices of the Alpine packages | In the image, from the sources of their 57 recipes. Five recipes have none in their source: alpine-base, alpine-baselayout, alpine-keys, ca-certificates, krb5-conf. Their license texts are in `spdx/` |
| Notices of the Rust libraries inside bcrypt, cryptography, pydantic_core and watchfiles | In the image, for all that their lock files name. One has none in its source: wit-bindgen-rt 0.39.0, whose lock entry is for WebAssembly |
| Source of the GCC library that four Python packages bring along (`*.libs/libgcc_s`) | Collected: Alpine 13.2.1_git20240309 (bcrypt), Alpine 14.2.0 (cryptography), GNU 12.4.0 (pydantic_core, watchfiles). The inventory cannot name the recipe commits of the two from Alpine, so the newest recipe of exactly that version was taken |
| Complete source of the GPL, LGPL and MPL programs, in the versions of the image | Collected: the whole folders of 20 recipes, with patches, scripts and links, and their archives, 534 MB with the three above, every file checked. It is not in Git or in the image |

### How the sources are kept

`python scripts/third_party.py INVENTORY --cache DIR` reads public archives from a fixed list of addresses and accepts a
file only with the checksum that its distributor recorded: in the Alpine recipe, on PyPI, in `Cargo.lock`, or in the
inventory. GNU publishes only a signature for GCC 12.4.0. It was checked once, with the key that gcc.gnu.org names, and
the checksum of that file is in the script. Nothing that was downloaded is run. `corresponding-source.tar` in DIR is the
bundle that has to go with the image. The same sources always make the same archive, and
`python scripts/third_party.py --check DIR/corresponding-source.tar` compares it with the list inside it.

Nothing in the folder of a recipe is left out: something other than a file or a link stops the collector, and so does a
script that a recipe installs and that is not there. One entry is a link: `alpine-baselayout.post-upgrade` leads to
`alpine-baselayout.post-install`. It is in the archive as a link, and in `sources.tsv` with its target.

**Not in the archive:** Alpine's own build tools (`abuild`) and the other packages that a recipe needs while it is built,
and the sources of parts under licenses that do not ask for them. Those sources are only listed, with `no` under
`in_archive`.

### Before passing the image on

1. Build it, and let `scripts/check_package.py IMAGE --part image` confirm that notices and sources belong to exactly this
   image. When Alpine's versions have moved, collect again and build again.
2. Give `corresponding-source.tar` with it, at the same place.
3. A person decides. These checks show that files are there and belong together. They are no legal review.

Experimental engine integration remains a separate review and is not authorized by the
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

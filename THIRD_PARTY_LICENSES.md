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
frontend build really used. It names every package with version, license and source;
how many there are belongs to that one image.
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
| oauthlib | 4.0.1 | BSD-3-Clause; retain notice. Builds the OAuth requests and reads the token answers of members' Ravelry connections; no dependencies of its own |
| Poppler / poppler-utils | image package snapshot | GPL-2.0-or-later; native programs are actually shipped in the image |
| cairo | image package snapshot | LGPL-2.1-or-later OR MPL-1.1, as declared by the package |
| nss / certifi | image/environment snapshot | MPL-2.0, as declared by package metadata |
| libjpeg-turbo | image package snapshot | BSD-3-Clause AND IJG AND Zlib |

The application's MIT notice does not make its complete container MIT-only.
The image has no `licenses` label for that reason, and its description says so. Do not
assume invoking a GPL program in another process/container removes its obligations.

## Gate before an image is given to anybody else

Running the image in the owner's own household distributes nothing. Passing it on, also by
a registry or as a file, does. State on 2026-12-16, after PUBLICATION-PREP-001:

| Requirement | State |
|---|---|
| App license and Knitting Library notice | In the image |
| Notices of the 84 npm packages, fonts and the barcode reader | In the image |
| Notices of the Python packages and of Python | In the image, as their packages ship them. Pillow's includes the libraries inside it |
| Full text of every license that an Alpine package names | In the image, from Alpine's SPDX package |
| Own copyright notices of the Alpine packages | In the image, from the sources of their 57 recipes. ca-certificates has them at the beginning of two files. Four have none: alpine-base, alpine-baselayout, alpine-keys, krb5-conf |
| Notices of the Rust libraries inside bcrypt, cryptography, pydantic_core and watchfiles | In the image, for all that their lock files name. One has none: wit-bindgen-rt 0.39.0, whose lock entry is for WebAssembly |
| The five sources without a notice | `stated.tsv` in the image has the license in the words of their recipe or `Cargo.toml`, the checksum of that file and the people it names. The texts are in `spdx/`. No copyright line was invented |
| Source of the GCC library that four Python packages bring along (`*.libs/libgcc_s`) | Collected: Alpine 13.2.1_git20240309 (bcrypt), Alpine 14.2.0 (cryptography), GNU 12.4.0 (pydantic_core, watchfiles). The inventory cannot name the recipe commits of the two from Alpine, so the newest recipe of exactly that version was taken |
| Complete source of the Alpine packages, whatever their license | Collected: the whole folders of all 57 recipes, with patches, scripts and links, and their archives |
| What these recipes are built with | Collected: the recipes and sources of everything under `makedepends`, and of `build-base` and `abuild`, as the same Alpine release has them on the day of the collection. 98 more recipes |
| Source of the Python packages under the GPL, LGPL or MPL | Collected. Today that is certifi |

### How the sources are kept

`python scripts/third_party.py INVENTORY --cache DIR` reads public archives from a fixed list of addresses and accepts a
file only with the checksum that its distributor recorded: in the Alpine recipe, on PyPI, in `Cargo.lock`, or in the
inventory. GNU publishes only a signature for GCC 12.4.0. It was checked once, with the key that gcc.gnu.org names, and
the checksum of that file is in the script. Alpine's archives come from its distfiles. When an archive is not there yet,
the script names the address that its recipe gives, bound to the file's name and the recipe's checksum, and asks there after
the distfiles. Today that is apk-tools 3.0.14. That address refuses GitHub's runners, so for 0.1.0 only its unchanged archive,
read there with that checksum, is in `.github/release-inputs/`, and `image.yml` puts it into the cache first (see the README there). Nothing that was downloaded is run. For the image of 2026-12-16 the result is one
archive of 1.6 GB, `corresponding-source-1.tar` in DIR, with 1077 files and 6 links. Above 1.9 GB there would be a second one, because a file in a
release of GitHub has to be smaller than 2 GiB. The same sources always make the same archives.

`python scripts/third_party.py --check DIR/corresponding-source-*.tar --inventory INVENTORY --licenses licenses` compares the archives with the list
inside them, reads every recipe once more, and fails when a file, patch, script, archive or build input that it names is missing, when a
package of the image has no source or another version, and when the folder of notices belongs to another collection.

Nothing in the folder of a recipe is left out: something other than a file or a link stops the collector, and so does a
script that a recipe installs and that is not there. A link is in the archive as a link, and in `sources.tsv` with its target.

**Not collected:** what the build tools were built with themselves, the source of packages under licenses that only ask for
their notice (the npm packages, and most Python packages), and the build environment of the Python packages that come
compiled, beyond their own source, their Rust libraries and `libgcc_s`.

### When an image is published

[The workflow](.github/workflows/image.yml) builds the image, collects for exactly the packages in it, builds its last step again with
these notices, and runs the checks above and `scripts/check_package.py` on it. Only then do the archives, the inventory and their
checksums go into the release of that commit, and only after that the image goes to the registry. They stay there as long as the image does: do not
delete the one without the other. The folder `licenses/` in Git is the collection for the packages of 2026-12-16 and can be
older than the one in a published image.

These checks show that files are there and belong together. They are no legal review.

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

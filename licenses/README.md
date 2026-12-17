# Licenses of the software in the Stitch Studio image

Stitch Studio itself is under the MIT License, see `LICENSE`. It is built on Knitting Library by
Kjetil Ihrstad, whose notice is part of that file. **The image as a whole is not under the MIT
License.** It also holds separate programs and libraries under their own licenses.

In the image this folder is `/licenses`:

```sh
docker run --rm --entrypoint cat IMAGE /licenses/inventory.tsv
docker create --name stitch-licenses IMAGE && docker cp stitch-licenses:/licenses . && docker rm stitch-licenses
```

| Here | What |
|---|---|
| `inventory.tsv` | Everything that is installed: version, license, source, and where its notice is. Made while the image is built |
| `npm/` | Notices of the JavaScript packages and fonts in the web page |
| `python/` | Notices of the Python packages, with those of the libraries inside them where the package includes them |
| `cpython/` | Python |
| `alpine/` | Notices of the Alpine packages, by the name of their source package. From their sources, or from Alpine where it offers them |
| `rust/` | Notices of the Rust libraries that bcrypt, cryptography, pydantic_core and watchfiles name in their lock files. Some of them may only be needed to build these packages |
| `gcc/` | Notices of GCC, for the copies of its `libgcc_s` that the same four packages bring |
| `sources.tsv` | Every file in `corresponding-source-N.tar`: its address, size, checksum and mode. A link in a recipe is there with its target. `part` is `image` for what is in the image, and `build` for what is only needed to build that |
| `build-inputs.tsv` | What each Alpine recipe says it is built with, and which recipe in the archives that is. `*/3.24` are the tools that every recipe of that Alpine release is built with |
| `stated.tsv` | The sources that have no notice of their own: the license that they name, where they name it, and the people |
| `spdx/` | The full text of each license that the list names for an Alpine package, for example `spdx/GPL-2.0-or-later.txt`, and for a source in `stated.tsv` |
| `/usr/share/fonts/foxit/LICENSE_FOXIT` | The symbol fonts for patterns that do not bring their own |

## Programs under the GPL and similar licenses

The image contains, among others, Poppler (GPL-2.0-or-later), which draws the pages of PDF
patterns, BusyBox and apk-tools (GPL-2.0-only), Readline and GDBM (GPL-3.0-or-later), Cairo
(LGPL-2.1-or-later or MPL-1.1), NSS and NSPR (MPL-2.0) and the GCC runtime libraries. They
are unchanged builds of Alpine Linux. Stitch Studio runs Poppler as a separate program; that
does not remove what its license asks of whoever passes the image on.

Each line of `inventory.tsv` for an Alpine package names the commit of its build recipe. `sources.tsv`
lists everything in the folder of that recipe, and its source archives, with their checksums.

**Whoever gives the image to somebody else** must also give, or offer as those licenses say, the
complete source of these programs in exactly these versions. A link to this list is not enough.
An image from `ghcr.io/mscrnt/stitch-studio` has it in the [release](https://github.com/mscrnt/stitch-studio/releases) of its commit, as
`corresponding-source-1.tar` and so on, with checksums. The label `org.opencontainers.image.revision` of the image names the commit. For an
image of your own, `scripts/third_party.py` in the sources of the app collects it. Using the image in your own household does not ask for that.

## Parts inside other packages

- The barcode reader `zxing_reader.wasm` is zxing-cpp (Apache-2.0, see `spdx/Apache-2.0.txt`), compiled into zxing-wasm (MIT).
- Pillow brings its own picture libraries. Their notices are in its license file.
- bcrypt, cryptography, pydantic_core and watchfiles contain Rust libraries, and a copy of GCC's `libgcc_s`. Their packages
  do not include those notices. They are in `rust/` and `gcc/`.
- The sources of alpine-base, alpine-baselayout, alpine-keys, krb5-conf and the Rust library wit-bindgen-rt have no notice of their
  own. `stated.tsv` says what they name as their license, and its text is in `spdx/`. Nothing was made up in place of a notice.
- ca-certificates has no file for its terms, but notices at the beginning of two files. They are in `alpine/ca-certificates/`.

`THIRD_PARTY_LICENSES.md` in the sources of the app says how this is collected and checked.

## Fonts in PDFs that the app makes

A PDF made from a text pattern contains the letters it uses from the DejaVu fonts. Their license
(Bitstream Vera, with additions in the public domain) allows that, also in a PDF that is sold.
DM Sans and Playfair Display (SIL Open Font License 1.1) are used only on the screen. Liberation (SIL
Open Font License 1.1) and the Foxit fonts (BSD-3-Clause) are used only to draw the pages of
patterns that do not bring their own fonts.

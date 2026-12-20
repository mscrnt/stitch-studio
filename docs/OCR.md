# Reading scanned pattern pages

Stitch Studio can read image-only PDF pages with local Tesseract OCR. This is
optional and uses the server's CPU, without sending pattern pages to a provider.
The original PDF stays unchanged. Native import still needs your review and
explicit approval; OCR can misread stitch names, punctuation and numbers.

The image includes the OCR engine, but **no language weights**. The operator
chooses which languages to install. Under **Settings → Patterns**, an
operator can see the available packs, their download size, licence and readiness.
This status page does not download anything. Local LLM access remains separate
and operator-only.

## Installing a language

Run inside the app container as its usual non-root user:

```sh
python -m app.cli ocr-languages
python -m app.cli ocr-install en --download
```

For Docker Compose, prefix these commands with `docker compose exec app`.
Choose `en`, `de`, `fr`, `es`, `hu` or `no`. Each command installs only that
language. English is about 3.9 MiB. These are Tesseract's `tessdata_fast` LSTM
packs under Apache-2.0, pinned to upstream commit
`87416418657359cb625c412a48b6e1d6d41c29bd`.
The exact URLs, sizes, checksums and licence links are in
[models.json](../app/backend/app/ocr/models.json).

For an installation without internet access, download the exact file listed
there elsewhere, copy it into the container, then run:

```sh
python -m app.cli ocr-install en --from-file /tmp/eng.traineddata
```

Both paths check the full size and SHA-256 before replacing an installed pack.
A failed or interrupted replacement keeps the earlier pack. Recognition uses
a verified private snapshot of the pack, so changing a shared file cannot
change a job halfway through. There is no executable model installer, arbitrary
download URL or download during recognition.

Packs live under `DATA_ROOT/models/ocr/<pinned-commit>/`. They are excluded from
Git, image build inputs and managed backups. A restored library keeps its OCR
text, native drafts and approved results, but the operator reinstalls language
packs before recognising new scans. The same data volume keeps its packs across
a container recreation. To stop offering a pack, the operator can remove its
corresponding `.traineddata` file; stored results do not depend on it.

## Using OCR in an import

New native imports of English PDFs use the pinned local OCR profile. Pages with
a readable text layer keep that text; pages without one try the installed
language. Without a ready pack they stay visibly unread and need a source or
operator attention. Nothing downloads automatically, and nothing is approved.

For an explicit **Extract source text** request, choose an installed language
under **Language for scanned pages**. Leaving it on **Read the existing text
layer only** keeps the earlier extraction behaviour. English native instruction
recognition remains the supported written grammar; OCR of another language is
source text for review, not a claim that its instructions can be interpreted.

OCR pages retain word boxes in the displayed PDF's coordinates, word confidence,
the model hash and engine version in their `stitch-source/1` manifest. Every OCR
page is marked uncertain, even at high confidence. Compare it with the original;
native review blocks approval until the page decisions are resolved. Charts and
schematics still need their separate chart review.

The profile reads at 200 dpi, up to 20 million pixels per page and 50 OCR pages
per extraction. The existing 500-page source, word/output limits and supervised
process time/memory limits still apply. An oversized page or exhausted OCR page
allowance remains unread with a diagnostic; it is never silently treated as a
successful empty page. Cancellation ends the process group, including Tesseract,
and its private files are removed by the supervisor.

This first path handles image-only PDFs. A partly scanned page with a small
text layer, rotated photographs, handwriting, mixed diagram/text layouts and
standalone picture imports need further coverage. OCR is not used to solve
semantic problems in already-readable instructions.

## Verification

`test_ocr` checks explicit, atomic offline installation, changed data, source
geometry, word confidence, an absent pack and strict manifest validation.
Its real-engine case runs when `STITCH_TEST_OCR_MODELS` names explicitly prepared,
verified data. It recognises an invented image-only crochet PDF, preserves its
numbers and produces source-linked native rows with a review blocker. The same
prepared data extends the existing conversion API case; ordinary tests never
download language packs.

The extraction browser suite keeps its existing text-layer cases and adds the
real OCR choice and warning when given a pack:

```sh
python scripts/smoke_compose.py --suite extraction --no-build \
  --image YOUR_CANDIDATE --ocr-language-data /path/to/eng.traineddata
```

It also checks retained OCR results across recreation and restore, with language
data absent after restore. A clean fixture is a functional check, not a promise
of recognition quality for every scan.

# Export format

This describes the JSON file and the ZIP package that Stitch Studio makes from one
pattern or one project. The other exports are ordinary files: the original files, the
text as `.txt` or `.md`, and a PDF.

An export is for taking a pattern or your own work along. It is not a backup of the
library, and Stitch Studio cannot read it back in yet.

## Version

`schema` is `"stitch-studio/export"` and `version` is `1`. The version goes up when the
meaning of a field changes or a field is removed. New fields may appear without that, so
ignore the ones you do not know.

## The ZIP package

| Path | Content |
|---|---|
| `manifest.json` | The description below. The JSON export is the same without the files |
| `originals/01-<name>` … | The files exactly as they arrived, in their order |
| `images/01-<name>` … | The pictures as they are now. Only there when pages were turned, cropped, reordered or removed |
| `text/pattern.txt` or `text/pattern.md` | The readable text, when there is one |
| `photos/001-<date>.jpg` … | The progress photos of a project, the earliest first. Never in the export of a pattern |
| `terms.txt` | Whose pattern it is and its terms in full. Only there for a copy of a Community pattern |

Names are made safe for any computer. `filename` in the manifest is the original name.
To check a file, compare its SHA-256 with the manifest:

```sh
python -c "import hashlib, json, sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); \
print(all(hashlib.sha256(z.read(f['path'])).hexdigest() == f['sha256'] for f in json.loads(z.read('manifest.json'))['files']))" pattern.zip
```

## The manifest

| Field | Meaning |
|---|---|
| `exported_at` | When the export was made |
| `pattern` | `id`, `title`, `description`, `kind` (`pdf`, `images` or `text`), `categories`, `tags`, `details`, `community` |
| `pattern.details` | `source_name`, `source_url`, `designer`, `difficulty`, `materials`, `gauge`, `hook_sizes`, `dimensions`, `terminology` (`us` or `uk`). `null` means that nobody stated it |
| `pattern.community` | `null`, except for a copy of a Community pattern: `entry_id`, `version`, `adopted_at`, `title`, `attribution`, `permission`, `terms_name`, `terms`, `tested` (`false` means that nobody has confirmed making it) and `language`. They describe the version that was copied, whatever was edited since |
| `revision` | `id`, `number`, `origin` and `captured_at` of the version that was exported, or `null` for the pattern as it is today |
| `text.state` | Where the text comes from: `original`, `website`, `edited`, `extracted` (read from a PDF) or `generated` (by AI recognition). With `none` (a scan), `pending` (not read yet) or `failed` there is no text, and `content` is `null` |
| `text.format` | `plain`, `gfm-v1` (Markdown) or `legacy` (Markdown from an earlier version) |
| `text.unreadable_characters` | Letters whose meaning the PDF does not give |
| `files[]` | `role` (`original`, `edited_image`, `text`, `terms` or `progress_photo`), `path` (ZIP only), `filename`, `media_type`, `sha256`, `size` |
| `files[]` of an original | Also `origin` (`upload`, `paste`, `website`, or `found` for files from before originals were recorded), `source_url` and `added_at` |
| `files[]` of a progress photo | Also `caption`, `taken_on` (a date, or empty) and `added_at`. The picture as the app stores it, without the place where it was taken |
| `project` | The project below, or `null` |
| `included`, `excluded` | What is in this export and what is deliberately not |

Labels (`categories` and `tags`) are today's, also for an older version, because versions do
not record them.

## Copies of Community patterns

Their terms go along with every export, also when somebody took them out of the text: the JSON has them in
`pattern.community`, the ZIP also as `terms.txt`, and text, Markdown and PDF end with them if they do not contain them
already. The original files stay byte for byte as they were. If none of them contains the terms, the download is a ZIP
with the files and a `terms.txt`.

## A project

Only its owner can export a project; administrators cannot. The pattern in it is the
version the project keeps, not today's.

`project` holds `id`, `name`, `status`, `started_at`, `finished_at`, `updated_at`, the
visible `counters` (`key`, `label`, `value`), `counter_revision`, `notes` and
`reading_position`, which since schema version 15 also names the chosen step as `cue`. These came later:

| Field | Meaning |
|---|---|
| `parts[]` | `name`, `done`, `done_at` |
| `reminders[]` | `note`, `due_at`, `state` (`open`, `done` or `dismissed`), `settled_at` |
| `work[]` | `started_at`, `ended_at`, `note`, `source` (`timer` or `typed`). Removed times are not in it |
| `worked_seconds` | The time that these stretches cover together, so overlap counts once |
| `working_steps[]` | Your own steps, in order: `id`, `label`, `body`, and their place in the kept version of the pattern: `source` (`pdf`, `images`, `text`, or empty for none), `asset`, `page`, `page_offset`, `zoom`, `quote`. They are your words, never part of the pattern |
| `bookmarks[]` | `id`, `name` and the same place fields. A bookmark always has a place |

All times are UTC.

This is what the server has saved. Counts, notes and times that still wait on a phone or in another
browser are not in it. The app says so before you download when it knows of any on this device.

## Never included

| In `excluded` | Meaning |
|---|---|
| `page_pictures`, `thumbnails` | Pictures that the app draws from the files |
| `drawings_and_bookmarks` | Drawings on the pages and bookmarks |
| `other_revisions` | Other versions of the pattern |
| `other_projects` | Your other projects. Nothing of other people is in an export |
| `stock_and_materials` | The stash, what a project holds or used, and the shopping list |
| `accounts_and_settings` | Accounts, sessions, passwords, settings and the database |
| `text_not_available` | The pattern has no readable text, for example a scan |
| `project_state` | A pattern was exported, not a project |
| `file_contents` | The JSON export names the files but does not contain them |

## Extracted source text

**Extract source text** on a pattern gives two downloads for each finished extraction. Both are yours alone, and neither is a checked or converted
pattern: they describe the text that was read from one file of one saved version.

**Download text** gives `<pattern> - source text v<N>.txt`: a heading that says what it is, the version, the file and its SHA-256, the state, then
each page after a line `===== Page <n>/<total> =====`, in the proposed order (or the order of the PDF tool, if that was chosen). Pages that need
OCR, uncertain order and pictures are said in lines that begin with `!`. Possible headers, footers, page numbers and margin text are marked in brackets.

**Download JSON** gives `<pattern> - source v<N>.json`, the manifest itself. `schema` is `"stitch-source"` and `version` is `1`. It describes
extracted text only, never what a chart, picture or drawing shows. Version 1 is exact: each object has the fields below and no others (only
`decoded_sha256` of a text file and a region's `reason` are optional); numbers are finite, counts, sizes and offsets are whole numbers and never
`true` or `false`, and every hash is 64 lowercase hexadecimal characters. Every count, hash and offset agrees with the rest of the manifest, and the
`source` and `extractor` agree with the extraction that made it. A manifest that breaks any of this is refused before it is stored and again before
it is shown or downloaded. A new field means a new version.

| Field | Meaning |
|---|---|
| `extraction_id`, `created_at` | Which extraction, and when it was asked for |
| `source` | `recipe_id`, `revision_id`, `revision_number`, `asset_id`, `role`, `filename`, `media_type`, `sha256` and `size` of the file that was read |
| `extractor` | `name`, `version`, the `tools` used with their versions (`poppler` for a PDF, none for a text), the `settings` and their `settings_sha256` (SHA-256 of the settings as compact JSON with sorted keys) |
| `conventions` | Pages are numbered from 1 in file order; in a text file a form feed starts the next page. Boxes are `[x0, y0, x1, y1]` in PDF points (1/72 inch) from the top left of the page as it is displayed, after its rotation. Offsets and lengths count Unicode code points |
| `kind`, `status` | `pdf` or `text`; `complete`, `partial` (some pages need OCR) or `needs_ocr` (no page has text) |
| `counts` | Pages, words, lines, regions, characters, pages with uncertain order and pages that need OCR |
| `diagnostics` | What applies to the whole file, for example that only the text layer was read |
| `pages[]` | `number`, `width`, `height`, `images`, `text_layer`, `status` (`ordered`, `uncertain`, `needs_ocr`), `layout` (`single`, `two_column`, `raw`, `none`, `text`), `words`, `lines`, `regions`, `original_order`, `proposed_order`, `diagnostics` |
| `words[]` | `id`, `text`, `bbox`, in the order of the PDF tool. Every word is in exactly one line |
| `lines[]` | PDF: `id`, `words`, `bbox`, `text` (the words joined by one space). Text: `id`, `number`, `start`, `end`, `text` and `eol`, the line ending; joining every line with its ending gives the text back exactly (`decoded_sha256`) |
| `regions[]` | `id`, `kind` (`body`, `heading`, `header_candidate`, `footer_candidate`, `page_number_candidate`, `margin`, `blank`), `lines`, `text`, its `sha256` and `length`. PDF: also `bbox`, and a `reason` for candidates and margin text. Text: also `start` and `end`, those of its first and last line. Every line is in exactly one region |
| `decoded_sha256` | Text only: SHA-256 of the decoded text, which the lines rebuild exactly |
| `original_order`, `proposed_order` | The lines in the order of the tool, and the regions in the proposed reading order. Where the order is uncertain, both follow the tool |

## Your product suggestions

**Download my suggestions** under **My product suggestions** in the stash gives `product-suggestions.json`: everything you suggested for the
shared product catalog, and nothing of the catalog itself or of anybody else. `schema` is `"stitch-studio-catalog-suggestions"` and `version` is `1`;
the same rule about new fields applies.

| Field | Meaning |
|---|---|
| `exported_at` | When the file was made, in UTC |
| `days` | How many days a declined or withdrawn suggestion is kept |
| `suggestions` | Each suggestion: `id`, `kind` (`new` or `correction`), `state` (`pending`, `approved`, `rejected` or `withdrawn`), its barcode, the revision it corrects, the revision it became, its dates, `purged` when its details were deleted, and `rounds` |
| `rounds` | Each version that you sent, with the product details (`fields`), what a reviewer wrote to you (`feedback`) and when it was decided. Rounds whose details were deleted have `kept: false` and no details |

The file never names who reviewed a suggestion, and it has no lots, amounts, places or pictures, because none are ever sent.

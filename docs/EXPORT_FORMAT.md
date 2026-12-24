# Export format

This describes the JSON file and the ZIP package that Stitch Studio makes from one
pattern or one project. The other exports are ordinary files: the original files, the
text as `.txt` or `.md`, and a PDF.

Native import progress is workflow metadata, not a new instruction format.
Approved written instructions and charts continue to use the formats documented
below, with their exact reviewed bytes and source references. Selecting a native
import result does not change existing project pins, approval records or original
files. Unsupported input remains a draft; exporting it does not make it approved.

An export is for taking a pattern or your own work along. It is not a backup of the
library, and Stitch Studio cannot read it back in yet.

Personal folder names and membership stay out of pattern and project exports,
shares and posts. Managed database backups retain them. The personal social ZIP
also includes the source files currently attached to the person's posts, under
`patterns/`, with title and credit in `social.json`. Post file answers always
check the current audience before returning bytes or a cache response. These
attachments contain the selected source files; native transfers continue to
use their existing explicit selection and validation.

## Version

Patterns written in Stitch Studio use the existing `stitch-native/2` work-card
format with the `source-cards/1` profile. Each step preserves the author's
paragraph verbatim; no stitch count is inferred. Supplies and creator fields
travel as the revision's stated details. The ordinary text export includes the
written sections. Creation receipts are private workflow metadata and are not
included in pattern shares or exports.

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
| `charts/chart-1.stitch-chart.json` … | The approved charts of the version, in their order. See [Charts](#charts) |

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
| `pattern.provider_origin` | Only for a pattern imported from your own Ravelry library: `provider` (`"ravelry"`), `restriction` (`"private"`), `title`, `credit`, `source_url` (its Ravelry pattern page, or empty) and `added_at`. It is for your own use: Stitch Studio does not share, remix or publish it. The PDF file itself carries no such mark, so a copy of it outside Stitch Studio is yours to keep private |
| `revision` | `id`, `number`, `origin` and `captured_at` of the version that was exported, or `null` for the pattern as it is today |
| `text.state` | Where the text comes from: `original`, `website`, `edited`, `extracted` (read from a PDF) or `generated` (by AI recognition). With `none` (a scan), `pending` (not read yet) or `failed` there is no text, and `content` is `null` |
| `text.format` | `plain`, `gfm-v1` (Markdown) or `legacy` (Markdown from an earlier version) |
| `text.unreadable_characters` | Letters whose meaning the PDF does not give |
| `native` | Only for a version with a written pattern: `schema`, `version`, `sha256`, `size`, `advisory` (notes that remain), `source_revision_number` (the version it was read from) and `source_file_sha256`. One approved in this library also has `approved_at`; its file is `native/pattern.stitch-native.json` in a ZIP. One that was passed on to you (`schema` `"stitch-native-transfer"`, see [below](#passed-on-written-patterns)) has `received_at` and `reviewed_before_transfer` (`true`) instead; its file is `native/pattern.stitch-native-transfer.json`. Either way `included` names `approved_written_pattern` |
| `charts[]` | Only for a version with approved charts, in their order: `position` (from 0), `schema` (`"stitch-chart"`), `version` (`1`), `sha256`, `size`, `title`, `scope` (`"selected_region"`: one region of one file), `source_file_sha256`, `source_media_type`, `source_kind`, `page` (`null` for a picture), `source_revision_number` (the version it was read from), `advisory` (notes that remain), `approved_at` and `kept_from_earlier_version`. Then `included` names `approved_charts` |
| `files[]` | `role` (`original`, `edited_image`, `text`, `terms`, `native`, `native_source`, `chart` or `progress_photo`), `path` (ZIP only), `filename`, `media_type`, `sha256`, `size` |
| `files[]` of an original | Also `origin` (`upload`, `paste`, `website`, or `found` for files from before originals were recorded), `source_url` and `added_at` |
| `files[]` of a chart | Also `source_file_sha256` and `page` |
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

Only its owner can export a project through ordinary account access. An administrator's
explicit read-only **View as user** preview can read and download the same files
for support, while changes remain blocked. The pattern in an export is the version
the project keeps, not today's.

`project` holds `id`, `name`, `status`, `started_at`, `finished_at`, `updated_at`, the
visible `counters` (`key`, `label`, `value`), `counter_revision`, `notes` and
`reading_position`, which since schema version 15 also names the chosen step as `cue`, and since schema version 19 the place in the
approved written pattern as `native` (see below), or `""` for none. These came later:

| Field | Meaning |
|---|---|
| `parts[]` | `name`, `done`, `done_at` |
| `reminders[]` | `note`, `due_at`, `state` (`open`, `done` or `dismissed`), `settled_at` |
| `work[]` | `started_at`, `ended_at`, `note`, `source` (`timer` or `typed`). Removed times are not in it |
| `worked_seconds` | The time that these stretches cover together, so overlap counts once |
| `working_steps[]` | Your own steps, in order: `id`, `label`, `body`, and their place in the kept version of the pattern: `source` (`pdf`, `images`, `text`, or empty for none), `asset`, `page`, `page_offset`, `zoom`, `quote`. They are your words, never part of the pattern |
| `bookmarks[]` | `id`, `name` and the same place fields. A bookmark always has a place |

Since schema version 19 the place fields of steps and bookmarks also have `native`: `""`, or a place in the approved written pattern of
the kept version, and then `source` is empty. A place in the written pattern is an object: `v` (`1`), `document` (the SHA-256 of the
approved file), `size` (the size, counted from 0 in the order of the pattern's sizes), `node` (the step's id in the document), `range` (the
row within that step, from 0) and `repeats` (the turn of each repeat in that row, `node` and `turn` from 0, outermost first). In
`reading_position` it also has `view` (`native` or `source`, what was shown); in a step or bookmark it may have `quote`, words from that
step. It is reading progress, never a count. It only means something with the very document it names.

### Patterns added to a project

Since schema version 41 a project can have other patterns of yours added to it beside its own. A project's ZIP or
JSON export then has `attachments[]`, one for each, in the order they were added. It is `[]` when there are none, and it
is never in the export of a pattern. Each has:

| Field | Meaning |
|---|---|
| `id`, `added_at` | The link between the project and that pattern, and when it was made |
| `pattern`, `revision`, `text`, `native`, `charts` | As at the top level: the version that was kept when it was added, not today's |
| `files[]` | Its files, as at the top level. In a ZIP their `path` starts with `attachments/NN/`, `NN` counting from `01` |
| `reading_position` | Where you are in it, with the same fields as the project's own, without `cue` |

Steps, bookmarks, counters and notes belong to the project's own pattern only. A single file (`original`, `pdf`,
`text`, `markdown`, `textpdf`) is of the project's own pattern only, as before. A reader that does not know
`attachments` can ignore it; nothing else changed.

All times are UTC.

This is what the server has saved. Counts, notes and times that still wait on a phone or in another
browser are not in it. The app says so before you download when it knows of any on this device.

## Never included

| In `excluded` | Meaning |
|---|---|
| `page_pictures`, `thumbnails` | Pictures that the app draws from the files |
| `drawings_and_bookmarks` | Drawings on the pages and bookmarks |
| `private_pattern_notes` | Your own notes on the pattern. They stay yours, also in a share or a Community submission |
| `other_revisions` | Other versions of the pattern, besides those kept by the project and its added patterns |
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
| `original_order`, `proposed_order` | The lines in the order of the tool, and the regions in the proposed reading order. Extractor 1.0 keeps tool order where uncertain. Extractor 1.1 may propose column/table-row order while retaining the uncertainty warning and original line order |

Extractor `1.0` and its settings remain supported without changing stored results.
The earlier `community-layout/1` (extractor `1.1`) remains available unchanged.
That profile separates horizontal areas at blank gaps of more than 2.5 usual line
heights, proposes columns within each area, and keeps cells of a visual row together
within a proposed column. Edge cells aligned with at least two body segments stay
with that row. Consecutive geometric neighbours may form paragraphs on uncertain
pages; overlapping or sideways text remains separate. Tables and ambiguous columns
still require review. No words, measurements or diagram labels are silently removed
or interpreted. Text-file decoding is unchanged. The job binds the chosen version
and exact settings hash; unknown versions or mismatched settings are refused.

The retained `community-layout/2` profile uses extractor `1.3`.
It finds gutters from all line edges, allowing up to 15% of lines to span a
gutter and requiring at least three lines and 10% of the text width on each side.
This keeps unequal instruction/caption columns separate without mistaking a
short row-label strip for a column. Spanning text still closes a column band.
Visual rows stay together on ambiguous pages too, with their uncertainty warning;
the original words, lines and tool order remain exact. Overlapping/sideways text
keeps the earlier conservative treatment. No stitch meaning is inferred here.

New imports and source extractions choose `community-layout/3` (extractor `1.5`).
It keeps a value-aligned continuation with its preceding visual row and groups
smaller side paragraphs separately. A narrow label strip is not treated as a
separate reading column. Font, alignment and spacing thresholds are recorded in
the profile's settings. Separate paragraphs after a gap stay separate, and
earlier table, overlap, rotation and reading-order warnings remain. All original
words, lines and tool order are unchanged. Versions 1.0 through 1.4 retain their
settings hashes and their earlier layout behavior.

## Written patterns

A written-pattern draft and an approved written pattern are one JSON document, `schema` `"stitch-native"` and `version` `1`. **Download
draft (JSON)** gives `<pattern> - draft <D> (v<N>).stitch-native.json`, which is not approved; **Download written pattern** and the
version's download give `<pattern> - v<N>.stitch-native.json` of an approved version. Both are yours alone. The document is portable: it
holds the text it was read from and hashes, never the ids of your library, accounts or files.

Version 1 is exact, like `stitch-source/1`: each object has the fields declared for its parser profile and no others. The whole document is
checked again before it is stored, shown, downloaded or approved, by reading it again from its source and review and comparing byte for byte.
A field change requires a new document or parser-profile version; an existing profile's fields never change. Unsupported profiles are refused.

| Field | Meaning |
|---|---|
| `conventions` | Offsets count Unicode code points, `[start, end)` within one source region and never before a combining mark; quantities are `{"n"}` for every size or `{"per_size"}` with one entry per size label, `null` where the source gives none; "N more times" works a repeat N + 1 times; a turning chain counts only where the text says so |
| `source` | The source that was read: `kind`, `media_type`, `file_sha256`, `file_size`, `manifest_sha256`, `extractor_version`, `pages` (number, status, pictures), `regions` (id, kind, page, the exact `text`, its `sha256` and `length`), `other_files` of the version (role, media type and hash only) and `provenance` |
| `settings` | `craft` (`knitting` or `crochet`), `language` (`en`), `terminology` (`us`, `uk` or `unknown`) and where the terms came from |
| `sizes` | Whether sizes were declared, and every label in order |
| `sections[]` | Headed parts, each with `items`: `sizes`, `meta` (materials, yarn, needles, hook, gauge, notions, terms; per size where given), `setup` (cast on, chain, magic ring), `row` (rows or rounds, a range and side, its clauses, the count the pattern states and the count computed for each size), `ref` (repeat rows: `rows` names the `from`, `to` and `unit` it works again, `row` or `round`, as the pattern says) and `prose`. A line under a materials, yarn, needles, hook, gauge or notions heading without a label of its own is metadata only in a complete form: for gauge, `<n> sts [and <n> rows]` (or `<n> rows`), an optional `=`, `to`, `over`, `per` or `in`, a measure in cm, mm or inches with an optional second measure in brackets, then optionally `square`, `on <n> mm needles` or `hook`, `[worked] in <stitch pattern>` and `after blocking`; for the others, a line made only of quantities, units and a declared list of material words (yarn and fibre, needle, hook, marker, holder, button, stuffing and similar) that names at least one of them. Anything else the subset does not read stays `prose`, unresolved until a person decides; a label (`Gauge: ...`) or a correction makes it metadata. Clauses are stitches, repeats (`times` or `more_times`) and `unknown` text. Every node has its `source` spans |
| `review` | The person's decisions: `corrections` (target statement, its hash, the new text and a reason), `classifications` (a passage kept as `prose`, or `excluded` with one of `page_furniture`, `decoration`, `photo_caption`, `duplicate_text`, `not_instructions`, and a note) and `pages` (`order_reviewed`, `not_instructions`, `graphics_decorative`, `graphics_photo`, with a note). A corrected row keeps the author's `stated` count and adds `corrected_stated` |
| `accounting[]` | Every character of every region, once: `represented` by a node, `excluded` with a reason (whitespace, punctuation or a decision), or `unresolved` |
| `diagnostics[]` | `id`, `code`, `severity`, and where it applies (`node`, `size`, `page`) with `values`. `blocking` ones prevent approval, for example `size_value_missing` where an instruction gives no number for one size (`4 (-, 8)`) or `row_overlap` where a row number comes again without a new part or cast-on; `advisory` ones (an unknown count, text kept as written, an unstated turning chain, other files of the version, text left out) stay with an approved pattern |
| `summary` | Counts of blocking and advisory diagnostics, of characters by disposition, and `approvable` |

## Passed-on written patterns

When you share a pattern, send it to Community or remix your own, you can choose to pass on an approved written pattern with it. Nothing
goes unless you choose it, and only an approved one of the version you are sending. The person it goes to gets it as a version of their
copy of its own. Its document is `schema` `"stitch-native-transfer"` and `version` `1`. The export of that version has it as
`native/pattern.stitch-native-transfer.json`.

It is not the approved document with parts taken out. Each time, a new document is made from named fields only:

| Field | Meaning |
|---|---|
| `grammar` | `{"schema": "stitch-native", "version": 1}`: the rules it was read with. A document of other rules is refused, never read again |
| `conventions`, `settings`, `sizes`, `sections`, `accounting`, `diagnostics`, `summary` | As in [Written patterns](#written-patterns): exactly the instructions and counts that were approved |
| `source` | `kind`, `file_sha256`, `file_size`, `media_type`, `extractor_version`, `settings_sha256`, `pages`, `regions` and `scope` (`"selected_file"`). All of the source wording goes along, so that every place in the instructions still points at the words it came from. The pattern's file goes along with the share or the Community version and says the same |
| `decisions` | `settings`, `corrections` (`id`, `target`, `target_sha256`, the corrected `text`, and `explanation`: words the sender wrote for the person it goes to, at most 500 characters, or `null`), `classifications` (`id`, `target`, `target_sha256`, `as`, `reason`) and `pages` (`id`, `page`, `decision`) |
| `provenance` | `{"conversion": "reviewed_before_transfer"}`: somebody reviewed this conversion before it was passed on. Not who, and not when |

**Never in it:** the reasons you gave for your corrections, your notes on classifications and pages, the hash of your approved document,
the extraction's manifest and its identities, your pattern's other files, your library's ids, who approved it and when. An explanation
is written by the sender for this audience, and goes no further: passed on again, a document carries only the new sender's explanations.

**Its source.** Only the one file the approved written pattern was read from is covered (`scope`). Other files of the pattern are not
described in it.

**How it is checked.** Before it is stored, shown or passed on again, every field of `source` and `decisions` is checked for its exact
type and value: hashes, sizes, known kinds and statuses, the limits of an extraction, and pages and regions that agree with each other.
Then the document is made again from nothing but its own source regions and decisions, with this app's rules, and must be the same byte
for byte, and approvable. It cannot check that the source wording is what the file says: the file is not read again.

**What "reviewed" means.** Somebody looked through the conversion of the written source into these instructions. It is not a test of
the pattern by knitting or crocheting it: nobody has confirmed that it works up as written.

**A version of its own.** A received written pattern belongs to a new version of the copy, so the versions and projects you had are
not changed: a project stays on the version it was started on, and the fingerprints of earlier versions stay as they were. A version
of a Community pattern that has a written pattern is told apart from one without by its fingerprint; versions without one keep theirs.

## Charts

A chart is read from a region that you choose on one page of a PDF, or of a picture, of a saved version. A chart draft and an approved
chart are one JSON document, `schema` `"stitch-chart"` and `version` `1`. **Download this draft** gives
`<pattern> - chart draft <D> (v<N>).stitch-chart.json`, which is not approved; **Download chart** in **History** gives
`<pattern> - v<N> chart <n>.stitch-chart.json` of an approved one. Both are yours alone. The document holds hashes of the file and
the words read near the chart, never the ids of your library, accounts or files.

Version 1 is exact: each object has its fields and no others, with limits (at most 200 × 200 cells, 64 colours or symbols, 12
sizes, 32 repeats, two deep). The whole document is checked again before it is stored, shown, downloaded or approved, by working out
`derived`, `diagnostics` and `summary` again from `detection` and `review` and comparing byte for byte. A new field means a new
version.

| Field | Meaning |
|---|---|
| `profile` | How it was read: `name` (`"stitch-chart-extract"`), `version` and `settings_sha256`, the hash of the exact settings. Settings are only ever added, so an older chart is always read with its own |
| `detection` | What was read, before any decision: `source` (`kind`: `pdf_vector` for drawn shapes, `pdf_glyph` for symbols in the text, `pdf_raster` or `image_raster` for a picture with ruled lines; the file's `media_type`, `file_sha256` and `file_size`, `page`, the `region` and optional `legend_region` in the page's points or the picture's pixels, its `frame` and whether it has a `text_layer`), `grid` (`columns`, `rows`, the edges, and `inferred` when some lines were worked out), `observed` (each distinct colour or symbol: `id`, `kind` `fill`, `glyph`, `empty`, `mark` or `merged`, its colour or text and how many cells), `cells` (an observation per cell, top left first, as drawn), `texts` (words in and near the region), `suggestions` (row numbers printed beside the grid) and `preview` (the hash of a picture of the region) |
| `review` | Your decisions: `grid` (the hash of `detection`, once you confirmed the cells), `construction` (`flat` or `round`), `craft` (`knitting`, `crochet` or `other`) and `terminology` (`us`, `uk` or `not_applicable`, never converted), `title`, `sizes` (in the pattern's order), `typed` (legend words you typed for a picture without text, marked as typed), `legend` (what each observation means: `colour`, `symbol`, `no_stitch`, `background` or `absent`, with its `key`, the legend words it came from and, for a symbol, the single-cell operation on the right and wrong side), `distinct` and `merge` (near colours told apart or taken as one, measured with CIE76), `rows` (side, direction and printed number of each row), `repeats` (axis, columns, rows, how many times, per size or unknown, and the repeat it is inside), `counts` (stitch counts the pattern states), `cells` (corrected cells, each with a reason), `notes` and `outdated` |
| `derived` | The cells after corrections and merges, each row's `counts` (cells, and stitches used and made where the legend says; a colour alone says nothing about stitches) and the list of `corrections` with what was read before |
| `diagnostics[]` | `code`, `severity`, `count`, up to 50 `cells` and a `ref`. `blocking` ones prevent approval: unconfirmed grid, construction, terms or rows, a colour or symbol without a meaning, empty cells nobody explained, cells that could not be read as one thing, near colours not decided, missing legend words or wrong-side meanings, numbering out of order, a stated count that differs, and repeats that cross or leave the chart. `advisory` ones stay with an approved chart: unknown stitch counts or repeat times, typed words, corrected cells, outdated decisions, inferred lines and counts that could not be compared |
| `summary` | Counts of cells, observations, unmapped and unresolved ones, corrections, blocking and advisory diagnostics, and `approvable` |

**What is read.** Colourwork drawn as filled squares in a PDF, symbol charts whose symbols are characters of the PDF's text, and pictures
or scanned pages with clearly ruled, evenly spaced lines. A region with curves, more than one grid or no ruled lines is refused, as are
cells with several colours or symbols at once: those stay unresolved for you to correct one by one. Nothing is guessed from a model.

**A version of its own.** Approving a chart makes a new version of the pattern with the same files and everything the version had,
each with its own approval, and the chart. Approving a written pattern or another chart on that version keeps the charts; editing the
pattern's files makes a version without them. A project stays on the version it was started on. Since schema 23, charts can also be
chosen explicitly for a share or Community submission, as described below.

### Charts passed on: stitch-chart-transfer/1

A chart chosen for a share or Community submission has sibling schema `stitch-chart-transfer`, version `1`. Its canonical UTF-8 JSON
contains `schema`, `version`, `profile`, `detection`, `review`, `derived`, `diagnostics`, `summary`, `provenance` and `explanations`.
The material grid, source text, legend, sizes, directions, repeats, corrections and counts are unchanged. `review.notes` is empty,
`review.outdated` is zero and correction notes use a fixed placeholder. Optional fresh explanations, keyed `row:column`, are written
for this audience. `provenance.conversion` is `reviewed_before_transfer`; it contains no person, private approval hash or time and
does not say the recipient reviewed or physically tested the pattern. The bounded validator re-derives and byte-compares the document.

The exact source file must go with the selected chart. Its content is not redacted: the preview warns about this and sharing asks
for confirmation. Received charts appear as `charts` in library/project JSON and as `charts/*.stitch-chart-transfer.json` in ZIPs,
beside their source crops and unchanged original files. Only explicitly selected charts go; later approvals never change a share or
published version. A permitted copy, remix or Community adoption gets its own composed revision, selected explicitly for a project.
Private source-only edits and existing project pins are unchanged. Existing copy/remix/publication permissions still apply.

## Project chart places

Since schema version 22, `reading_position`, working-step and bookmark places may
also contain `chart`: empty, or `{v:1, document, size, row, column, repeats}`.
`document` is the exact approved chart SHA256; size is zero-based (0 for one size),
row/column are one-based as drawn, and repeats are `{id, turn}` in containing order
with zero-based turns. Reading positions additionally have `view: chart|source`.
File, written-native and chart bookmark anchors are mutually exclusive. Navigation
does not imply a counted stitch, a completed repeat or physical pattern testing.

## Written-parser profiles

For native documents, optional `review.profile` (`"community-en/1"` through `"community-en/8"`) records which
parser read the source. A document without it uses the classic parser. The choice
is fixed for a draft and preserved in its approved bytes. In a
`stitch-native-transfer/1` file, the same optional value is `grammar.profile`;
private review notes are still excluded. Validators refuse unsupported profiles
rather than reinterpret their instructions. Existing files without a profile keep
their original interpretation and canonical bytes.

The seventh profile uses `stitch-native/2` and `stitch-native-transfer/2`, with
`grammar.version: 2` on a transfer. Profiles 1–6 retain their version-1 files and
canonical bytes. An older reader refuses version 2 as unsupported; it must not
silently skip work steps. Current readers accept both versions with the matching
profile, and refuse unknown profiles and step kinds. API/export descriptors give
the actual version. Schema 30 records only new version-2 hashes in immutable
`native_formats`; an absent sidecar means the original version 1.

The seventh profile inherits profile 6's parsed stitch forms and adds explicit
as-written work. A classification may use `as: "work"`, `reason: null` and a
required private note, bound to the exact text hash of an unresolved prose node
or unknown clause. It cannot replace an already parsed instruction or bypass a
count/size/reference error. Stale targets still block approval.

A top-level `work` has the prose shape (`type`, `id`, `text`, `status`, `class`,
`source`, `decision`, optional `correction`), with `status: "reviewed"`. A work
clause has the unknown-clause shape (`type`, `id`, `text`, `status`, `source`,
`decision`). Its id remains the original prose/unknown id. Wording and source
coverage are exact. A top-level work step resets known stitch counts; a work
clause makes its row's computed count unknown. Stated counts remain intact.
`work_as_written` is an advisory saying the work's stitch counts are not checked,
not that the work was proved correct. Work steps have one navigable place per
size and use the existing bookmark, source comparison and offline contracts.
Transfers retain the same work, decisions and diagnostic while dropping private
notes, as for earlier classifications. Profiles 1–6 cannot accept this choice.

The eighth profile also uses native/2 and transfer/2. A classification can use
`as: "reference"`, `reason: null` and a private note for eligible whole prose.
Its `reference` item has the top-level work shape, with the original prose id,
`status: "reviewed"`, source spans and decision. It remains represented in
accounting and preserves any separately reviewed correction. Known instructions,
obvious imperative prose and unknown clauses cannot become reference notes.
The reference eligibility rules are pinned to this profile. An abbreviation
definition can contain stitch verbs when it is in its source glossary section
and matches the profile's known abbreviation/definition forms. Named working
rows and stitch operands elsewhere remain instructions, even inside prose.

References are not working places and do not alter stitch counts. They are
shown under Pattern notes with source comparison. Transfers keep their wording,
source and decisions, without private review notes. `reference_not_interpreted`
is advisory. New-profile documents containing only facts, references or generic
prose have blocking `instructions_missing`; keeping catalog information does
not turn it into instructions. Profiles 1–7 and their canonical bytes are unchanged.

Profile `community-en/9` also uses native/2 and transfer/2. It separates short
uppercase source labels from wrapped prose, without accepting them as headings.
They are prose items with optional `heading_candidate: true` (profiles 9 and 10).
The source text and offsets are unchanged. A classification `as: "heading"`,
`reason: null`, with a private note and exact target hash, can make an eligible
label a section title. It is retained in the review/transfer decisions; the
section uses the ordinary section shape. The following paragraph keeps its own
statement and review. Commands, known instructions, raw sizes and instruction
fragments cannot become headings. A confirmed section permits row numbering
to restart at 1; it never changes counts or ignores known arithmetic errors.
There is no automatic upgrade of an earlier draft or approved document.
Profile-9 reading also keeps explicitly excluded prose out of working navigation
and bookmarks. The original words and exclusion decisions remain in the document.

Profile `community-en/10` retains profile 9's written interpretation and adds
source-bound reference figures. It uses native/2 and transfer/2. Its review has
`figures: [{id, page, crop, caption, file_sha256, note}]`; every id is unique
across all review decisions. `crop` is `[left, top, right, bottom]`, normalized
to the displayed PDF CropBox with page rotation applied, origin at top left.
Each side is finite and in 0..1; width and height must be at least 0.02.
The page must be in the selected source and its hash must match that file.
Caption is nonempty, at most 200 code points; private note is nonempty, at most
500. Figures are supported only for PDF sources in this profile.

The document's top-level `figures` list records `id: "figure:" + decision`,
`decision`, `page`, `crop`, `caption`, `file_sha256`, `render` and `image`.
`render` is `{name: "native-reference-figure", version: 1, coordinates:
"normalized_displayed_cropbox_top_left"}`. `image` has `sha256`, `size`, `width`,
`height` and canonical `base64` for the exact RGB PNG. The limited child renders
the chosen source crop once; subsequent checks, downloads and transfers retain
the pixels rather than regenerating them with another renderer version. Caps:
12 figures, 1,800 pixels per side, 1.5 MiB per PNG, 12 MiB aggregate PNG bytes.
Strict PNG decoding, dimensions, byte size and hash are checked. The existing
whole-document cap also applies.

The explicit page decision `graphics_schematic` requires at least one retained
figure on that page; it makes the graphics warning advisory `schematic_kept`.
Removing the last figure makes that decision stale and the graphics warning
blocking again. It cannot clear unread text, OCR or reading-order problems.
Source words and accounting remain exact. Figures are not working steps,
bookmarks or stitch-count operations. They do not satisfy instructions_missing.

Transfers retain these exact figures and captions and add `decisions.figures`
with the review shape above minus `note`. Private figure/page notes do not
travel. The ordinary native JSON file in revision/project exports and ZIPs
contains the images; original files and generated text-only exports are not
rewritten to add diagrams. Earlier profiles cannot accept figure fields.
Profile 10 is selected for new drafts; retained drafts keep their own profile.

Profile `source-cards/1` adds explicit step grouping to native/2 and transfer/2.
The guided import uses this existing contract to arrange source wording into
editable instructions. Its private stage and metadata choices are separate
database rows, not new native document fields. Final use captures the chosen
name and stated details in the approved revision. Original wording, US/UK
terminology and unknown counts remain available; layout is not a count check.

Its classifications may carry `span: [start, end]` (code points in the target's
source region) and `label: string|null` (up to 120 characters). The target is
`prose:<region>:<start>` and its hash binds the exact original range. Each card
has at most 8,000 characters, keeps whole-word/combining-mark boundaries and
cannot overlap another card. `as: "card"` is an unreviewed grouping and remains
blocking; `as: "work"` is an explicitly checked as-written step with unchecked
stitch arithmetic. `as: "heading"` can identify a short source heading. Other
source content keeps its ordinary interpretation and accounting.

Manual **Save as a step**, split and join actions retain accepted as-written
work; they do not require a second per-step acknowledgement. An unreviewed
grouping remains unreviewed when reshaped. Final pattern approval is separate.
Card-mode corrections may contain up to 8,000 characters and an empty private
reason; earlier profiles retain their original 2,000-character, nonempty-reason
contract. A user's wording edit does not alter its original source spans.

Card prose/work nodes may have a public `label`. Their text and source spans
remain distinct from that label. Transfers keep the bounds and labels and
remove the classification's private note. Re-derivation checks the same ranges,
source hashes and complete source accounting. No source body comes from a label.

The existing draft save request accepts optional `organize: true` for the explicit
transition from a current profile-12 review to source-cards/1. This records a new
immutable draft version and retains its source, choices and figures. Older draft
versions and approved/project-pinned files stay unchanged. An ordinary save
cannot silently change profiles. This needs no database or device-store upgrade.

Profile `community-en/12` retains profile 11's native/2 and transfer/2 shapes.
An ordinal starting-chain operation can carry both `skip` (the existing chain
offset) and `into` (stitches made in that one chain), with `n: {n:1}`. For
example, six single crochets in the second chain have `skip:1`, `into:{n:6}`.
Multiple stitches in each stitch have `n:"to_end"` and their `into` quantity.
The count checker retains the consumed chain and multiplicity, and the reader
keeps both in corrected working text. Per-size quantities use the existing
quantity shape. No source, approved revision or earlier profile is rewritten.

Profile `community-en/11` uses the same native/2 and transfer/2 shapes as 10,
including `figures`. Its list and marked-heading interpretation is frozen
separately. Leading bullet, dash or numbered-list punctuation can precede a
known fact/setup/row; source offsets include that punctuation in the label,
while the known arithmetic remains unchanged. Asterisks are not removed: they
may begin stitch repeats. Source words are never silently rewritten.

Glossary definitions in their source glossary section can include ordinary list
markers. They and explanatory supplies prose can be explicitly kept as reference
notes; imperative continuations and stitch operands remain work. Short marked
action labels may have `heading_candidate: true` and need the same exact-hash,
private-note heading classification as profile 9. Their section title omits the
heading marker, while accounting retains it. Known marked rows and setups remain
instructions, and existing forward/return pass labels remain sections. A source
HTML heading is evidence for review, not proof that a command is only a title.

Tool plan/library 6 and JSON proposal 5 offer the actual profile-11 source roles,
retain conservative capability subsets, preserve numbers and prior review, and
cannot approve. Older profiles and request builders keep their original rules.
Private role notes are removed from portable decisions as before. No database or
IndexedDB change is needed. New imports use 11; retained drafts keep their profile.

The first community profile adds ordinal row/round labels and repeat references,
known paired US/UK crochet names and conservative size-header recognition. It does
not infer an ambiguous measurement table or understand every construction phrase.
Unresolved content remains in the document and prevents approval.

The second profile retains those rules and permits an op's closed optional
`target: {kind: "space", where: "next"|"same"|"each"|"as_written", chains: null|integer}`.
`chains` is 1–100,000 when stated. With this target, `n` counts destination spaces;
`n: "to_end"` is permitted only for `each`, and `same` has one space. An optional
`into` quantity gives stitches per space. Ring, skip and turning modifiers cannot
be combined with this target. Earlier profiles refuse the field. A location the
source does not qualify stays `as_written`; it is never assumed to be `next`.
The count evaluator does not infer a space arrangement from available stitches:
computed counts remain unknown for affected rows, while stated counts stay intact.
Source clauses keep their exact words, and corrected clauses can be displayed with
their complete space destination. Group-wide placement and assembly wording are
still outside this subset and remain unresolved.

The third profile also reads explicit slip-stitch round joins. Its join op has
`name: "slst"`, `stitch: "slst"`, `n: {n: 1}` and the closed target
`{kind: "join", where: "as_written"|"beginning_chain", chains: null|integer}`.
An unspecified destination uses `as_written` and null chains. The top of a named
beginning chain uses `beginning_chain` and its positive chain count, at most
100,000. These are destinations, not a claim that the join adds a counted stitch;
affected computed counts remain unknown. `into`, ring, skip and turning modifiers
are not permitted on a join. A yarn attachment, first-stitch destination or other
unsupported wording stays unresolved. Earlier profiles keep their original bytes
and interpretation. Corrected joins retain the same destination when displayed.

The fourth profile also keeps a bracketed simple stitch/chain group worked in
each space as one ordered `repeat` with `mode: "to_end"`, null `count` and null
`last`. Its first stitch has a `next` space target and later stitches a `same`
target; each has `n: {n: 1}` and its original stitch quantity in `into`. Chains
keep their own quantities. Fixed and per-size operands retain their source order.
The number of spaces and computed stitch counts remain unknown. Unsupported
bodies, including their own destinations or nested groups, stay unresolved.
The working reader says inherited destinations explicitly; source comparison
keeps the author's exact wording. Earlier profiles are unchanged.

The fifth profile keeps the fourth profile's syntax and joins candidate
statements across line wraps inside brackets, or between a closing group and
its `in`/`into` destination or repeat tail. It changes no source words or
offset conventions. A clear next numbered row, heading or setup can interrupt
an unclosed group; the broken instruction remains unread. Source regions are
never joined. The same boundaries define source-bound AI passages and native
correction targets. Older drafts keep their pinned boundaries and bytes.

The sixth profile adds optional `loop: "front"|"back"` to simple crochet stitch
ops. It retains `blo`/`flo` and explicit front/back-loop-only wording, with fixed,
per-size or `to_end` quantities. This modifier changes placement, not the stitch's
consume/produce effect. It cannot be combined with a space/join target, `into`,
ring, skip or turning modifiers, and is not permitted on chain, skip or turn ops.
Unsupported placements remain unread; earlier profiles refuse this field.
Corrected working text and received patterns retain the loop placement explicitly.
This profile also accepts an omitted or stated single stitch in the second,
third or fourth chain from the hook, including `and in each ch to end`. These
forms use the existing `skip` and quantity fields; no new hook position is guessed.

## Your import-assistance settings

**Download your settings without keys** in **Settings → Import assistance** gives
`import-ai-settings.json`, with schema `stitch-ai-import-settings`, version `1`.
It contains your currently available personal connections, spending limits and
`preferences` (`enabled`, `ocr_enabled`, `connection_id`, `version`). These choices
apply to new imports; exporting or restoring never sends an old import again. A
member without the operator role does not receive saved local connections. It excludes API keys,
other people's connections and server-funded configuration. `key_set` only says
whether a key was present. `tested` is true only after a recent successful,
validated import request with that connection version; it is not a claim about
reading accuracy or general OCR support. A changed or restored configuration needs a fresh successful
request. Rates and
limits are exact decimal strings with six fractional places; a null rate means
unknown. Dates record when you entered the rates, not a provider price guarantee.
This download is a readable export, not a configuration-import endpoint.

## Your import-assistance usage

**Download your usage** in **Settings → Import assistance** gives
`import-ai-usage.json`, schema `stitch-ai-import-usage`, version `1`. The selected
UTC month is `period` (`YYYY-MM`); `attempts` contains your receipts in time/id
order, up to 10,000 per month. An oversized export is refused explicitly.

Receipts include provider/model, funding, dates, outcome, reported token usage,
dated rates, quoted reservation, estimated cost, checked cost and remaining
exposure. Money uses exact six-place decimal strings and a currency. Unknown
usage stays unknown; `recorded_cost` is an amount you or the funding operator
explicitly checked, not a claim that Stitch Studio reconciled an invoice.
Own receipts may name the corresponding owned source title while it exists.
The export contains no prompts, source text, generated output, API keys or other
people's receipts. Operators' funded aggregate views omit private pattern titles
and job identities. This export is separate from provider billing statements.

Chosen AI wording and uncertainty notes enter the ordinary native draft and its
downloads, with the original words preserved beside corrections. Approved native
exports use the same review and source-accounting contract as manual changes.
Unchosen suggestions are private retained results, not approved pattern content.

Source-image request previews are short-lived consent data, not pattern or usage
exports. Their exact PNGs are bound to the same request hash as text, kept in a
private consent sidecar and removed with that request. Chosen image-assisted
wording enters the ordinary native correction/review contract with its original
source text and file identity. An image-assisted draft is not an approved pattern.

New crochet and knitting consent snapshots include `reading_guidance` with schema
`stitch-reading-guidance/2`, craft, selected terminology, interpretation rules and
a craft-specific glossary. Its groups are `common`, `measurements` and either
`crochet_us` plus `tunisian`, or `knitting`. US crochet names are labelled as such;
the rules preserve the pattern's dialect and its own definitions. All provider
adapters place the actual rules and glossary in system instructions. No URL or
remote page reading is used. The extra system text is included in request-size
and usage reservations. Version-1 crochet snapshots retain their exact rules and
system wording; earlier snapshots without guidance retain their original
instructions. A saved request is never upgraded to a newer glossary on replay.

Source-image plan/library 14 (`source-images/7`, normalized proposal 11) offers
ordered `operator_templates`. Known source runs, conditions and complete compound
definitions are app-owned; a model can choose only supplied definition ids for
opaque symbol slots. Each normalized entry adds `source_slots`: the exact chosen
bindings, or null for a retained/delegated target. Validation rebuilds the text
in source order and requires equality, so a returned row cannot add or move an
operation. Visual identification still needs source review. Unsupported custom
work uses the existing native-work representation with unknown counts; no
arithmetic is invented. Earlier request contracts and native files are unchanged.

Source-legend previews can request `include_work: true` to include fully
source-built custom/conditional readings without an AI request. Such a reading
adds `unchecked: true` and `classifications`, bound to actual derived native
nodes. Choosing it saves its correction and only its own work classifications
together through the ordinary draft-save contract. Unchosen passages and prior
decisions stay unchanged. Previews without this flag retain structured-only
results for older clients. Native and export formats do not change, and approval
remains separate.

## Your product suggestions

Catalog facts may include `image_url`, an approved product-photo address. It is
separate from a member's private photo. When adding a yarn or lot, the server
copies and redraws an available catalog photo into the member's own files.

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

## Optional local OCR in source manifests

Language-specific extractor profiles `1.2-en`, `1.2-de`, `1.2-fr`, `1.2-es`,
`1.2-hu` and `1.2-no` retain `stitch-source/1` with their own settings hashes.
New OCR requests use `community-ocr/3/<language>` and extractor `1.6-<language>`:
the same pinned recognition settings with `community-layout/3`. The earlier
`community-ocr/2/<language>` retains `1.4-<language>` with `community-layout/2`,
and `community-ocr/1/<language>` still selects unchanged `1.2-<language>`.
Versions 1.0 through 1.4 keep their earlier shapes and interpretation. The original
source file identity is unchanged. New profiles report both Poppler and Tesseract
versions in `extractor.tools` and the pinned language/model settings.

A recognised PDF page adds `ocr: {engine_version, language, model_sha256,
mean_confidence}` and each observed word adds numeric `confidence` in 0..100.
Boxes are still in displayed PDF points. The mean is recomputed from the words.
Such a page has `text_layer: false`, `status: uncertain` and `layout: raw`;
readable PDF text-layer pages keep their ordinary form. Missing data, an OCR
limit, an empty or failed reading leaves a `needs_ocr` page with a diagnostic.
No page is silently omitted. Confidence is an engine estimate, not accuracy.
The text download labels OCR results for source comparison. Model weights are
not in exports; approved native content keeps its existing source and review
contract and needs no model at reading time.

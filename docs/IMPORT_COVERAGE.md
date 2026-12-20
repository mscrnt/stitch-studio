# Native import acceptance cases

Current acceptance priority (2026-12-20): importing and editing should be easy
without AI. Test whether a person can keep the source, arrange and correct
native steps beside it, save the result and use it in a project. A successful
reviewed manual import is distinct from fully automatic recognition; report
which path was used. Optional AI suggestions may reduce effort, but exhaustive
automatic interpretation is not the release gate.

The completed manual-native journey was verified in `2777833`: upload the
owner-supplied cardigan PDF, keep its remaining wording as editable native steps
in one action, save a version, start a project with that exact version and reopen
the same step. Source wording, all size alternatives and two reference pictures
stay available. No AI request was made. As-written stitch counts remain unchecked.
API and browser checks also cover naming, splitting/joining, editing, source
comparison, optional assistance, restart, offline use and backup/restore.

This establishes a usable manual import path, with suggestions available when
chosen. It does not establish perfect automatic recognition or correctness by
making the garment. The earlier recognition trials below keep their original
results; other real examples have not gained whole-pattern acceptance merely
because this workflow is complete. Physical owner acceptance remains pending.


Native import means usable, source-linked crafting instructions, with originals
available for comparison. Fetching a page or extracting text does not establish
that its instructions were converted. This is a development matrix, not a claim
of general pattern support or final release acceptance.

## Crochet interpretation reference

The [Craft Yarn Council reading guide](https://www.craftyarncouncil.com/standards/how-to-read-crochet-pattern)
is a semantic review reference: distinguish printed totals from working steps;
keep turning instructions in their stated row; preserve grouped stitch
destinations, repeat endpoints and the final repeat's exception; distinguish
chain spaces from stitches. Check simultaneous shaping and mirrored pieces
without flattening their meaning. These are acceptance criteria, not a claim
that every form is implemented. A pattern's explicit technique definitions and
turning-chain instructions remain authoritative for that pattern.
New crochet AI requests also carry self-contained, paraphrased interpretation
rules in the provider's system instructions. The AI request contains the rules
themselves, with no link to the guide or request to read a remote page.

The owner's supplied **Craft Yarn Council Standards & Guidelines for Knitting
and Crochet** (2018-11-06), printed pages 1–2, 4–5, 22 and 26–28, and supplied
crochet abbreviation table inform version-2 guidance. It includes common crochet,
Tunisian and knitting terms, US/UK equivalences and measurement cautions. These
are factual terms and paraphrased import advice; the book, tables and graphic
symbols are not bundled. Pattern-specific definitions override the glossary.
An undefined special stitch, missing measurement or uncertain chart symbol stays
for review rather than being filled from a standard. Provider-wire tests prove
the reference text is supplied; they do not establish whole-pattern import quality.

## Earlier recognition trials and owner examples

The following trials started on 2026-12-18. The cardigan table row includes the
later manual-native journey; individual model/extraction trials remain historical
recognition evidence, with their limitations preserved.

Source-only conditional-work follow-up (2026-12-20): the source-legend preview
can now offer fully source-built custom instructions together with validated
native-work bindings. The person chooses them explicitly; a subset saves only
its own wording and bindings. Existing corrections, reference figures and
review decisions are preserved, and earlier clients keep structured-only
previews. Unknown symbol slots still need interpretation and are not guessed.

With AI disabled and no connection configured, the actual Gecko page-3 preview
now includes row 40's full above-stitches condition, both stitch runs and its
printed total. An in-memory selection derives and validates as native work
with unknown counts and identical source; the preview itself is read-only.
The other source-only candidates are not counted as accepted instructions.
No provider call, draft save or approval is performed in this owner-source
check. This is independent of the preceding model's explicit keep decision.

Ordered-operation follow-up (2026-12-20): new image plan 14 retains known source
operations, conditions and compound definitions in printed order. AI fills only
opaque slots by choosing offered definition ids; it cannot author the row or
add another slip stitch. Wrapped definition details must be complete and stay
with their wording. An expanded, tightly bounded Gecko legend crop now contains
the entire slip-stitch explanation; all four crops total 959,012 pixels.

One fresh local Qwen4 request used the new contract and the self-contained
crochet system guidance (thinking off, 41.71 s, 22,831 input / 606 output tokens).
Independent source comparison confirms the selected meanings for rows 37–39,
including the leading compound slip stitch in 38 and 39. Offline derivation
validates three native items with the original source unchanged and custom
counts unchecked. No suggestion is saved or approved. The model explicitly
kept row 40; a separate offline app-built candidate exists, but is not counted
as model conversion or applied over its keep decision. The prompt, source crop
and contract changed together, so this does not isolate the effect of guidance
alone. Whole-pattern source roles, sequence, graphics and ordering remain open.

Continuation-layout follow-up (2026-12-20): extractor `1.5` and optional OCR
`1.6-<language>` use a new pinned layout profile. Geometry groups continuation
lines with their labelled instruction and keeps smaller side captions separate.
Earlier extraction profiles and their settings hashes are retained. On the
actual six-page Gecko PDF, rows 39 and 40 now each include their full condition,
final stitches and printed total. Every source word, line and original tool order
is unchanged; four pages still carry uncertain-order warnings. This establishes
complete source passages, not accepted native conversion.

One fresh local Qwen4 request used those complete passages and the existing
plan-13 contract (thinking off, 28.54 s, 16,883 input / 409 output tokens).
The actual reply and request are retained together. It added or misplaced slip
stitches in rows 37 and 38; row 38 passes numeric checks but is independently
rejected as quality evidence. Row 39 stays unread. Row 40 preserves the source's
working wording, including the above-stitches condition and final 20 stitches,
but its returned operation cannot represent the complete conditional work and
stays unread. No choices were applied, saved or approved. A networkless source
operator probe confirms that known stitch runs and compound definitions can
stay in printed order while missing glyph meanings remain explicit gaps. It
does not interpret those missing glyphs or establish whole-pattern acceptance.

Qualified-work follow-up (2026-12-20): a new image plan keeps source-owned
shortened-row labels, range boundaries, stars, printed totals and turns.
Marked work requires a whole extracted note region inside a selected image;
its hash and ordered words are checked against the image text before the app
appends it. Cropping the note out leaves the marked instruction unread.
Shortened and marked steps use native work with unchecked counts; simple
ranges retain arithmetic, including mismatches in printed totals. Unbalanced
bracketed passages and continuations cannot become incomplete native steps or
reference notes. Existing saved native profiles and older AI payloads stay valid.

One local Qwen4 request for the next Gecko section took 32.64 s, thinking off
(18,254 input / 477 output tokens). On independent image comparison, round 37
keeps its ordered source-defined popcorn, stitches, chains, slip stitch and turn.
The model misplaced row 38's leading compound slip-stitch operation; that
reading is rejected as quality evidence, even though the numeric bounds alone
do not detect its ordering error. Rows 39–40 also exposed source continuations
split into separate passages. The retained reply was rechecked offline after
adding the incomplete-passage guard; those partial steps and the stitch-bearing
continuation stay unread. Only the checked round 37 was derived in memory,
with unknown counts, unchanged originals and no approval. This offline replay
is distinct from the actual earlier provider request. No further model call
was made. Joining source continuations and faithful leading compound operations
remain necessary before whole-pattern acceptance.

Source-only follow-up (2026-12-20): native review now offers selected-legend
readings without an AI feature flag, connection or provider call. Invented
ordinary-member scenarios cover a deleted extraction, readonly previews,
chosen correction save/replay, manual-edit preservation and stale/access
checks. The import browser flow covers explicit choices, keyboard submission,
six languages at phone width, recreation and managed restore. In a networkless
disposable library, the whole Gecko source offers 28 readings; choosing just
its checked first six rounds preserves counts 6, 12, 16, 16, 20 and 24, with
identical originals and no approval. The other readings have not established
whole-pattern acceptance. Shaping, shortened rows, custom stitches and source
roles still need work.

Range follow-up (2026-12-20): the source-only reader now builds native ranges
from complete, unambiguous selected row/round definitions. Adjacent pairs may
form a range; nonadjacent pairs, reversed ranges, shortened labels and marked
rounds do not. Existing model plans and saved native profiles are unchanged.
An offline audit of the retained Gecko source offers 33 readings, with the
earlier 28 byte-identical and five additional ranges: 7–9, 87–88, 117–118,
157–158 and 175–176. Their literal single-crochet quantities and printed totals
are kept. The audit is unapproved and still has 168 unread passages, 17 row-gap
diagnostics, six graphics gates and four uncertain-order pages. More visible
gaps after recognizing later ranges are not a regression in source coverage;
they expose missing instructions between those ranges. This is progress on
the sequence, not complete Gecko acceptance.

Combining those 33 source-built readings with the two previously checked actual
local-model readings, offline, produces 35 native row items. The retained source
regions and each correction's target hash are checked before combining them;
the original remains identical and custom counts remain unknown. There are still
62 unresolved numbered-work passages and 166 unread passages overall, plus the
graphics, ordering and sequence gates. This audit sends nothing to a provider
and does not save or approve the combined pattern.

Custom-work follow-up (2026-12-20): source-image assistance can now propose
readable native work for a technique outside the arithmetic subset. Selected
compound keys can retain their complete printed definitions; other source
quantities stay bound to the working passage. Known arithmetic instructions
cannot switch to unchecked work to avoid a mismatch. Review, source comparison
and approval remain separate.

The local Qwen4 experiments exposed two problems: a larger thinking-on request
timed out, and an earlier thinking-off tool reply returned only null choices.
A plain-language diagnostic also misread a chain as a single crochet; it was
never native content. The new tool requires a choice and reason for unread
targets, explains the manual-work representation and includes source-bound
definitions. In the final actual two-round request, thinking off took 14.09 s
(14,877 input / 188 output tokens). Rounds 13 and 14 keep the single crochets,
chains, popcorn and skip meaning. Revalidation retains the complete source
definitions as native working text with unknown counts and identical originals.
No pattern is approved. An earlier reply's wrong chain quantity stays refused;
an offline recheck is recorded separately from actual provider traffic.
This establishes two further native instructions, not a whole Gecko conversion.
Its full draft still has unread work, source-role, graphics and order gates.

Source-layout follow-up on 2026-12-20: a new, separately pinned layout profile
keeps unequal instruction/caption columns separate and groups visual label/value
rows. On the retained Gecko PDF, its first six rounds now each contain their own
label, instruction and printed total (6, 12, 16, 16, 20, 24), with photo captions
outside those rows. All six pages retain identical source words, lines and tool
order. Four pages remain explicitly uncertain, and symbol/technique conversion
is unfinished. Fewer prose regions after grouping is not a native-quality score.

A bounded text-only Qwen4 trial on the regrouped first six rounds and source
legend was rejected: it proposed five genuine rounds as reference notes rather
than decoding their symbols. No choices were applied or approved. An earlier
two-crop image trial read the six printed totals and basic operations correctly,
but its first-round placement wording still needed review. These results support
testing an explicit image-assisted import path, not claiming this PDF is converted.

The live suggestion guard now refuses those abbreviated numbered rounds as
reference notes. Replaying the retained reply against a fresh preview keeps the
five wrong note choices unchanged; the previous tutorial proposal still validates.
This used no further model call and does not decode the unread symbols.

Image-assisted follow-up uses two explicitly previewed crops (legend and the
first six rounds) and a focused instruction-only tool. In the retained final
local Qwen4 reply, rounds 3–6 become structured native operations with computed
and source-checked corrected totals 16, 16, 20 and 24. The host normalizes only
the printed total notation, such as `(= 16 sts)` to `(16 sts)`. It rejects a
first-round rewrite that dropped the second-chain destination, and keeps the
second round because the returned per-stitch wording is unsupported. Captions
are unchanged. The source words and images remain exact; the trial is unapproved.
This is four verified working rows, not a complete head or whole Gecko conversion.
Earlier image trials with wrong roles or incomplete tool arguments remain
rejected. The complete pattern still has unread text, graphics/order review and
a gap before the first converted row.

Profile 12 follow-up adds native support for multiple stitches in one starting
chain and in each stitch. Invented two-size fixtures pass counts, corrected
reader wording, transfers, approval, recreation and restore. A new local Qwen4
trial on the same two Gecko crops (thinking off, 53.07 s, 11,244 input / 797
output tokens) nevertheless failed quality: it omitted the printed stitch totals
and misread an increase symbol as half-double crochet. All six proposed rewrites
were kept unchanged. This is a failed model trial, not an improvement over the
earlier four valid rows. It motivates stronger legend/source grounding and
host-built source labels/totals; no further call was made just to try again.

Positioned-source follow-up: new image requests include bounded text-layer
lines with positions inside the chosen crop. A selected legend can explicitly
define a row abbreviation; the app retains the source row label and printed
total while the model proposes only the working body. Invented checks preserve
a deliberately wrong printed total and report its count mismatch. CropBox and
rotation alignment are checked against rendered ink.

One local Qwen4 trial on the same Gecko crops (thinking off, 45.41 s, 15,735
input / 671 output tokens) correctly retains the first round's second-chain
destination and uses generic increases in rounds 5 and 6. A retained-response
replay after stricter operand checks leaves those three suggestions available.
It keeps rounds 2, 3 and 4 unchanged: the model changed a stitch destination to
a chain, dropped a repeated quantity, and replaced a fixed quantity with
"each stitch", respectively. The source is identical and nothing is approved.
Source totals and calculated counts alone do not prove instruction fidelity.
This remains partial conversion, not complete Gecko acceptance.

Source-operation follow-up: the app can build literal stitch runs, ordered
repeated groups, size alternatives, each-stitch work and supported starting-chain
placements from unambiguous selected legends. Separate glyph and definition
lines must overlap vertically and be close enough; conflicting, partial or
truncated definitions are withheld. English words containing a symbol letter
are not changed.

Two bounded local trials of the developing plan11 are retained. The first
(48.7 s, 16,803 input / 737 output tokens) used five source-built rows correctly
but left the starting sentence unreadable. After adding a source-bound
foundation placement, the second (12.1 s, 16,847 input / 164 output tokens)
returned no model wording. This is not evidence that AI read all six rows.

The current pipeline offers app-built readings separately from model wording.
Replaying that saved no-wording response offline against a fresh preview keeps
six app-built, explicitly AI-unreviewed readings available for the person to
choose. Their native counts are 6, 12, 16, 16, 20 and 24, with identical source
wording. No further model call was needed for this replay. Explicit model keep
decisions retain the original rather than accepting the app candidate.
The whole-file draft still has 195 unread passages, uncertain page order and
graphics to review. Later shaping, shortened rows and mixed source symbols
remain gaps; these six rounds are not complete Gecko acceptance.

Local image-input coverage now includes two ordered, invented screenshot pages
through real CPU OCR, native rows and counts, review/approval, project reading,
sharing/copy/revocation, Community adoption and source-inclusive exports. EXIF
orientation, transparent backgrounds and unchanged original bytes are checked.
The retained source/draft is checked after recreation and managed restore.
This establishes the image-input path for clear fixtures, not general scan or
community-pattern quality. Distorted photos and sparse text layers remain gaps.

Local follow-up on 2026-12-19: Qwen4 has been exercised with source-bound tools
and thinking off. The cardigan experiment now retains explicit loop placement
and starting-chain instructions. A bounded 24-passage document-plan request
proposed 15 verbatim fact labels and eight manual assembly steps, leaving one
passage unchanged; the experimental draft moved from 136 to 113 blocking items.
Source words and prior choices were retained. This is useful partial conversion,
not a complete native cardigan or physical making test. Unknown measurements,
other stitch destinations, construction context and diagrams still need work.
No owner pattern, extracted source or model output is committed as a fixture.

Website follow-up: generated plain-text sources now preserve short HTML headings
and leading bold labels, including the BHooked page's four forward/return pass
labels. Known row/setup/fact instructions and imperative wording inside heading
tags remain work, not section titles. Bare row labels stay joined to the next
paragraph. Literal crochet asterisks are untouched; original HTML remains exact.
The import preview can select a section (including its children) while keeping
the full original. All text remains the default; switching after manual edits
requires confirmation. Optional scopes are bound to the unchanged staged text
and use Unicode code-point offsets. This improves structure and scope; it does
not infer Tunisian loop counts or establish full tutorial acceptance.

Profile `community-en/8` separates exact reference notes from working steps.
The reader keeps sizing, explanations and context with source comparison, while
only genuine work enters navigation. Optional plan/library 4 and JSON proposal 3
offer the same reference choice; reference-only drafts cannot be approved.
One local Qwen4 trial on the selected BHooked tutorial (thinking off, 26 passages,
113 s) proposed ten as-written work passages, two facts and thirteen reference
notes. It kept one yarn passage for review after an unoffered details suggestion.
The experimental draft has one unresolved passage and unchanged source wording.
It is unapproved; Tunisian loop arithmetic and physical making remain unchecked.
The raw reply is retained privately for offline validation, with no extra call.
A subsequent semantic audit found four wrong working-role choices in that
trial: two glossary entries, a hook explanation and a bind-off section label.
The current profile-10 builders still offer work for them. The single unread
passage therefore understates the acceptance gap; this trial is not a usable
whole-pattern conversion. Source roles must be corrected and the actual working
sequence checked before counting it as an accepted tutorial import.


Profile `community-en/11` follows up on those four semantic failures. Lists no
longer make glossary definitions look like commands, supplies explanations can
remain reference material, and a short HTML action/phase heading keeps its
source marker for explicit review. Numbered instructions remain work. In one
new local Qwen4 plan6 trial (thinking off, 25 unread passages, 122.4 s, 14,940
input / 1,860 output tokens), the draft has six exact working passages under the
four forward/return phases and a separate bind-off phase, with eight glossary
definitions in notes. Supplies include the source yarn fact and a hook fact
formed by adding only its field label. Source wording and all numbers are kept;
there are no unread passages or wrong work roles in this checked text scope.
The normalized proposal, native document and portable projection validate under
the final rules without another model call. This is unapproved, text-only
evidence: loop arithmetic, tutorial pictures and physical making are not checked,
and the cardigan/Gecko acceptance matrix remains open.

Profile `community-en/9` separates short capitalized section candidates from
wrapped prose and requires an explicit source-bound heading choice. The cardigan
has a cuff label merged with its following paragraph. An isolated check on a
fresh, unapproved draft confirms that reviewing this label as a new part removes
the false row-overlap warning, retains the following instructions, and leaves
the source unchanged. This used no model call and does not establish complete
cardigan conversion; diagrams and unread instructions still need work. Its
fresh-review diagnostic totals are not comparable with the earlier edited drafts.
A separate two-passage local Qwen4 check of plan/library 5 (thinking off,
19.6 s, 6,095 input / 281 output tokens) proposed the exact section label and
the following paragraph as work. Host validation kept the source identical and
the false overlap disappeared. This is evidence for that source-role choice,
not for the complete pattern, diagram interpretation or physical making.

Profile `community-en/10` can retain cropped PDF schematics as supporting
figures beside the native work. Source hash, page, crop, caption and exact PNG
are kept in the native file, including portable copies and offline reading.
Private review notes are omitted from transfers. This is not symbol-chart
interpretation: unread words, OCR and reading-order gates remain. The focused
invented-PDF checks establish crop preservation. A separate private check keeps
the cardigan's measurement outline and full assembly/key crops (pages 2 and 4),
with identical source wording. These vector pages were not flagged by the
bitmap-only graphics detector; the cover/advertisement graphics and all unread
text/order warnings remain. No model call, library write or approval occurred.
This does not establish complete cardigan or Gecko conversion.

Profile `community-en/7` now represents explicitly chosen, source-bound work
whose stitch arithmetic is unsupported: measurement conditions, shaping and
technique wording can be navigable native steps, including unknown clauses in
an otherwise structured row. Such work is visibly marked as not count-checked.
This is a representation improvement, not automatic interpretation of its
measurement, construction or per-size meaning. Parsed arithmetic errors remain
blocking. Titles, credits and raw measurement tables are not eligible for the
AI work-step builder. Whole-pattern and physical making acceptance remain open.

A corrected local Qwen4 trial on 24 instruction-like passages produced 21 work
suggestions, two exact manual/assembly suggestions and one kept passage whose
join could not be verified. The retained reply was then revalidated offline with
the final version-2 format: all 23 genuine work/manual suggestions become native
work, leaving 90 review blockers (85 unresolved passages, two graphic reviews,
two reading-order reviews and one row overlap). Source and earlier choices stay
identical; nothing is approved and no extra provider call was needed for the
format recheck. An earlier overbroad trial that labelled titles and table cells
as work was rejected as quality evidence and led to the eligibility guard.

Trials used disposable data with candidate `stitch-studio:st101e4-rc1`.
Full retrieved content and the owner's PDF remain outside the repository; no
source text, photos or pattern files from these examples belong in test fixtures.

| Input | Expected import | Observed result | Remaining work |
|---|---|---|---|
| Owner-supplied cardigan PDF | Editable native work with sizes, construction wording and source references | Complete manual-native upload/save/pinned-project/reopen journey passes; six size labels, original wording and two reference pictures retained; no AI request | Automatic measurement/construction interpretation and stitch arithmetic are not verified; making the garment and owner acceptance remain separate |
| [BHooked Tunisian simple stitch tutorial](https://bhookedcrochet.com/2016/09/16/tunisian-simple-stitch/) | A stitch tutorial with supplies, terminology, forward/return passes within a row, repetition and bind-off; not a complete garment invented from a tutorial | Selected tutorial text has an unapproved local-assisted native draft with six exact work passages, separate phases/glossary/supplies and no unread text | Explicit review/approval still required; Tunisian loop arithmetic remains unchecked and website pictures are not fetched |
| [Ammonit on Ravelry](https://www.ravelry.com/patterns/library/ammonit) | A catalog entry with designer, source, yarn/hook/language/technique facts; conversion from the actual pattern file when supplied | Public listing retrieval succeeds. Its description is currently sent to conversion and remains unresolved; not approved | Listing versus instruction-source distinction, useful metadata import, and attaching the actual pattern document without conflating its description with instructions |
| [Gecko Frecko PDF](https://blumenbunt.de/anleitungen/Gecko%20Frecko%20ENGLISH%20M.pdf) | Source-linked native instructions using the document's symbol legend, rounds, short rows and technique explanations | Fetched through the app fetcher; six-page text-layer preflight preserves symbol glyphs but currently yields 287 unread prose passages, six graphics warnings and three uncertain-order pages | Evaluate the source symbol legend and bounded local assistance; do not infer missing symbols, clear graphics gates or add a document-specific parser |

The Ammonit listing advertises a paid download. Public listing text does not
provide the full pattern. Photos, a description and metadata are not enough to
reconstruct the author's instructions. The importer should keep that source link
and explain the next input it needs. It must not label a description as a converted
pattern. Authorized file uploads and permitted downloads use the same native import
pipeline once the instructions are available.

Gecko follow-up: one local Qwen4 vision feasibility call used only a cropped
legend and the first six printed rounds (thinking off, 26.4 s, 1,107 input /
400 output tokens). The response reads their symbols, repeats and printed
6/12/16/16/20/24 totals consistently with the inspected source crops. Its
first-round placement remains awkward literal wording. This establishes a
useful image-reading direction, not native conversion of the PDF. The app's
assistance path is still text-only; image consent, source binding, accounting
and reviewed reconstruction would need product integration before use.


## A practical hybrid pipeline

1. Identify the available source: actual instructions, stitch tutorial, catalog
   listing, download or unavailable content. Preserve attribution and source links.
2. Prefer readable HTML or a PDF text layer. Preserve structure and source anchors;
   use deterministic layout handling and recognition for established cases.
3. Use conventional OCR for scans and image regions. Evaluate AI OCR/vision when
   it improves supported cases; do not OCR already-readable text to solve a
   semantic interpretation failure.
4. Use optional local/hosted LLM assistance to propose source-linked structure and
   interpretation where it improves import. Evaluate it against these failures,
   not just already-passing parser fixtures. Configurable OpenAI-compatible,
   OpenAI, Claude and Ollama paths remain in the release plan.
5. Validate source coverage, references, required values and supported native
   structure; keep uncertainty and require explicit review. The native model must
   represent distinct phases, destinations and stopping conditions before a model
   can propose them. A language model cannot compensate for missing source material.

The next assistance work starts with ST-102A's connection, consent, usage and
budget contract, using controlled providers. It then proves a bounded text-import
path with ST-102B, alongside necessary native structure support. Do not spend the
remaining import effort only adding hand-written or website-specific regex rules.
Ordinary reading and approved content continue to work without AI.

Owner direction after supplying Gecko Frecko: pause further parser/import expansion,
implement the AI foundation and assisted path, then return to these varied formats.
The examples are benchmarks for that work, not a request to keep extending regex
rules while the assistance remains unimplemented.

## Evidence and permanent coverage

Record source retrieval, structure coverage, missing instructions, unsupported
techniques, OCR quality, runtime and provider usage/cost separately. Keep failed
examples visible. Character counts or fewer diagnostics alone do not establish
correctness. No example above has been physically worked or accepted as a complete
native conversion.

Use invented or appropriately licensed content for permanent tests. Extend the
nearest extraction, source-classification, native-structure and provider scenarios
only for distinct observable failures. Temporary real-page trials verify current
behavior without committing the pages or adding brittle live-network CI tests.

## Local OCR baseline (2026-12-19)

Optional CPU OCR now reads image-only PDF pages with operator-installed, pinned
Tesseract language data. A generated crochet scan retains its consequential
numbers, gives source-linked native rows and remains blocked for page/source
review. The same fixture passes through automatic native-import orchestration.
Observed punctuation and case differences are preserved as OCR observations,
not silently corrected. Confidence is not treated as accuracy.

Language-pack absence, changed data, atomic offline installation, geometry,
confidence and manifest identity have focused coverage. Existing extraction,
native and transfer checks remain. A managed backup excludes model weights while
keeping stored OCR/native data; retained results need no model to be read.
See [OCR.md](OCR.md) for installation and limits. This is a baseline on invented
clean scans, not recognition-quality acceptance of varied real scans. Standalone
pictures, sparse text layers, rotation and degraded scans remain explicit gaps.

# Native import acceptance cases

Native import means usable, source-linked crafting instructions, with originals
available for comparison. Fetching a page or extracting text does not establish
that its instructions were converted. This is a development matrix, not a claim
of general pattern support or final release acceptance.

## Owner examples checked on 2026-12-18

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

Trials used disposable data with candidate `stitch-studio:st101e4-rc1`.
Full retrieved content and the owner's PDF remain outside the repository; no
source text, photos or pattern files from these examples belong in test fixtures.

| Input | Expected import | Observed result | Remaining work |
|---|---|---|---|
| Owner-supplied cardigan PDF | Native sizes, sections, construction instructions and repeats, retaining source references | Text layer reads; six size labels retained; substantial content unresolved; not approved | Measurement semantics, grouped space placement, construction/joining/finishing and reviewable interpretation |
| [BHooked Tunisian simple stitch tutorial](https://bhookedcrochet.com/2016/09/16/tunisian-simple-stitch/) | A stitch tutorial with supplies, terminology, forward/return passes within a row, repetition and bind-off; not a complete garment invented from a tutorial | Website retrieval succeeds and preserves pass labels. Current parser produces prose and no native rows; not approved | Tutorial versus project classification, phased Tunisian instructions, repeat stopping conditions and loop-count semantics |
| [Ammonit on Ravelry](https://www.ravelry.com/patterns/library/ammonit) | A catalog entry with designer, source, yarn/hook/language/technique facts; conversion from the actual pattern file when supplied | Public listing retrieval succeeds. Its description is currently sent to conversion and remains unresolved; not approved | Listing versus instruction-source distinction, useful metadata import, and attaching the actual pattern document without conflating its description with instructions |
| [Gecko Frecko PDF](https://blumenbunt.de/anleitungen/Gecko%20Frecko%20ENGLISH%20M.pdf) | Source-linked native instructions using the document's symbol legend, rounds, short rows and technique explanations | Added by owner after the website trials; not run through the app importer | Revisit after the assisted import path is implemented; do not add another document-specific parser |

The Ammonit listing advertises a paid download. Public listing text does not
provide the full pattern. Photos, a description and metadata are not enough to
reconstruct the author's instructions. The importer should keep that source link
and explain the next input it needs. It must not label a description as a converted
pattern. Authorized file uploads and permitted downloads use the same native import
pipeline once the instructions are available.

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

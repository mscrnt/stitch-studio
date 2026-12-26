# Changelog

## 0.2.15, library pictures without their own number

Database version 49, as in 0.2.14: nothing changes on update.

- A PDF in your Ravelry library shows its picture also when Ravelry sends
  that picture without a number of its own.

## 0.2.14, large pictures in the Social feed

Database version 49, as in 0.2.13: nothing changes on update.

- Ravelry patterns in the Social feed are as large as a post again: the
  picture square across the card, with the name and facts under it.
- Without your own Ravelry connection, a Ravelry card says **Connect Ravelry
  to see pictures** where its picture would be.
- More PDFs in your Ravelry library show their pictures, also when Ravelry
  only has small ones.

## 0.2.13, Ravelry pictures in order and in your library

Database version 49, as in 0.2.12: nothing changes on update.

- Ravelry pictures in the Social feed and on Ravelry pages now arrive from the
  top down, so the first cards no longer wait for the ones below them.
- The PDFs in your Ravelry library show their pictures.

## 0.2.12, project pages that open at once

Database version 49, as in 0.2.11: nothing changes on update.

- In a project, the pages and pictures of your pattern open at once when you
  come back to them. Your browser keeps them for a day, as it already does for
  pattern pictures.
- Signing out now asks your browser to forget the pictures it kept, so the
  next person on a shared computer does not see them.

## 0.2.11, covers that never go stale

Database version 49, as in 0.2.10: nothing changes on update.

- A pattern's cover is always the one you last set, even if saving it was
  interrupted. Before, a save cut short halfway could leave your browser
  showing the old cover for up to a day.

## 0.2.10, pictures that load from your browser

Database version 49, as in 0.2.8: nothing changes on update. There is no 0.2.9:
its build was ready, but could not be published.

- Pictures load faster when you come back to a page. For a day, your browser
  keeps your pattern pictures, the pictures of patterns shared with you and
  Community covers, and shows them again without asking the server first. A
  changed picture always gets a new address, so you never see an old one.

## 0.2.8, Ravelry cards in the Social feed

Database version 49, as in 0.2.7: nothing changes on update.

- In the Social feed, Ravelry patterns are the same cards as your own patterns
  in the list view of **My patterns**: the picture at the side, where it is
  from, the name, who designed it and a few facts as small chips. A card opens
  the pattern's details, with **Open on Ravelry** as a small round button in
  its corner.

## 0.2.7, one look for every pattern page

Database version 49, as in 0.2.6: nothing changes on update.

- Community and Ravelry patterns are the same cards as your own: the picture,
  where it is from, the name, who made it and a few facts as small chips. A
  Ravelry card opens its details, with **Open on Ravelry** as a small round
  button in its corner. In the Social feed they keep the feed's own look.
- **Shared**, **Community** and the Ravelry pages stand in the same frame as
  **My patterns**: as wide, and with the same band at the top.
- On a wide screen, patterns shared with you fill as many columns as your own
  do; before, they stopped at two.
- With none of your own patterns to show, the shared ones come straight under
  your folders, without an empty gap.
- The **...** menu of a shared pattern closes on Escape or a click elsewhere,
  and leaves the pattern open.
- A screen reader reads who shared a pattern on its card.

## 0.2.6, shared patterns that look like patterns

Database version 49, as in 0.2.5: nothing changes on update.

- Patterns shared with you are the same cards as your own, with their covers,
  in **My patterns** and under **Shared with me**, in the same grid size or
  list. One without a thumbnail shows its first picture or page.
- An opened shared pattern leads with its cover and pages. Beside them: who
  shared it, small icons for what you may do with it, one button to add it to
  your library, and the folder it is in. What the owner wrote about it waits
  under **About this share**, and Report, Block and Remove are in the **...**
  menu.
- Pictures and pages of shared patterns show in an administrator's preview of a
  member, as every other picture does; before, they stayed empty there.
- The image's backend tests run four modules at a time, so a release is ready
  sooner.

## 0.2.5, shared patterns among your own, and one file for the same bytes

Database version 49. An update from 0.2.4 raises it from 48 on the first start,
adding one table, and keeps a recovery snapshot first; going back to 0.2.4 also
needs the data from before the update. See
[DEPLOYMENT.md](docs/DEPLOYMENT.md#3-update-and-go-back).

- Patterns shared with you show in **My patterns**, under your own, with their
  covers, following the folder and the words you choose. Each opens as a share
  does, and you can put it in one of your own folders; the person who shared it
  never sees where. Folder counts include them, and someone with only shared
  patterns no longer sees "no patterns yet".
- Sharing a pattern gives access to it and never makes a copy. Making your own
  copy is still your choice, where the person who shared it allows that.
- Files with the same bytes are one file on disk: an upload and its stored
  original, the same PDF in two people's libraries, a copy and the pattern it
  came from. Turning, cropping or adjusting a picture writes a new file, so the
  original and everyone else's stay as they were. Files from before this
  version are linked in the background after the first start. Where the disk
  has no hard links, files stay copies. Backups are as large as before.

## 0.2.4, a picture for everyone and an even feed

Database version 48. An update from 0.2.3 raises it from 47 on the first start,
adding one column, and keeps a recovery snapshot first; going back to 0.2.3 also
needs the data from before the update. See
[DEPLOYMENT.md](docs/DEPLOYMENT.md#3-update-and-go-back).

- Every member without a picture of their own gets a random pattern from
  Gravatar, drawn from a code for their profile and never from their email
  address. Under **Edit profile** they choose one of five kinds, or their
  letter. A picture they upload, or their own address's Gravatar when they
  turn it on, still comes first. `STITCH_GRAVATAR=off` asks Gravatar for
  nothing.
- Posts in the feed are the same width, their pictures fill one square (at
  most four, with a count of the rest), and long text stops after six lines
  with **Read more**.
- Every Community card has a square cover, with a book when the pattern has no
  picture, and the same room for its title and details. Ravelry covers are
  square too.

## 0.2.3, links worth sharing

Database version 47, as in 0.2.0: nothing changes on update.

- A link to Stitch Studio pasted on Facebook, Discord or similar sites shows
  the app's name, a short description and its logo.
- An opened Community pattern has a Copy link button. Where guests may browse
  Community, the pasted link shows the pattern's title, summary and cover, and
  opening it shows the pattern: to a member in Community, to a visitor as a
  guest or after signing in.
- A Ravelry pattern in Community opens its details, as it does on Social.

## 0.2.2, Community at a glance

Database version 47, as in 0.2.0: nothing changes on update.

- Community patterns look like the Ravelry posts on Social: a card shows the
  first page of a PDF pattern, or its picture, with who shared it, a short
  summary and when it was added.
- An opened Community pattern shows its picture first, then its facts, then
  its files.

## 0.2.1, a steady preview

Database version 47, as in 0.2.0: nothing changes on update.

- When an administrator views the app as a member, the phone's bottom bar and
  the wide screen's side bar stay in place while the page scrolls.

## 0.2.0, your Ravelry library

Database version 47. An update from 0.1.1 raises it from 38 on the first start;
see [DEPLOYMENT.md](docs/DEPLOYMENT.md#3-update-and-go-back). The details of every
Ravelry rule are in [the 0.2.0 notes](docs/RELEASE_0_2_0.md).

### Ravelry

- An administrator sets up Ravelry under **Settings, Server settings**: search
  with the read-only app, and **Ravelry accounts for members**. Nothing is asked
  of Ravelry until then.
- Members connect their own Ravelry accounts under **My Account, Connections**.
  Connected members see Ravelry on Social, in Community and in search through
  their own account, with covers, pattern details and, through their own
  connection only, photos and descriptions. A Ravelry account is not a way to
  sign in to Stitch Studio.
- **My Library, Ravelry library PDFs** lists the PDFs in a connected member's own
  Ravelry library. After **Allow PDF downloads**, **Import** brings one file into
  the import queue, where it is reviewed and saved like an upload. The original
  PDF is kept and opens in the reader. An imported pattern stays private:
  sharing, remixing and Community publication refuse it.
- My Library shows a member's Ravelry favourites, and Social can show what their
  Ravelry friends did.

### Reading and places

- Signing in opens **My Library**: your patterns, Shared and Community. **Social**
  is the feed, with Feed, Following, My posts, orders and Trending, and loads
  further posts as you reach the end. **My Studio** holds projects, the stash,
  the tools and the Pattern Editor.
- Patterns open straight into a reader, without making a project. Your private
  notes on a pattern, with their links, open from **Notes and links** while reading. A project can pin
  further patterns, each with its own reading place.
- **Settings, Preferences** has the menu, the start page and the reading size.
- Sign-in names match in any case: `Admin` and `admin` are one account.
  Passwords stay case-sensitive.
- A member can choose under **My Account, Profile** to show the Gravatar picture
  of their confirmed email address until they add their own. It starts off, and
  the server, not the browser, asks Gravatar.
- Phone layouts for Social and Community were tidied, and the controls of the
  page for guests are as large as everywhere else on a phone.

### Update

- Make and download a backup in **Settings > Backups** first. The update raises
  the database from version 38 to 47 at the first start, completely or not at
  all, and an older image refuses to start on the updated folder. Going back
  means restoring that backup with the older image.
- If two accounts have names that differ only in case, the update refuses to
  start and says how many there are, naming nobody. The database stays at
  version 38 until an administrator settles which account keeps the name.
- Backups leave out Ravelry secrets and connections. After a restore, enter the
  secrets again and members connect again.

### Known limits

- Ravelry was checked against an invented Ravelry in the automated checks. The
  owner connected a real Ravelry account and imported one real PDF on one
  server. Other real Ravelry behaviour, such as an expired or withdrawn
  authorization, was not tried.
- Tested in containers on one computer, in desktop browsers at phone, tablet and
  desktop sizes. Real phones and tablets were not tried.

## 0.1.1, easier sharing

- An empty Projects page offers patterns from your library to start your next make.
- Sharing a pattern asks who to send it to. Extra permissions and an optional preview are under More options.
- Community submissions start with the pattern's saved details and a short sharing reminder. You can send selected patterns or a folder together and retry any that did not go through.

## 0.1.0, the first release

Published as `v0.1.0` on 2026-12-21. Earlier `sha-COMMIT` images remain
interim builds. Database version 38.

Stitch Studio keeps each person's patterns, projects, stash, tools and shopping
list private. Others see only what someone shares with them on purpose, posts,
or publishes to Community.

### Most recent changes

- **New project** can import a pattern on the spot. The import opens beside the
  form, and the saved pattern is chosen for the new project. Cancelling keeps
  the form as it was.
- **My Account** is organised into Profile, Sign-in and security, Privacy and
  safety, Import assistance, and Usage and costs. Phones show a short list
  that opens one section at a time, with a way back. Wider screens list the
  sections in the Settings sidebar.
- On desktop, the logo now lines up with the sidebar's close button.
- Removing files that nothing uses any more, after a draft expires or a photo
  or project is deleted, no longer fails when another change is saved at the
  same moment. Before, such files could stay on disk.
- Earlier in this release: phone layouts with labelled choices, the new
  artwork, your account as your social identity, Patterns > Shared with me,
  private folders, writing a pattern from scratch, and imported PDFs and
  pictures that open for reading first. The full list is below.

### Install, back up and update

- Install with the image's digest, as in [DEPLOYMENT.md](docs/DEPLOYMENT.md).
  The image is for linux/amd64. Unraid has a template.
- Before updating an existing server, make a backup in **Settings > Backups** and
  download it. The update raises the database to version 38 at the first start,
  completely or not at all. An older image refuses to start on an updated
  folder, so going back means restoring that backup with the older image.
  [DEPLOYMENT.md](docs/DEPLOYMENT.md#3-update-and-go-back) has the steps,
  including servers from before backups existed.
- Only one container may use a data folder.

### AI and OCR are optional

- Everything works without a model. AI help is off until an administrator turns
  it on and sets up a connection. After that, new imports use it in the
  background by default, and each member can turn this off under **My Account >
  Import assistance**. Suggestions open as an editable draft beside the original.
  AI can miss a step, size, repeat or stitch.
- Scanned pages can be read with local Tesseract OCR on the server. The image
  has no language data: an operator installs the languages they want, as in
  [OCR.md](docs/OCR.md). OCR can misread stitch names and numbers.
- As-written steps keep the author's wording. Stitch counts are not checked, and
  pictures are not turned into charts.

### Known limits

- Tested in containers on one computer, in desktop Chromium and WebKit at phone,
  tablet and desktop sizes. Real phones and tablets, the installed app, a real
  camera, wake lock, remote input, Unraid and a real proxy have not been tried.
- The texts in languages other than English were not read by native speakers.
- More limits are in the [README](README.md#current-limitations).

### All changes in 0.1.0

- Write a private pattern from scratch with a short guided form for details,
  supplies, instructions and a preview. Blank lines become readable steps,
  without AI or calculated stitch counts. Interrupted creation can be retried
  without making another pattern. Existing project versions stay intact.

- New Stitch Studio artwork: the wordmark logo in the sidebar, menu and sign-in,
  the square icon when the sidebar is collapsed and for the browser tab and home
  screen. The artwork follows the app's light or dark setting. A custom name or
  icon from Settings still replaces it, and Reset brings it back.
- Your account is your social identity. Post, comment, like and follow with
  nothing to set up; members see your username, and a preferred name, a few
  words and a picture are optional in My Account. Nothing is posted for you and
  your email address is never shown. Existing names, choices, blocks and holds
  stay; a deleted profile stays off until you turn it on. Database version 38.
  An app that was already open keeps working: every name the server sends is
  text, the preferred name or else the username.
- Phones: adding patterns starts with a labelled choice and one short sentence,
  with types, limits and grouping a tap away and Start import always in reach.
  Home puts the feed first with one New post action. Workshop sections,
  pattern collections, folders and views are labelled choices, so your patterns
  are on the first screen.
- Patterns › Shared with me lists the patterns others share with you now,
  beside My patterns and Community. They stay read through the share: nothing
  is copied, and an ended share is gone at once.

- Administrators can open a separate, labelled read-only view of an active
  account for support. It expires with the administrator's sign-in or after
  20 minutes, blocks changes and AI requests, and keeps browser work isolated.

- My patterns has private folders and selection checkboxes. Selections can be
  moved, sent to another member, or attached to a feed post after preview.
  Full pattern-file access follows the post's audience and current visibility.
  Removing a folder keeps its patterns.
- Imported PDFs and pictures open for reading immediately, with zoom and an
  editable text copy. The original stays close while editing, including its
  pictures. Website and pasted instructions also open without a native review.
  Organising the copy into native steps is optional, with AI help available
  according to account preferences.
- The optional native editor has four stages: details and picture, supplies and sizes,
  editable instructions, and a preview. Desktop keeps the original alongside
  the current stage; tablet and phone offer an original panel. Saved choices
  resume when reopened, and chosen details apply at final use without moving
  existing projects to a different version.
- New pattern imports use available AI help in the background, with personal
  AI/OCR choices and connection selection in My Account. Suggestions open in the
  editable draft beside the original; choosing to use the pattern stays explicit.
  Failed or stopped help keeps the draft, and existing imports are not sent again.
- Add yarn and stash forms offer scanning and typed barcode lookup at the top.
  Catalog CSV imports now accept a product photo address. When available, that
  photo is copied into the new yarn or lot; missing photos do not block saving.
- Separated personal AI connections in My Account from operator settings under
  Server AI. Operators can allow personal hosted providers and offer an approved
  local server default to all members. Saved personal connections are retained
  when disabled; unsent personal requests stop before reaching a provider.
- Grouped posts and shares under Home, and projects, patterns, stash and tools
  under My Workshop. My patterns and Community are tabs of Patterns.
- Added a guided import editor with one editing action at a time, an optional
  AI starting choice and the full review tools available under Advanced.
- Sharing now uses the account username without a second identity setup.

- Refined the owner walkthrough findings: passage previews and editing come
  before detailed import notes, AI setup is reachable while assistance is off,
  and pattern actions have readable names. Community previews handle long
  imported titles and explain missing fields.
- Added a personal sign-in page choice and an explicit option to delete a
  pattern's projects too. Keeping projects preserves their saved pattern version.
- Catalog CSV imports accept longer source cells, match familiar column names,
  read explicitly labelled measurement units and offer a downloadable template.
  Extra source columns remain private; importing never changes saved stock.
- Added in-app server controls for optional AI help, timezone and network
  settings. Admin choices take effect on save and survive restarts. Mail settings
  saved in the app take precedence over deployment defaults.
- Refined screen text and default messages using everyday wording and simpler
  punctuation. Imported instructions keep their author's original wording.
- Keep a chart's reading choice when it first opens, including on a slower
  connection. Saved AI choices are read consistently with the pattern text.
- Explain a full device during an offline download and clear the partial copy
  even when storage cannot save a failure record. Unsent work stays separate.

The owner chose to release this version on 2026-12-21. The device and
home-server checks under Known limits have still not been done.

Release preparation includes maintenance fixes for the build tools and the
HTML selector library used when reading web pages.

- Keep your own pattern library, stash, tools, shopping list and projects.
  Share selected things on purpose; opt in to profiles and the photo timeline.
- Bring in PDF, picture, text, Markdown and supported web-page patterns. Make
  editable written steps, keep the original close by and use optional AI or
  local OCR help. Supported ruled colourwork and symbol charts have their own
  source comparison and legend tools.
- Craft from a saved pattern version with counters, working steps, bookmarks,
  a focus view and offline project copies. Later pattern edits leave existing
  projects on the version they use.
- Keep attribution and permissions with shared copies, remixes and Community
  contributions. The shared barcode catalog starts empty and publishes details
  after review; it never changes saved stock automatically.
- Choose registration and guest access for your server, with optional email
  verification and password recovery. AI connections have explicit source,
  destination and spending choices; local AI is restricted to operators.
- Use a warmer English interface, with layouts for desktop, tablet and phone.
  Long import notes stay available without taking over the editing screen.

As-written steps preserve wording rather than claiming checked stitch counts.
AI suggestions need the person’s choice and can be edited. Listings without
instructions still need the actual pattern. Real camera, wake-lock, remote-input
and home-server checks remain part of the owner walkthrough. Packaged iPhone,
3D and Ravelry integration are planned after this release.

## Development history

These notes record earlier implementation slices. The 0.2.0 summary above
describes the current scope; older notes can describe an earlier stage.

Chart drafts now use the same friendly save language as written patterns.
Long check lists and final-save notes stay available in expandable sections,
with original-file information and the save action close by. The final English
pass also refreshes import, help and error wording.

Single-pattern imports now save and open directly. Optional AI/OCR help stays
close by, and AI suggestions can be revisited after closing the window or
reloading. Try suggestions together, or keep the remaining original wording as
editable steps in one action, with unchecked counts and original pictures nearby.
Photo-heavy reference previews fit within the existing image limits while the
original file stays unchanged.

Imported instructions can now become editable steps directly in review, without
AI. Give a step a name, split it at the cursor or join it to the next one while
keeping the original close by. These steps keep their wording and show that
their stitch counts are unchecked. Approval remains your choice.

AI import assistance now has a knitting and crochet glossary in its instructions,
including US/UK stitch names and Tunisian terms. Your pattern's own definitions
come first. Saved requests keep the reference version they originally used.

Imported-pattern review keeps the original beside your edits on larger screens.
Phones and tablets have sliding Original and Edit panels that return you to the
same field and cursor. You can zoom the page or jump to the matching source text.
Unfinished edits stay with their step while you compare other instructions.

Source-legend readings can now keep a supported special stitch's complete
multi-line definition in the native instructions. Choose the whole definition
and check the preview; its stitch count stays marked as unchecked.

**Read a source legend** can now keep supported source conditions and custom
work in native instructions without an AI request. Check the suggested wording
before choosing it; these parts show that their stitch counts are unchecked.

Crochet AI assistance now receives practical pattern-reading instructions in
its system prompt, including turning chains, repeat endings and stitch
destinations. For supported symbol rows, the app keeps known work in source
order while AI identifies only the unclear marks for your review.

PDF imports now keep continued instructions with their row when smaller side
captions sit alongside them. New reading copies use this grouping, including
optional OCR; earlier extractions and approved patterns stay as they were.

AI-assisted imports now keep shortened rows distinct from full rounds. For a
starred instruction, choose an area containing its complete note: the note stays
with the native working step. These steps clearly show that their stitch counts
haven't been checked. Unfinished bracketed passages stay in review, along with
their working continuations.

**Read a source legend** now keeps supported row and round ranges together as
native instructions, including adjacent pairs such as rounds 87 and 88. The
selected legend must define an abbreviated label. Shortened rows and marked
rounds stay in review until their extra instructions can be carried through.

Image-assisted imports can now suggest readable native instructions for custom
stitches and techniques. The preview marks their stitch counts as unchecked.
Choose the wording you have compared with the source; other unread parts and
earlier review choices stay available, and known instructions keep their checks.

Native PDF review now has **Read a source legend**. Preview supported readings
from your source, choose the ones you checked, and save them into the native
draft without an AI connection. Earlier edits and the original stay available;
approval is still your separate choice.

AI-assisted imports can now offer readings built directly from supported source
legends, keeping quantities and repeated groups intact. They're labelled as
built by Stitch Studio, separately from model wording, and stay available for
review when AI adds nothing. Unsupported or uncertain readings remain unchanged.

AI image requests now include positioned words from the selected PDF area when
its text layer is available. You can read those words in the request preview.
For clearly identified rows and rounds, the app keeps the source label and
printed stitch total while AI suggests the working wording. Incorrect printed
counts stay visible for review, and lost working quantities or changed
stitch/chain destinations are checked separately. Whole-pattern import quality
is still being tested.

Native crochet imports now keep several stitches in one starting chain or in
each stitch, including quantities for different sizes and corrected wording in
the reader. Earlier saved patterns keep their original interpretation.

AI help can now look at selected areas of a PDF or picture reading copy.
Choose a legend or instruction, check the exact images in the request preview,
and then decide whether to send them. Image suggestions stay in native review;
your originals and earlier saved versions stay as they were.

AI help now leaves symbol-heavy numbered rows in review when it cannot read
them, instead of suggesting that they belong in the pattern notes.

PDF imports now keep unequal instruction and photo-caption columns separate,
and keep a row's label with its wording. Ambiguous tables still ask for a source
check. Earlier saved extractions and approved patterns stay unchanged; the new
layout also works with optional local OCR.

Website imports now keep short phase headings such as a bind-off heading for
review. Glossary bullets and explanatory supplies notes stay separate from
working steps. Known instructions still keep their stitch checks, even when
the source puts them in a list or heading. Existing saved versions stay as they
were; optional AI help can suggest these source roles for you to check.


Native patterns can now keep a cropped schematic beside the working steps.
Choose the part of the source page you need, give it a caption, and check that
it is a supporting diagram rather than a stitch chart. Its exact image stays
with the approved pattern, including offline copies, sharing and exports.
Private review notes stay private; the caption travels with the diagram.


Native review can now separate a printed section heading from the paragraph
below it. Check the label, add a note, and mark it as a new section; its rows can
then begin at 1 again. AI help can propose this choice, but instructions and
stitch-count errors stay in the work for review.

Native review can now keep sizing, supplies and background as reference notes
beside the working steps, with the original wording and source comparison.
Optional AI help can suggest these notes. An information-only draft still needs
the actual instructions, and free rewrites cannot introduce guessed numbers.

Website imports now keep section and pass labels instead of flattening them into
ordinary text. In the preview, you can choose just the tutorial or pattern
section, keep the supplies and notes you need, and edit it before saving. The
original page stays in your library. If you switch sections after editing, the
app asks before replacing your text.

Native review can now keep measurement instructions, shaping and unsupported
techniques as work steps to follow exactly as written. They stay beside their
source, work in the reader and retain every size and condition. The app clearly
says when their stitch counts are unchecked. Optional AI help can suggest these
steps, but titles, credits and measurement-table cells are not work instructions,
and known count errors still need resolving before approval.

Photos and screenshots can now become native pattern drafts too. Add the pages
in order and, with a local OCR language installed, review the recognised work
beside your pictures. Original files and older projects stay as they were.
Approved native versions can carry their reading source through sharing,
Community, exports and backups. If a language pack is missing, the app explains
how to ask the person running your studio for help.

Scanned PDF pages can now be read with optional local OCR and brought into native
review. Operators choose and verify small language packs; pattern pages stay on
the server, and the originals are kept. Every recognised page asks for a careful
comparison before approval. Saved results keep working after a restore even
before language data is reinstalled.

The studio now has a warmer English voice, from a first pattern and an empty
stash to project notes, sharing, import review and getting help. Costs, privacy,
unsent work and permanent actions keep their precise explanations.

Import assistance can now organize original supplies and gauge facts into native
pattern details and keep assembly instructions as steps to follow. Every choice
stays linked to the original words and needs your review. Older suggestions also
respect facts you have edited by hand.

Crochet imports now understand simple front- and back-loop instructions and more
starting-chain wording. Loop placement stays visible in corrected steps and
shared patterns, with each size's stitch counts preserved.

New imports keep bracketed instructions together across PDF line breaks, so the
native reader and optional AI help receive the complete instruction. Wrapped
destinations and repeat counts stay with their group. Earlier saved versions
keep their original interpretation.

New native imports keep stitch groups worked in each chain space together, in
the right order. The working steps show where each stitch goes, while unknown
repeat and stitch counts stay unknown. Earlier reviewed versions keep their
original interpretation.

Compatible import servers can now use native pattern tools: a single request
includes the reader's supported forms, and the app builds source-linked join
and group suggestions from a typed reply. Unsupported work stays in the pattern.
You can also choose whether a supported server thinks before answering. Both
choices appear before sending, and every suggested change still needs review.

- New native imports retain round-ending slip-stitch joins and their stated
  beginning-chain destination. Counts remain unknown where the source does not
  establish them. AI requests follow the draft's parser so older reviews can
  continue without changing their interpretation.

## Import assistance settings (development)

For partly understood English instructions, AI requests now target unread
clauses and show the full original instruction as context. Chosen changes keep
the surrounding work and earlier text edits. Ambiguous or changed fragments are
refused, and ordinary native review is still required before approval.

Repeated PDF page headers, footers and matching page numbers are omitted from
AI requests by default. The preview shows what was left out, while keeping the
original source. Recognized instructions and pattern facts stay in context;
you can include page labels when you need them.

Import requests now work in small passage batches, including within a dense
single page. Each preview shows its range and remaining passages, and the next
batch needs fresh consent. Earlier choices stay in the same native draft.
Requests include tested native-reading examples for crochet groups. A model can
return no changes without reporting a false failure; you can continue reviewing
the original. Cut-off replies suggest using fewer passages. Real-pattern quality
is still under evaluation; a successful request does not mean a pattern converted.

Import assistance can now make a consented text request through OpenAI Responses,
native Claude Messages, an OpenAI-compatible chat endpoint or operator-only
Ollama. Each suggestion stays beside the exact source passage. Choose wording
to take into the native draft, then use the ordinary review and approval flow.
Requests for different page ranges can improve the same draft without replacing
earlier human edits. Nothing is approved or applied to an existing project for you.

Requests have a hard deadline and can be stopped. Invalid or cut-off replies
publish no suggestions; reported usage is still accounted for. Unknown or
unpriced usage stays unknown. There is no automatic retry, model download or
remote fallback. Custom compatible endpoints may omit an API key. A successful
text request confirms only that path with those exact settings, not OCR or vision.

Connections to OpenAI, compatible servers and Ollama can opt into JSON-schema
replies when supported. Exact source references are then constrained during
generation and still checked on receipt. The format is included in consent;
unsupported requests never retry in another mode. Unchanged instructions stay
unchanged, and nullable provider usage details keep their known token totals.

Controlled provider fixtures verify the request-to-native-review path. Live
provider credentials and common-pattern import quality still need acceptance;
this does not yet claim general scanned-pattern or chart understanding.

Local LLMs are reserved for server operators. Regular members can set up hosted
providers, while local personal and shared connections are hidden and refused.
This also applies to older recognition routes and queued local attempts after
a role change. Existing settings and pattern files are kept.

When optional AI is enabled, each person can save private import connections and
dated token rates, and choose monthly and per-import spending limits. Administrators
can offer server-funded connections with member allowances and approve local AI
server addresses. Keys stay write-only; changing a destination requires entering
its key again or clearing it. Backups keep settings while removing keys and
disabling connections.

Saving settings does not contact a provider or download a model. Operators can
choose a shared default; regular members are offered hosted connections only.

The internal accounting core now reserves estimated spending atomically across
concurrent attempts, keeps retries separate from replay, and preserves unknown
costs after a timeout, cancellation or restart. Restore never retries an attempt.
Native import now offers an exact text-and-destination preview before consent,
including the selected pages, dated rates, estimated reservation and who funds it.
Usage screens and downloads distinguish estimates, unknown exposure and a cost
checked with the provider. Personal records stay private; operators see funded
totals without other people's pattern titles or source text. Checked amounts and
retry receipts survive restore; private request bodies do not.

Provider execution is now connected to reviewed native suggestions as described
above. No common-pattern conversion quality is claimed by the controls alone.

## Native import flow (development)

Written drafts can now keep explicit crochet space destinations: next, same or
each space, including a stated chain length and stitches per space. Counts involving
those spaces remain unknown, with a review note; the app never treats a space as
one available stitch. Corrected wording keeps the destination too. This is a new
pinned parser profile; earlier approvals keep their original rules.

Source extraction now pins a layout profile too. It keeps continued instructions
together above distant diagram labels, and proposes size-table rows beside prose
without losing cells near the page edge. The original line order and every word
remain available; uncertain layouts still need review. Older extracted results,
approvals and transfers keep their original bytes.

New drafts also pin a parser profile. It recognizes ordinal row/round labels,
repeat references and paired US/UK crochet names, and avoids reading prose or
measurement numbers under a size heading as size labels. Existing approvals and
transfers keep their original interpretation and bytes. Ambiguous tables and
unsupported instructions still need work; this is not common-pattern acceptance.

Adding a pattern through the import screen now starts local source extraction and
a written native draft. If the craft is unclear, Stitch Studio asks first. Review
and approval stay explicit; the reviewed version opens in the native reader, with
the original available for comparison. A project started there uses that exact
version. Closing the browser does not stop processing; restarting or restoring the
server leaves unfinished work interrupted for an explicit retry.

This remains a limited converter. Geometry-dependent size tables, stitch-space
construction and other unsupported wording still need import work. Scans and
unsupported charts remain unresolved. No hosted AI, OCR model or automatic approval
is introduced here.

## Unreleased

This will become 0.1.0. Until then the app calls itself 0.1.0-dev.1.

### Share a chart you’ve reviewed

- Choose which native charts to include with a pattern, preview what the other person will see, and confirm the original files that go with them.
- Your private review notes stay with you. You can add a new explanation for a corrected cell when it would help the reader.
- Permitted copies and remixes keep their charts. Community submissions can include charts for review, publication and adoption.
- Received charts open in the native reader, and projects can keep their exact chart version and source files offline.

### Nothing is shared any more

- **Each person has their own patterns, labels, yarn, stash, tools, shopping list and statistics.** Other people do not see them, also not
  administrators, in no list, search, number, file, export or address. Only Community patterns are there for everybody.
- **Updating from an older version:** what is known to belong to one person goes to them. For everything else the app does not guess. It is kept,
  nobody sees it, and the person who runs the server says whose it is with `ownership-report` and `assign-ownership`
  ([how](docs/DEPLOYMENT.md#records-without-an-owner)). Old backups can still be restored.
- A project that was started with a pattern that is now somebody else's keeps its version of it.
- The database refuses a record without an owner, a change of owner, and links between records of two people.
- Administrators see in the list of actions what concerns accounts, backups and Community, not what others do with their own things. The server's log in
  the app shows requests, messages and errors without addresses, names of files or search words. Files that a backup lacks are counted, not named.
- A project can be deleted from its own page.
- `scripts/smoke_compose.py --suite privacy`, which can begin on an older image.

### Mail, accounts with a confirmed address, and forgotten passwords

- **Open to everybody** now needs a mailbox: whoever wants an account gets a link by email and chooses a name and a password with it. Before that there is no account.
  Without a working mail server nobody can join that way. If you had chosen it already, set up mail, or choose another way.
- **Forgot your password?** sends a link, if you confirmed an address under **My Account**. Addresses from before are kept, and count only after you confirmed them.
  A temporary password from an administrator and the command on the server work as before.
- **Settings → Mail Server** is new: the address for links, a test that says what is wrong, and a switch that always works. The saved password is not handed to another
  mail server. Existing settings stay. Add the address of your Stitch Studio there, or `KNITTING_MAIL_ORIGIN`.
- **Not encrypted** is refused now for mail servers on the internet. The app checks certificates and never goes on without encryption.
- The app no longer tells an address to anybody who asks for a new password. It tells you by email when your password or address was changed.
- After a restore mail is off, and links from before do not work. Database version 10.
- `scripts/smoke_compose.py --suite mail`.

### Sharing one thing with one person

- **Nothing changes until you share something.** After an update nobody has a sharing name, and nothing is shared.
- **A sharing name** under **My Account** is how others find you. Only the exact name finds anybody, and it shows nothing else.
- **Share** on a stash item or a pattern shows it to one person, read only, after a preview of exactly what they will see. An item shows only the
  details you tick. A pattern is shown as its version at that time.
- For a pattern you say where it comes from, and choose whether the other person may keep a copy, make their own version or pass it on. Unknown origin
  means looking only. Community patterns keep their terms, and a pattern shared with you passes on no more than you were allowed. Copies are offered now.
- **Shared** lists what is shared with you and what you share. A copy keeps where it came from, in the app and in its exports, and stays after the share ends.
- What a pattern came with goes along at every step: Community terms and every earlier sharer's statement and permissions are shown before you decide, kept
  with your copy, and written into its text, Markdown, text-PDF, JSON and archive exports. Original files stay byte for byte as they were.
- Trying a request again gives its first answer only if everything in it is the same. Every lookup of a sharing name counts towards a limit of 30 a minute.
- Ending a share, deleting the pattern, giving up the sharing name or turning off either account stops it at once. Shared things need a connection.
- Backups and restores keep sharing names, shares and copies. Database version 11.
- `scripts/smoke_compose.py --suite sharing`.

### Profiles and the timeline

- **Nobody takes part until they choose to.** After an update nobody has a profile, a post or a follower. A sharing name is not a profile, and nothing
  of an account is filled in. (Changed by database version 38: every account now has its own profile from the start, and nothing is posted; see the top.)
- **A profile** under **My Account**: a name and a few words that you type, a picture if you like, and who may open it: only you, members, or everybody.
- **Timeline**: posts with words and up to eight pictures, uploaded or taken from your own projects as a copy, for only you, chosen people, followers or
  everybody, chosen each time. Pictures are drawn again without hidden details. A posted copy does not change when its project or photo does.
- Following needs the author's yes. Likes and comments count once, also when a request is sent again.
- Its author can change the words of a post, which then shows "edited"; nothing else of it changes. A post can be narrowed in place. More people, also more
  chosen people, makes a new post without the old comments and likes. Withdrawing stops every read at once, also of pictures.
- **Turn off** hides everything social of a person, **Delete profile** removes it, both after showing how much. **Export my posts** has only your own.
- Guests read only what is for everybody, and only while guests may browse. Administrators see no more than anybody else.
- Backups and restores keep profiles, posts, pictures, follows, likes and comments; pictures that were not posted yet are left out. Database version 12.
- `scripts/smoke_compose.py --suite social`.

### Blocking and reports

- **Block** somebody you see on the timeline or in a share: both ways, neither sees the other's social things any more, follows and shares between you end,
  copies stay. **Unblock** brings nothing back. Your list is private and shows the name you saw.
- **Report** a post, comment, profile or something shared with you. The server keeps exactly what you saw, with its pictures or files, and your reason.
  Reporting hides nothing. **My reports** shows your own and what became of them.
- **Settings → Reports** for administrators: the evidence without who sent it, and a decision with a reason: dismiss, hide the post, comment or profile, or
  end the share. Only what is still as it was reported can be hidden or ended. What is hidden stays hidden through edits and new profiles until it is shown again.
- Decided reports are deleted 90 days after the decision, or sooner by an administrator; what was decided and what is hidden stay. Backups keep all of it.
  Database version 13. Your social export has your blocks and reports.
- `scripts/smoke_compose.py --suite moderation`.

### While you crochet

- **Working steps** in every project: your own words, in your order, each with a place in the pattern that you choose, or none. The chosen step
  is shown large above the pattern, its page is highlighted, and **Next step** and **Previous step** go there. Moving between steps never
  counts anything. Steps are yours only, are never read from the pattern, and point only at the version of the pattern that the project keeps:
  if that file is gone, the step says its place is not available and does not jump elsewhere.
- **Bookmarks** take you back to a page. The chosen step, the page and the step's text size come back after a reload, without a connection,
  and with **Continue**.
- In a pattern that is text, a step or bookmark can keep words that you select. Its place is that paragraph, and the words have to be in it:
  the same words further down are another place. Until the text is there, the place says that it is being looked for, and a place that
  this device cannot find is shown as not available, never guessed.
- **Keys** for each project, when you turn them on: Space, the up and down arrows, + and − count the chosen counter, Page Up and Page Down go
  between steps, which is also what most page turners and presentation remotes send. The list is under **Working steps**. Keys held down, typing,
  dialogs and menus count nothing.
- **Focus view** shows only the pattern, the step and one counter, full screen where the browser allows it.
- **Keep screen on** while a project is open, if you ask for it and the browser can. It is given back when you leave.
- **Stitch abbreviations**: US and UK terms side by side, with a warning where the same letters mean different stitches. It works without a
  connection and never changes your pattern.
- **Home** shows your own shopping list. **Settings → Menu and reading** hides sections that you do not use from your menu, and sets the size
  of working steps, on a phone as well; this changes only what you see, not what you may open.
- A browser window that still has the app from before stops storing when another window updates, and says so: nothing that waits to be
  sent is moved, removed or sent twice.
- The shopping list says what is missing before you save an entry.
- `scripts/smoke_compose.py --suite crafting`, which can begin on an older image.

### A product catalog for everybody's barcodes

- **Nothing changes until an administrator approves something.** A new or updated installation starts with an empty catalog. Nothing is
  taken from anybody's stash, and adding to your stash never suggests anything.
- **Scan barcode** still shows your own lots first. After them, signed-in members see what the shared catalog says about the product, if it has
  approved a description: **Add with these details** fills in a new lot of your own, marked as coming from the catalog, for you to check and save.
  It is never somebody else's lot, and a later change in the catalog never changes a lot you saved. Guests see no catalog.
- **Suggest this product for everyone**, or **Suggest a correction** of an approved description, sends only product details: name, brand, line,
  colour, product code, fibre, weight class, category, hook type, and the weight, length, hook size and gauge on the label. Amounts, dye lot, price,
  notes, photos and places are never sent. **Copy details from my lot** copies only those details, and only when you ask. You see exactly what is
  sent and that reviewing administrators can read it, and you confirm it.
- **My product suggestions** in your stash shows what you sent, its state and what reviewers said, and lets you change, withdraw, delete or download
  it. Nobody else sees a suggestion that waits. An approved product shows no author.
- **Settings → Product catalog**, for administrators: review suggestions against the description they change (one that is out of date has to be
  looked at again), archive or bring back products, and **import** a UTF-8 CSV file. An import publishes nothing until its columns and units are
  chosen, every row is previewed, and that exact preview is confirmed. It never overwrites a correction that came later.
- Declined and withdrawn suggestions, and what a reviewer wrote about them, are deleted after 90 days, or at once if you ask. Deleting an account
  deletes its unpublished suggestions. A preview is deleted after a day if nobody confirms it, and an uploaded file 90 days after it was confirmed.
- Backups and restores keep the catalog, suggestions and confirmed imports. A preview that waits is not resumed in a restored library. Database version 16.
- `scripts/smoke_compose.py --suite catalog`, which can begin on an older image.

### Reading the text of your own pattern

- **Extract source text** on a pattern you own reads the text of one saved version of it, here on your server: no AI, no OCR and no outside
  service. You choose the version and the file (its PDF, or a text or Markdown file), and the window says which one is read, also when the
  pattern has changed since. **Save the pattern as it is now** makes a version first.
- The result is extracted source text, labelled as such. It is not checked, and nothing is turned into instructions, counted or interpreted.
  Every page is there, a few at a time, beside a picture of the original page, in a proposed reading order or in the order of the PDF tool.
  Two columns are read one after the other; three or more columns, tables, turned or overlapping text keep the tool's order and say that the
  order is uncertain. Headers, footers, page numbers and text in the margin are marked, never left out.
- A page without a text layer says that it needs OCR, which is not available here yet, and keeps its page. A text or Markdown file keeps its
  exact text, lines, blank lines and characters, emoji and accents included.
- **Download text** and **Download JSON** (the documented `stitch-source/1` format) are yours alone. Nobody else, administrators included,
  can see an extraction. Extractions are kept 30 days after they finish, or until you delete them; deleting the pattern or the account
  deletes them at once; from the 31st day on an extraction is gone everywhere, and sending an old request again never makes it anew. A restart
  or a restore never starts one again by itself. Database version 17.
- Each extraction runs in a process of its own with limits on memory, time and size, so that a large or odd file cannot slow the rest of the
  app. Cancelling ends it at once, whatever step it is at. A file over a limit fails with that reason; nothing is cut short.
- `scripts/smoke_compose.py --suite extraction`, which can begin on an older image.

### Written-pattern drafts from your own source text

- **Make a written draft** on a finished extraction reads its text into sections, sizes, materials, set-up rows and rows or rounds with
  their stitch counts, here on your server, without AI. It reads a declared part of English knitting and crochet (US and UK terms) and says
  what it does not read: nothing is guessed, and every character of the source is either represented, left out for a stated reason, or still
  to decide.
- The draft shows the source beside what was read. Problems jump to their place in the source: a stitch count that does not add up for a
  size, a size given no number where the instruction needs one (`4 (-, 8)`), a row number that comes again without a new part or cast-on,
  a gap in the rows, a repeat that does not fit, a stitch whose meaning depends on US or UK terms, text that was not read, a page that
  needs OCR, has pictures or an uncertain reading order. Every size keeps its own label and counts. Under a materials or gauge heading only
  lines in a declared fact form count as materials or gauge; an instruction there is read as one, or stays to decide.
- You decide with a reason: correct a statement (the original stays beside your correction), keep a passage as written text, leave it out
  (header, decoration, photo caption, repeated text, not instructions), or decide about a page. A problem is never ticked away; only a
  change of what causes it clears it. Saves from two windows never overwrite each other unseen.
- **Approve** turns a draft with no problem left into a new version of the pattern, with exactly the files of the version it was read from
  and the written pattern (`stitch-native/1`) beside them. The pattern as it is today, earlier versions and every project stay as they were;
  a new project uses it only when you choose that version. Notes that remain, such as text kept as written, go with it. Approving does not
  say that anyone has made the pattern.
- Drafts are yours alone, also for administrators, and are kept 30 days after their last change. Deleting the extraction does not end a
  draft; deleting the draft keeps the approved version. Pattern and project exports and the ZIP package carry the approved written pattern.
  Backups keep drafts and approved versions; a restart or restore starts nothing by itself. Database version 18.
- `scripts/smoke_compose.py --suite native`, which can begin on an older image.

### Reading an approved written pattern in a project

- A project of a version with an approved written pattern has **Read the written pattern**. It shows one step at a time, as the author wrote
  it and in their terms: set-up, rows and rounds with RS or WS, the row a reference works again, a correction beside the original and its
  reason, what the pattern says and what was counted for your size (a number it does not give shows as ?, never as 0; for a range or a
  reference they are labelled as the counts after all of it, except on its last row), and the notes that
  stay with it. A corrected step is said in full from what was approved, in the pattern's own names: 'to last 2 sts', rings,
  chains from the hook, turning chains and every kind of repeat. Where what was read does not keep where a crochet stitch goes ('next' or
  'same' stitch, a stitch or a chain), it is not guessed: the clause says to follow the corrected words, which are shown as approved.
  Materials and gauge are shown as written, never turned into measurements.
- **Previous row** and **Next row** go through ranges, references and repeats without writing them out. You can follow the turns of a repeat,
  also nested ones; where the pattern does not say how many there are, the turns stay unknown and are bounded. **Show it worked out** writes
  one row out for your size, up to a limit of pieces and of work, so a row of repeats that make nothing never takes long. A reference or
  repeat that a size works 0 times is skipped for that size and listed as not worked; it is never treated as unknown. The size is chosen per
  project; when your place is not in another size, you choose where to go.
- Moving through the written pattern only moves your reading place. It never counts, ends a part, starts a timer or records work. The place
  is saved like the rest of the reading place: on the device while offline, sent once, and kept across windows, restarts and restores.
- **Compare with the source** shows the text the step was read from, marked, and its page only when the pictured pages are of that very
  file. Working steps and bookmarks can hold a place in the written pattern, with words chosen from the step; a place that is not in it
  shows as not available. The library shows an approved written pattern from **History** to read, without keeping a place.
- Only the approved bytes are read, checked by size and hash; nothing is parsed or asked of AI when you open it, and it says that the
  conversion was reviewed, not tested by making it. Keeping a project on the device now includes the written pattern and its source file; a copy kept before says it is incomplete until it is downloaded again.
  Exports and backups keep places in it. Database version 19; the device storage moves to version 4, so a window of the earlier app says it
  was updated in another window.

### Passing on an approved written pattern

- When you share a pattern, send it to Community or remix your own copy, you can choose to include its approved written pattern. Nothing
  goes along until you choose it. You can choose one made from the pattern's files as they are now; if the files changed since, you are
  told to approve one of them first.
- You can write an explanation for any correction, for the people who get it. Nothing is filled in for you. Your own reasons, notes,
  other files and approval never go along. The written pattern goes with every word of the text it was read from, also parts left out of
  the steps. The dialog says this before you confirm, and the preview shows exactly what goes.
- The person reads it marked as reviewed before it was passed on, with your explanations. A copy, a Community copy or a remix keeps it as a
  version of its own. That version can be read in a project and kept on the device, and it stays when the share ends or the original goes.
  Changing the copy's files makes a version without it. A curator reads exactly what was sent. Members and guests read the version that is
  offered now; guests only while both guest switches are on.
- Reports keep the written pattern the person saw. Exports, backups and restores keep it. A written pattern that nothing uses any more is
  removed. Shares and Community versions from before are unchanged and carry no written pattern. Database version 20.
- Sending the same request again, for example after a lost answer, gives the answer it got the first time, also after the pattern was
  edited, and without checking the written pattern again. A received written pattern is checked field by field before anything is made
  from it, and must be approvable. The format is described in `docs/EXPORT_FORMAT.md` and `docs/BACKUP_FORMAT.md`.
- `scripts/smoke_compose.py --suite transfer`, which can begin on an older image.

### Reviewed charts of your own patterns

- Projects can read the approved charts of their pinned version, with saved size, row, cell and repeat turns, source comparison,
  working steps and bookmarks. Moving through a chart never changes counters or timers. Kept projects include the exact chart and
  source files; older saved copies ask for a download when those are missing. Existing offline work survives the device upgrade.

- Review the printed row numbers and source-linked stitch counts, and keep repeat directions, bounds and per-size counts visible in
  History. Zero repeats and unknown counts stay distinct. Stitch arithmetic shown for a grid row describes one pass over its cells.

- **Read a chart** on a pattern of your own: choose a saved version, one of its PDFs or pictures, a page and a rectangle around a chart,
  and optionally its legend. It is read here without any model: colourwork drawn in a PDF, symbols in a PDF's text, and pictures with
  ruled, evenly spaced lines. Curves, several grids, unruled pictures and cells with several colours or symbols are not read.
- The draft is reviewed beside the source. Nothing is assumed: you confirm the grid, flat or round, the craft and terms (never converted),
  each row's side and direction, and what every colour or symbol means with the legend's words, typed ones marked. Cells are corrected
  with a reason, near colours told apart or taken as one, and repeats given with their axis, times per size or unknown, and nesting.
  Stitch counts are worked out only where the legend gives stitches, and compared only where the pattern states one.
- Approval makes a new version of the pattern with the chart, bound to the exact draft and file you compared. Projects stay where they
  are. Later approvals keep the charts; editing the files makes a version without them. **History** shows the charts of a version, and
  pattern exports carry them as `charts/chart-N.stitch-chart.json`. Charts are not passed on with shares, copies or Community.
- Drafts are yours alone, kept 30 days after their last change, and can be cancelled, read again from another region, or deleted.
  Sending the same request again gives the same answer. Exports, backups and restores keep charts. Database version 21.
- `scripts/smoke_compose.py --suite charts`, which can begin on an older image.

### Remixes and offering your own patterns to Community

- **Remix** makes your own private pattern from a Community pattern, a pattern shared with you, or your own copy of either, where its terms
  allow it. Everything it came from is credited, with each step's terms in full, in the app and in every export, and the source never changes.
  The six starters allow remixes and publishing them, exactly as they came with the app; a changed version of a starter does not.
- **Sharing** has a new right, **Publish remixes on Community**, with the credit to show there. Its preview also shows the title, designer and
  source that Community may show with a published remix, and nothing else of the shared pattern goes public. What you state about your
  permission stays private; if you state one, you also say which of its conditions must go with a published remix, and Community shows
  exactly those with every later remix. A source address that works only
  inside your own network cannot be shown, so that right is refused for it. Shares and copies from before never have it: **Pass it on** still
  means passing on privately.
- **Offer to Community** sends exactly what you see in its preview, after you confirm it, to the administrators. They approve it as it is,
  ask for changes with a note, or reject it. Nothing is published before that, and approval does not mark it as tested. An update to your
  Community pattern is approved only if the pattern is still as you saw it when you sent it: once you withdraw it, only something you send
  afterwards offers it again.
- **My submissions** under Community shows what you sent, what reviewers said, and lets you send again, withdraw, forget or download it. Only you
  and administrators see it. What was not published is forgotten 90 days after it closed, or at once if you ask. You can withdraw your own
  Community pattern at any time; copies people made stay theirs.
- Community patterns can now be a PDF or pictures as well as text, for members and, where guests may look, for guests.
- `scripts/smoke_compose.py --suite publishing`.

### Guests and new members

- **Settings → Guests and registration**, for administrators: new members by invitation only (as before, and at first), after approval, or open to
  everybody with a confirmed address. Whoever joins is an ordinary member. Existing accounts stay as they are.
- Invitations: a link that is shown once, works once, ends by itself and can be withdrawn. The app does not send it.
- Requests for an account wait under **User Management**. Until somebody says yes they open nothing.
- Guests can look at the published Community patterns if two settings allow it. Both are off at first, and guests never see anything else.
- `GET /api/access`, `/api/public/community` and `/api/public/community/entries/...` answer without signing in, with only what these pages need.
- Restoring a backup ends its open invitations. Requests keep waiting. Database version 9.
- `scripts/smoke_compose.py --suite admission`.

### Added

- **A version.** The app is now 0.1.0-dev.1, a development version; the number 1.0.0 that some files had before meant nothing. **Settings → About** shows
  the version and source of the open window and of the server, and whether both are the same build. The window's is there offline, too.
- `GET /api/version` says the same without signing in, with a number for what other programs can rely on. `/api/health` is unchanged.
- Images say their version and the commit they were built from, or that there is none: a build from changed files never names a commit.
- A workflow that gives a tested image the name of its version without building it again, only when a person starts it, and never gives a name
  twice ([how](docs/RELEASING.md)). Nothing was released with it yet. `scripts/test_release.py` tests it with a pretend GitHub.
- `scripts/smoke_compose.py --suite version`, which can update to a second image.
- **Progress** in every project, seen only by its owner: parts to tick off, working time with a timer, reminders inside the app, and
  photos. Parts, reminders and times also work without a connection; photos can be kept on a device by choice.
- The timer asks how much was work when the app was closed, the clock was changed or it ran for more than 12 hours. Overlapping
  times of a project count once, and a corrected time keeps what it said before.
- Backups contain the new records and photos, and the export of a project has them, too.
- `scripts/smoke_compose.py --suite progress`.
- [A walkthrough](docs/OWNER_WALKTHROUGH.md) to try everything once, and [what is ready and what is not](docs/RELEASE_READINESS.md).
- **Community patterns**: six crochet patterns to start with, written for Stitch Studio in English with US terms. Read one in full
  and choose **Add to my library** for a copy of your own. Nobody has made them by hand from these texts yet, and the app says so.
- Administrators write, offer, change and archive Community patterns. Every change is a new version, and copies never change.
- Exports of such a copy name its source and contain its terms.
- `scripts/smoke_compose.py --suite community`.
- Windows and menus work with the keyboard alone: it starts inside, stays inside, Escape closes, and it returns to the
  button that opened them. A link at the start of every page skips the menu.
- Closing a form in which something was typed asks **Keep editing** or **Discard**, also after a tap beside it.
- `scripts/smoke_compose.py --suite access` measures contrast, sizes, names and translations on every page.
- Images from GitHub at `ghcr.io/mscrnt/stitch-studio`, each tested before it is published, with a release that has its digest, its list of
  contents and the sources that belong to it. `scripts/unraid_template.py` makes an Unraid template for one exact image and a free port.
- The sources that go with an image are complete: also those that its recipes are built with, and those whose licenses do not ask for it.
  The check fails when a file, patch, script or build input is missing. `scripts/test_publication.py` tests that with invented packages.
- An Unraid template, a guide to install, update, go back and put an `https` address in front
  ([docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)), and settings for the time zone, the image name and the size of `/tmp`.
- The image lists everything inside it with versions, licenses and sources, in `/licenses`, with the notices of the
  Alpine packages and Rust libraries. `scripts/third_party.py` collects them, and the sources that go with the image.
- `scripts/check_package.py` tests starting, stopping, updating, moving and the proxy rules of the image.
- Accounts: administrators add people, change roles, turn accounts off and on, and help after a lost
  password or phone, without any mail server. A temporary password is shown once, works for 24 hours
  and opens only the page to choose an own one. Nobody can lock out the last administrator.
- `reset-password` on the server can also turn off two-factor sign-in (`--reset-two-factor`), turn an account
  on (`--enable`) and read the password from standard input.
- Backups of everything, by hand, every day or every week, checked after they are made, with a
  preview, a download and a time to keep them.
- `check-backup` and `restore-backup` on the server. A backup is restored only into empty storage, and
  the old installation stays as it was.
- Browsers notice that a library was restored, whatever its version numbers are: their copies are fetched
  again, waiting counts are added once, and notes that differ are asked about instead of overwritten.
- Text and Markdown patterns, from files or pasted, next to PDFs and pictures.
- Import from a web address: one public page or a direct file, with a preview to correct
  before it is saved. Nothing is signed in to or worked around.
- Every file is kept exactly as it arrived, with its hash. Edits change a copy.
- Waiting imports are private, survive a restart and leave nothing behind when you give up.
  Files that are already in the library are pointed out.
- Search in the whole text of patterns, details such as designer, gauge and hook size, and
  favorites of your own.
- A pattern's history. Text patterns open in projects, keep the version they were started with
  and work offline.
- Export of a pattern or of your own project: original files, text, Markdown, PDF, JSON, or a ZIP
  with a list of contents and hashes.
- Scan EAN and UPC barcodes with the camera, a photo or by typing the number. The app
  looks in the stash first, and scanning never changes the stock. Pictures are read on the device.
- Links to shop pages. On request the app reads a page and suggests the details and a picture;
  you review them before saving. The shop's price is kept apart from what you paid.
- Pictures in the stash.
- A stash for yarn lots, hooks, tools and supplies, with exact amounts, units, dye
  lots, places, prices with currency, and a history in which every change can be undone.
- Materials per project: hold yarn without using it, record use, give back leftovers, and
  compare what the pattern needs with what is there.
- A shopping list. Only a recorded receipt changes the stash.
- Suggestions for similar yarn, with the reasons and the missing label data.
- Calculators for size from a swatch, another gauge, even increases and decreases, yarn
  needed and hook sizes.
- CSV downloads of the stash, a project's materials and the shopping list.
- Offline use: keep chosen projects on a device, start the app and work without a
  connection, and send the changes later without counting anything twice.
- The app can be installed from browsers that support it, and updates only when you agree.
- The save status tells apart what is on the server, only on this device, or not stored.
- Signing out asks before it discards unsent changes, removes your own data from the
  browser in every window, and tells you if the browser could not do that yet.
- Projects: several independent ones from the same pattern, each with its own
  counters, notes, status and place in the pattern. New Projects page and workbench,
  and Home continues the project you worked on last.
- Each project keeps a hashed copy of the pattern as it was when the project started.
- Counter changes are recorded once each, with undo and redo, even when a request
  is repeated. Conflicting notes or places are shown instead of overwritten.
- Recorded database upgrades with a recovery copy in `/data/backups`. A start that
  fails leaves the database exactly as it was.
- Type checking for new frontend code.
- Foundation imported from Knitting Library (MIT) at commit
  `86eb5ee58ceaee98a5e48274c916bf1bead776bb`, with a verifiable import manifest.
- Stitch Studio name, ivory, sage and rose theme, and English crochet wording.
- Container health check that tests the database.
- Tests that every API route outside a short public list requires signing in, and
  tests for privacy defaults and recovery after a restart, plus an end-to-end
  browser test of the container.

### Changed

- An account that still has patterns, yarn or stock of its own cannot be deleted, only turned off.
- **Projects are private from administrators too.** They no longer see, finish, edit or delete the projects of other people,
  also not through the older addresses (`/api/recipes/…/sessions`, `/api/admin/…`), which answer as if the project did not exist.
  Clearing projects clears only one's own. Accounts, recovery and backups are still theirs to manage.
- Statistics show your own projects by their real status. The ranking of people is
  gone, and imports that nobody confirmed yet are not counted.
- A pattern with projects says how many there are before anything is deleted.
- Deleting patterns or projects and changing several patterns at once is recorded in the log, without private contents.
- All eight palettes have readable text in light and dark. On a phone everything that can be touched is at least 44 pixels large,
  and German and Hungarian fit on 320 pixels.
- One name for each thing: **Stash** instead of Inventory, **Open projects** for everything not ended. Wrong machine translations and
  knitting terms in five languages were corrected. The check of the translations compares the texts again; it had compared only their headers.
- The app opens on the page that was used last, also when the message about the page before it arrived late.
- The app asks its own questions in the chosen language instead of through the browser's windows.
- Going back to an older version uses a full backup in a new volume, or the installation that was kept. The old advice to
  put a saved database in place of a newer one is gone: it separated records from files.
- The container always runs one server process, refuses a data folder that another one is using or that cannot be locked, and ends within 8 seconds.
  It counts as healthy only while files can be stored.
- Pictures and files of patterns are marked as private, so that a shared cache in front of the app does not keep them.
- The image is half as large and no longer contains build tools in hidden layers. It does not claim to be MIT as a whole.
- Every new password needs at least 12 characters and at most 72 bytes. Existing ones keep working.
- A changed or reset password ends all other sign-ins of that person, also those waiting for a code.
- An account with projects, notes or stock history is turned off instead of deleted.
- Requests have a size limit, and large ones are refused before they are read when nobody is signed in.
- Pictures that a shop's page suggested and that nobody saved are removed after a day.
- Files are checked completely before they appear anywhere, and broken, protected or too large
  ones are named with the reason.
- Saving a text that somebody else changed meanwhile asks instead of overwriting.
- Labelling several patterns at once changes all of them or none, and names those that are gone.
- The app has its own Export on patterns and projects.
- Taking more from the stash than there is, or than is free, is refused. It used to stop at
  zero while the history recorded the full amount.
- Finishing or deleting a project releases the material it holds.
- Yarn, colours and stash entries that are in use or have a history cannot be deleted.
- Statistics add amounts per unit and prices per currency, instead of mixing them.
- Missing app files answer "not found" instead of the app's page, and personal data
  is marked so that browsers do not cache it.
- Starting a project no longer deducts stock or asks for yarn. Requests to the old
  start address that include stock are refused.
- Counts and notes that were kept per pattern move to the matching project.
- A pattern cannot be deleted while it has projects.
- Home shows your own projects.
- The container runs as a non-root user with a read-only file system. The server
  is the main process, so it shuts down cleanly and promptly.
- Logs are stored under `/data/logs`.
- AI features need the `STITCH_AI_ENABLED` switch and are otherwise not served.

### Removed

- Automatic checks for upstream releases on GitHub, and their notices.
- The library-wide ZIP export in Settings. It lacked most records and could not be restored. Use a backup, or
  the export of a pattern or project.
- Mails with a new password. The sign-in page now says whom to ask.

### Fixed

- A pattern page says when the sign-in has ended or the connection is lost, also in full screen and in every window over
  it, and the same person signs in again on top of it. Before, it said nothing, and saving failed without a way back.
- A question such as "Delete this yarn?" disappears when somebody signs out or in, also in another window, or when the
  library is restored. Before, it stayed, and a Yes was carried out for whoever was signed in by then.
- Places, counters and drawings that were still to be saved are no longer saved into the account of the next person,
  or into a library that was restored in the meantime.
- The same holds when the sign-in ended and the same person signs in again on top of the page: what was asked or under
  way before that is not carried out. What was typed, counted or drawn stays, and is saved then.
- Drawings on a pattern page are no longer replaced by an empty page when they could not be loaded.
- Windows notice within seconds that the sign-in ended or the library was restored, also on the older pages.
- A project that is opened while its earlier changes are still being sent no longer ends in "Something went wrong".
- The app reopens the page you used last, also when an earlier message about it was slow.
- Creating a new tag for several selected patterns no longer clears the selection.
- The original of a picture from an older library is saved before the picture can be deleted.
- The old yarn import from a link works again and shows its picture. The server now connects only
  to the address it has checked, and a deliberately broken page can no longer stop it.
- The calculator for even decreases gave instructions that did not add up.
- PDFs that use Helvetica, Times or Courier without embedding them no longer show
  blank pages, and arrows, stars and check marks from Symbol and ZapfDingbats are drawn.
- Session tokens in old-style file links no longer reach the access log or the
  in-app log viewer, including when the parameter name is URL-encoded.
- The closed tools panel no longer casts a shadow or takes keyboard focus.

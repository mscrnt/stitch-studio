# Walkthrough

For the current native-import development flow, add an invented English written
pattern through **Add pattern**. After saving, open it and look for the native
draft rather than opening the original file viewer. If asked, choose knitting or
crochet and the source's stitch terminology. Review the draft beside its source;
unresolved instructions must stay visible and prevent approval. An understood
draft can be approved explicitly and then read as a **Native pattern**. Check
**Original source** for comparison, and start a project from the native result:
it must use that exact reviewed version and must not count anything merely by
opening it. Older source-only patterns stay usable. Complex community PDFs and
scans are still import-coverage work, so this is not the final import acceptance.

Try what Stitch Studio can do now, once from beginning to end. Part 1 is everyday use and takes
about 40 minutes. Part 2 is for whoever runs the server. Use an empty installation and invented names. The
only patterns you need come with the app.

Words in **bold** are on the screen. If something does not happen as described, write down the step, the device
and the browser. What has been tested so far, and on what, is in [RELEASE_READINESS.md](RELEASE_READINESS.md).

**This is not the final version.** The large current row, bookmarks, full screen in a
project and some other things [are still being built](RELEASE_READINESS.md#still-to-be-built-before-the-release). They are missing on purpose here,
and this page will grow with them. The final yes to the release comes after that.

## Before you begin

Start an empty copy that only this computer can reach. `stitch-studio:st009a-rc1` is the image to try; build or load it
first ([DEPLOYMENT.md](DEPLOYMENT.md#1-get-the-image)).

```sh
docker run -d --name stitch-preview \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -p 127.0.0.1:18110:8080 -v stitch-preview-data:/data stitch-studio:st009a-rc1
```

Open <http://localhost:18110>. Its data is in a volume of its own, so it touches no other installation.
`localhost` counts as a secure address, so the camera and offline use work there too. A phone needs `https`
([DEPLOYMENT.md](DEPLOYMENT.md#4-an-https-address)).

When you are done, this deletes the copy and everything in it:

```sh
docker rm -f stitch-preview && docker volume rm stitch-preview-data
```

## Part 1: everyday use

### 1. Two people

| Do | What you should see |
|---|---|
| Open the address. Under **Create the first administrator**, invent a name and a password of at least 12 characters | **Home**, signed in. There is no default login |
| **Settings → User Management → Add User**, for example `robin`, as a member | A **Temporary password**, shown only now |
| Open a private window, which is a second browser here. Sign in as `robin` with that password | **Choose a new password**, and nothing else until it is done |

Use the private window for `robin` from here on, and the first window for yourself.

### 2. A pattern to begin with

| Do | What you should see |
|---|---|
| **Community** in the menu, then open the mug rug | The whole pattern, its terms and **Not physically tested**: nobody has made it from this text yet |
| **Add to my library**, then **Open my copy** | The pattern, in your library |
| **Text actions** (the three dots) **→ Edit**. Change a line, then **Save Changes** | Your text. The one in Community is unchanged |
| As `robin`: **Patterns** | Your copy is not there |
| **Start project**, give it a name, then **Start project** | The project with its own counters. It keeps the pattern as it is now |

### 3. Count, write and come back

| Do | What you should see |
|---|---|
| Count some rounds, then undo one | The number at once, and **All saved on the server** shortly after |
| Write something under **Notes**. Go to a place in the pattern that you will recognise, then reload the page | The counts, the note and the same place |
| **Keep offline** | **Available offline** |
| Turn off the network, or stop the app with `docker stop stitch-preview`. Reload, then count three more | A notice that there is no connection. The project still opens, and the counts are **Saved on this device, not sent yet**. A phone says **On this device only** |
| Turn it on again: `docker start stitch-preview` | The notice goes away, and exactly three rounds were added |
| As `robin`: **Projects** | Your project is not there. An administrator does not see other people's projects either |

### 4. How far it is

Open your project. On a phone, choose **Progress**. On a computer, scroll down beside the pattern.

| Do | What you should see |
|---|---|
| **Add a part**, for example `Front` and then `Border`, and **Close**. Tick `Front` | **Parts done: 1 of 2**, also on the project's card under **Projects** |
| **Start** under **Working time**. Open another page of the app, and come back | The time runs on, also at the top of the project |
| **Pause**, **Go on**, then **Stop** | The time is in the total and under **Recorded times** |
| **Recorded times → Add a time**. Give it an hour from yesterday, then **Save changes**. Add the same hour again | Both are listed, and the total grew by one hour |
| **Start** the timer, close the window, wait more than five minutes, and open the project again | **Your timer has a question**: how much of it was work? Nothing is counted before you answer |
| **Add a reminder** with a time that has just passed | **due now**, also on **Home** and **Projects**. No sound and no message |
| **Add a photo → Choose a photo**, with any picture, then **Save the photo** | The photo. `robin` has no way to see it, and neither has an administrator |
| **Keep them on this device**. Then stop the app as before, reload, and open the photo. Tick `Border` | The photo opens, and `Border` is **Not sent yet**. Start the app again, and it is saved |

### 5. Your own patterns in, and out again

| Do | What you should see |
|---|---|
| **Add something → Import pattern → Paste text**. Paste two lines, then **Look at it first** | A preview where you can correct the name and details. `robin` does not see it yet |
| **Save & next**. Do the same under **Files → Select files** with a PDF of your own, and **Start import** | Both are in **Patterns**. As `robin`, they are not |
| On the PDF's page: **Export → Original PDF, exactly as it arrived** | The same file that you added |

A web address can be read too, if its page is public. Pages behind a login or payment are refused.

### 6. The stash

| Do | What you should see |
|---|---|
| **Stash → Add to stash**: an invented yarn with a dye lot, two skeins, and the barcode `2012345678903` | One entry. `robin`'s stash stays empty |
| In your project, under **Materials**: **Hold material**, one skein | The stash says one held and one available |
| **Stash → Shopping list → Add an entry**, with a quantity. Then **Received**: choose your yarn, say how much came, and **Add to the stash** | Only now does the stash grow |
| **Stash → Scan barcode → Or type the number**, with the number above | Your yarn is found. Scanning alone never changes the stock |
| **Scan barcode → Use the camera**, with the barcode of something in the house | The number is read, and the camera goes off. A number the app has not seen says nothing about the product, so you fill that in |

### 7. When a sign-in ends

| Do | What you should see |
|---|---|
| As `robin`: import a short text under **Paste text** and open it, then **Edit pattern**, and type a note without saving it | |
| As administrator: **User Management → Manage** at `robin`, then **Reset password** | A new **Temporary password** |
| Back at `robin`'s window, after a few seconds | **Your sign-in has ended**, with the note still there |
| **Sign in again**, choose a new password, then **Save Changes** | The same window and note, now saved. Had somebody else signed in, nothing of `robin`'s would be there |

## Part 2: running it

| What | Do | What you should see |
|---|---|---|
| Make a backup | **Settings → Backups → Back up now**, then **Download** | A ZIP file. It holds everybody's notes and is not encrypted, so keep it private |
| Look inside | **Check a backup file**, with that ZIP | **This backup is complete and can be restored** |
| Nobody can sign in | `docker exec -it stitch-preview python -m app.cli reset-password NAME` | It asks for a new password, which works at once |

### Rehearse a restore

A backup that was never restored is only a hope. This restores it into a second, empty volume and leaves the first one alone.
Run it in the folder with the downloaded file, renamed to `backup.zip`. On Windows use PowerShell, write `${PWD}`
instead of `$PWD`, put each command on one line, and leave out `chown` and `chmod`.

```sh
sudo chown 99:100 backup.zip && sudo chmod 600 backup.zip
docker run --rm --network none --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777 --cap-drop ALL \
  -v stitch-rehearsal-data:/data -v "$PWD/backup.zip:/backup.zip:ro" \
  --entrypoint python stitch-studio:st009a-rc1 -m app.cli restore-backup /backup.zip
docker run -d --name stitch-rehearsal \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -p 127.0.0.1:18111:8080 -v stitch-rehearsal-data:/data stitch-studio:st009a-rc1
```

Open <http://localhost:18111> in a private window and sign in. The patterns, projects, counts, notes, parts, times, photos and stock are there, also the
private ones, each for its own person. Then delete the rehearsal and the file:

```sh
docker rm -f stitch-rehearsal && docker volume rm stitch-rehearsal-data
rm backup.zip
```

### 8. While you crochet

Open your project with a PDF. On a phone, choose **Working steps** for the list, and **Pattern** for the rest.

| Do | What you should see |
|---|---|
| Scroll to a page, then **Add a step**: a short name, what to do, and **Where I am reading now**. **Save**. Add a second one with **No place in the pattern** | Both are listed as **Your working step**, and the first says its page. Nothing was read from the pattern for them |
| Choose the first step, then **Next step** and **Previous step** | The step in large letters, its page highlighted and shown. No counter changes |
| **Larger step text** twice, then reload the page | The same step, page and size |
| On another page: **Bookmark this place**, give it a name. Scroll away, then choose the bookmark | Back on that page |
| In a project whose pattern is text: select a few words, then **Add a step** with **Where I am reading now** | It says **Paragraph** with the number and your words. Choosing the step later highlights that paragraph, also after a reload and without a connection once the project is kept |
| **Stitch abbreviations**, and look for `dc` | The US and the UK meaning side by side, with a warning that the same letters mean different stitches. Nothing in your pattern is changed |
| **Keys: off** to turn them on, then press Space, the up arrow and the down arrow | The chosen counter goes up twice and down once. Typing in a note or in a dialog counts nothing |
| **Focus view**, then Escape | The pattern, the step and the counter fill the screen, then everything is back, with the focus where it was |
| **Keep screen on** | **Screen stays on**, or a clear word that this browser cannot or will not. Leaving the project gives it back |
| **Home** | Your projects, **Continue project**, and **Your shopping list** with what is still to buy. Without a connection it says the list needs one, and your kept projects are still there |
| **Settings → Menu and reading**: untick two sections, **Save**, then **Restore defaults** | They leave the menu and come back. Home, Settings, signing out and the project you are in always stay. `robin`'s menu does not change |
| On the phone: **Menu → Settings → Appearance**, untick Projects, Patterns and Stash, **Save** | The bar at the bottom shows Home, Tools and Menu. Opening a project from Home brings **Projects** back while you are in it. **Restore defaults** puts everything back |

### 9. A product catalog for everybody

Use the yarn with the barcode `2012345678903` from step 6. Numbers that begin with 20 to 29 are never on a real product.

| Do | What you should see |
|---|---|
| As `robin`: **Stash → Scan barcode → Or type the number**, `2012345678903` | Nothing in `robin`'s stash, and **The shared catalog has no description of this product yet**. Your yarn is not shown |
| As yourself, the same number | Your yarn first. Below it, the same sentence and **Suggest this product for everyone** |
| **Suggest this product for everyone → Copy details from my lot** | Name, brand, colour and the label's weight and length. No amount, dye lot, price, note, photo or place. A note says that reviewing administrators can read exactly this. **Send for review** works only after you tick the box |
| Send it. As `robin`, scan the number again | You see **Your suggestion is waiting for review**. `robin` still sees nothing of it |
| **Settings → Product catalog → Review**, open it, **Approve and publish** | It is approved. The list names no author |
| As `robin`, scan the number again, then **Add with these details** | A new lot form with the details filled in and marked **From the catalog. Please check.** Save it with an amount: it is `robin`'s own lot. Your yarn did not change |
| As `robin`: **Suggest a correction**, change the colour, send. As yourself: open it, write a note, **Reject** | `robin`'s **My product suggestions** shows **Declined** and your note. **Delete now** removes its details |
| **Settings → Product catalog → Import**: a small invented CSV file with a `Barcode` and a `Name` column. Choose the columns, then **Preview** | Each row is new, the same, different, a duplicate or a problem. Nothing is published yet. **Details** on a row shows each fact as the catalog would keep it, in its units, beside the approved one. A long file is shown 200 rows at a time. Change a column or a unit, and **Confirm and publish** waits for a new preview. It adds the new ones; a product that is in the catalog changes only if you tick its row |

### 10. The text of your own pattern

Use a PDF pattern of your own, ideally one with two columns, and a text or Markdown pattern.

| Do | What you should see |
|---|---|
| Open the PDF pattern, **Extract source text** | Its saved versions with their files, and which one matches the pattern now. If none does, **Save the pattern as it is now** |
| Choose its PDF, **Extract** | **Waiting**, **Reading** with the page it is at, then **Done** or **Partly done**, with how many pages have an uncertain order or need OCR |
| **Open** | A picture of page 1 beside its text, marked **Extracted source text**. Two columns are read left, then right. Select some text and copy it |
| **Order of the PDF tool**, then each page with the page list | The text in the tool's order. A page with a table or three columns says that its order is uncertain; a scanned page says that it needs OCR, which is not available here yet |
| **Download text** and **Download JSON** | Two files named after the pattern and the version. The text says on top that it is not a checked pattern |
| Start another one and **Cancel extraction** at once, then **Extract again** | **Cancelled**, then a new extraction of the same version and file |
| As `robin`, open the address of your extraction, or look for it anywhere | Nothing: it is yours alone. The same as an administrator |
| Open the text pattern and extract it | Its text exactly as it is, blank lines, accents and emoji included |

### 11. A written draft of your own pattern

Use the text pattern from the last part, ideally a knitting pattern with several sizes and a stitch count after a row.

| Do | What you should see |
|---|---|
| On its finished extraction, **Make a written draft**, choose **Knitting** or **Crochet**, **Read into a draft** | **Waiting**, **Reading**, then **Draft** with its version and how many problems are left to resolve |
| **Review** | The source beside **What was read**, marked **Draft: not approved**. Each row with what the pattern says and what was counted |
| Choose a problem in the list | Its place is marked in the source and its row is selected. With several sizes, choose each one under **Size**: a count that is wrong for one size shows there only |
| Correct a statement with **Note about this change**, and keep a passage that was not read with **Keep as written text** and a note, then **Save my edits** | A new version. Your decisions are listed with their reasons; the original text stays in the source |
| In a new English PDF draft with a text layer, **Read a source legend**, choose its legend area and instruction pages, then **Preview readings** | Original and suggested wording beside the selected source area. Works with AI disabled and without setting up a connection |
| Choose the readings you checked, then **Use chosen readings** | Only your choices are saved; the original stays exact and the draft is still unapproved. Compatible earlier corrections remain |
| With optional source-image AI help, compare an **Interpreted instructions** suggestion for a custom technique | Original and proposed wording, with a clear note that the interpreted parts' stitch counts are unchecked. Choose it only after checking the complete source definition |
| Save in a second window before the first | The first says that the draft was saved somewhere else and offers to load it with or without your decisions |
| **Use this pattern…**, then **Save this version** | A new version of the pattern. The pattern as it is today and your projects did not change |
| **Download written pattern**, then **Start a project from it** | A `.stitch-native.json` file, and a new project of that version |
| As `robin` or an administrator, look for the draft or its address | Nothing: it is yours alone |

### 12. Reading the written pattern in a project

Use the project you started from the approved version in the last part.

| Do | What you should see |
|---|---|
| **Read the written pattern** | One step, as written, with **Conversion reviewed · not tested by making it** and the pattern's terms. What the pattern says and what was counted for the size |
| **Next row** several times, through a range and a **rep rows** line | Each row in turn, with the row it works again. The counter does not change |
| On a row with a repeat, **Follow its turns**, then the next turn | **Turn 2 of …**. Nothing is counted |
| Choose another **Size** where your place has fewer rows | A question: the last row there is, the start of the step, or stay |
| **Compare with the source** | The words the step was read from, marked |
| Select a few words of the step, then add a step or bookmark | It names the row and your words. Choosing it later brings you back to that place |
| Open the project in a second window, move there, come back to the first | The first follows, or asks which place to keep |
| **Keep on this device**, go offline, move a few rows, come back online | A copy kept by the earlier version says it is incomplete until **Download again**. The place is saved once, and the project still reads offline |
| **History** of the pattern, then **Read the written pattern** on that version | The same reader, with no place kept |

### 13. Passing a written pattern on

Use the pattern with the approved written pattern from part 11, and `robin`.

| Do | What you should see |
|---|---|
| **Share** on the pattern, to `robin`, with copying allowed | Under **Written pattern**, **Don't include a written pattern** is chosen. Nothing goes along until you choose it |
| Choose **Include the written pattern you approved** | What goes along, and that all of the source text goes too. An empty box for each correction: only what you write there goes along |
| Write a few words for one correction, then look at the preview and **Read the written pattern** | The steps as approved, **Reviewed before it was passed on**, and your words as **Explained by the sender**. Never your reasons or notes |
| As `robin`, open the share, read it, and add the copy | The same, and **Your copy has the written pattern as a version of its own** |
| As `robin`, **History** of the copy | A version marked **written pattern passed on to you**. Start a project from it: it reads like part 12 |
| Edit your pattern's text, then **Share** again | The approved written pattern is no longer offered: it belongs to the version it was approved on. Sharing without it still works |
| **Offer to Community** with the written pattern, and approve it as an administrator | The curator and, later, members read exactly what was sent. Guests only where both guest settings are on |
| Download the export of `robin`'s version | `native/pattern.stitch-native-transfer.json` in the ZIP, as described in [EXPORT_FORMAT.md](EXPORT_FORMAT.md#passed-on-written-patterns) |

### 14. A chart of your own pattern

Use a PDF pattern of your own with a colourwork or symbol chart, ideally with its legend on the same page.

| Do | What you should see |
|---|---|
| Open the pattern, **Read a chart**, then **Read a new chart** | Its versions with how many charts each has, its PDFs and pictures, and a picture of page 1 |
| Choose the page, drag a rectangle around the chart with its row numbers, then **Its legend (optional)** and one around the legend, **Read this region** | **Waiting**, **Reading**, then **Ready to review**, or why it could not be read (for example no ruled grid in a picture) |
| **Review** | The source beside **What was read**, marked **Draft: not approved**, and the problems to resolve. Nothing is assumed: not the grid, the craft, the terms, the rows or what a colour means |
| **These … cells are the chart's grid**, then under **The chart**: flat or round, the craft and terms as the pattern says | Those problems go. Terms are never converted |
| Under **Legend**, say what each colour or symbol means and choose the legend's words for it; tell near colours apart or take them as one | Each binding names its words. For a picture without text you type them, and they are marked **typed** |
| **Confirm every row this way**, then choose a cell with the mouse or the arrow keys and correct it with a reason | The rows written out in the order they are worked. The corrected cell is marked, and the reason kept |
| Add a repeat, then **Save** | A new draft version. A repeat that crosses another is refused |
| **Approve…**, tick that you compared every row with the source, **Approve** | A new version of the pattern. The pattern as it is today and your projects did not change |
| **History**, then **Charts** on that version, **Show** and **Download chart** | The chart with its legend, rows written out and the source, and a `.stitch-chart.json` file. Nothing is counted |
| As `robin` or an administrator, look for the draft or its address | Nothing: it is yours alone |

Installing on Unraid, the `https` address, updates and the way back are in [DEPLOYMENT.md](DEPLOYMENT.md).

### 15. Passing native charts on

In a pattern's Share dialog, choose a chart deliberately, preview its native grid
and reading controls, and confirm that its original source file should go too.
Private conversion notes stay with you. An explanation you add for a corrected
cell is meant for the person receiving it. Check the source itself for anything
personal before sending.

As the recipient, read the chart, then add a permitted copy to your patterns.
When starting a project, choose the saved version marked with its chart count.
The chart and its source should stay usable when the share ends, including after
keeping that project offline. A later edit by the sender should change neither.
You can also choose charts in a Community submission: check the review snapshot,
then the published chart and a new adoption. Nothing should become shared just
because a conversion was approved.

### 16. A supporting diagram beside native steps

In native review of a PDF, open the page with a garment outline or assembly
sketch and choose **Add a diagram**. Drag around the drawing or adjust the four
percentage boundaries. Keep its labels and key in the crop. Add a caption,
your private review note, and confirm that this is a supporting diagram rather
than a stitch chart. Keep the diagram, check the page's other graphics, and
choose the retained-schematic page decision when appropriate. Save the review.
Unread instructions and reading-order questions should still need attention.

After approval, start a project on that native version and open **Diagrams**.
The drawing should fit on your phone; enlarge it to read its small labels and
pan within the image. Moving around it must not advance steps or counters.
Keep the project offline and reopen it. If you deliberately share this version,
check that the caption and exact image travel and the private note does not.
Use chart review for supported stitch charts; this choice does not turn symbols
or assembly drawings into calculated stitches.

### 17. Make the imported steps your own

Import some instructions, open their review and choose a passage. **Save as a
step** should keep the exact source words and open its step tools. Give it a name,
place the cursor between words and choose **Split and save**. Join the pieces
again. These actions save your review so far; approval remains separate.

On a phone or tablet, switch to **Original** and back. Your unfinished wording,
step name and cursor should still be there. A wording correction must be resolved
before changing its source boundaries. Approve when the whole pattern is ready. A project
started on that version should show your step name and exact wording, with no
claim of checked stitch arithmetic. Older projects should keep their own version.
None of this needs an AI connection.

## Only you can check these

Before the device checks, try the joined import path with AI off. A single
pattern should **Save and open** directly. In its draft, **Keep the remaining
wording** should keep the untouched passages as editable steps in one save,
without replacing your edits. Compare the original, save a version and start a
project from it. Pictures kept as references must remain available, and using
the steps must never add counter events.

Then try **Want a hand?** with an available connection. Nothing goes to AI until
you choose to send the displayed request. Close the help window while it works,
reload and return through **Your AI suggestions**. Try the suggestions together.
The working draft must stay editable and retain suggestions already chosen in
an earlier part. Your other draft and existing projects must remain unchanged.
OCR is a separate local choice for picture text and needs an installed language;
it must not silently send those pages to an AI provider.

Before physical checks, try an approved chart in a project started on that version.
Choose a size, move between cells/rows and repeat turns, and add a bookmark or your
own working step. Counts and timers should not change. Keep the project offline,
disconnect, move once and reload: the chart and place should return. Reconnect and
check that place on another browser. A size that cannot keep the current place
should ask before moving it. **The source** keeps the crop and exact original file
available for comparison. Existing projects stay on their original versions.

No program can do them, and nobody has done them yet:

- On the iPhone that will be used, at the `https` address: **Share → Add to Home Screen** in Safari. Then sign in, scan a real yarn label with the camera, keep a project offline,
  and count in airplane mode.
- The timer on that iPhone: start it, lock the phone for a while, and see whether the time or the question is right. And a photo taken with its camera.
- The same address from outside your home, and whether `auth.log` shows the visitor's address and not the proxy's.
- The installation on your Unraid server, a restart of the server, and a backup kept on another disk.
- Whether the starters work up as written. Only somebody who has made one can say so.
- Whether a chart read from a real pattern matches it, cell by cell, and whether its rows read the way you work them.
- Whether a written pattern that was passed on works up as written. **Reviewed** means somebody looked through the conversion, not that it was made.
- Whether it is pleasant to use while crocheting.
- Counting with a real Bluetooth page turner or presentation remote: which keys it sends, and that one press counts once. Only made-up key presses were tested.
- Keeping the screen on, on the phone or tablet that will be used: whether the browser allows it, and whether it is given back when the screen is locked.
  Only a pretend screen lock was tested. On an iPhone the focus view fills the page, because Safari does not offer full screen for pages there.

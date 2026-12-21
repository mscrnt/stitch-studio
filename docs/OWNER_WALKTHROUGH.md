# Try your Stitch Studio

Barcode and import follow-up: open Add something > Add yarn/thread and scan or
type a barcode near the top. Catalog details and its available photo fill the
form; check them and choose the amount you own before saving. Older CSV imports
that omitted `image_url` need a fresh preview and confirmation with that column.
The downloadable template includes it. Existing stock is never updated by a
catalog reimport.

New pattern imports use available AI help automatically. My Account > Import
assistance lets each person turn it off, choose a connection or disable OCR.
The import opens the editable draft beside the original when ready. Continue
without AI stops background help while keeping the draft. More import tools
holds optional reruns. Using a finished pattern is still the person's choice.

Use a fresh, private installation and a few invented accounts for this walk.
Bring a pattern you're allowed to use, or start with one from Community. Keep
[release readiness](RELEASE_READINESS.md) nearby for the current candidate and remaining checks.

The corrected local Docker image `stitch-studio:st130-import-barcode-rc4` is a development candidate.
It has no Git release tag and has not been published as 0.1.0. Final acceptance,
real-device checks and production deployment are still ahead.

## Before you begin

Build or load the candidate first. [Deployment](DEPLOYMENT.md) explains images,
storage and an HTTPS address. For a preview on this computer:

```sh
docker run -d --name stitch-preview \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -p 127.0.0.1:18110:8080 -v stitch-preview-data:/data stitch-studio:st128-owner-ux-rc7
```

Open <http://localhost:18110>. This preview has its own data volume. A phone or
tablet needs an HTTPS address for camera and offline features.

## Settle in

Create the first administrator, then explore Home and Settings. Choose a theme
and a comfortable reading size. Under **Server settings**, choose your timezone.
You can turn optional AI help on here whenever you'd like to try it. Enabling it
sends nothing to a provider.

Choose **Set up AI connections** from Server settings to configure assistance
even while it is off. **Server AI** holds the studio default and **Allow personal
AI connections**. When personal connections are allowed, members add hosted
providers under **My Account** and choose one while importing. Only operators
configure local endpoints; every member can use the approved studio default.

Under **Appearance**, choose where you'd like to land when
you sign in. Unsent work and direct links still take priority over that choice.

Create a member called `robin` under **User management** and sign in as Robin in
a private window. The temporary password should lead straight to choosing a new
password. Keep both windows open to check that each person's patterns, projects
and stash stay their own.

## Bring a pattern in

1. Choose **Add pattern**. Try a file, pasted instructions or a supported public
   web page. A pattern listing needs its actual instructions before it can be
   converted. Upload the file if the website needs an account or payment.
2. Check its name and details, then **Save and open**. A single import opens its
   pattern directly. A batch lets you continue through the remaining files.
3. PDFs and pictures open immediately in **Read the original**. Zoom in and pan
   to follow a line. The original pictures stay available.
4. Choose **Editable copy** to read or change the extracted text. Save a change
   without completing a native conversion. On a computer, **See the original**
   opens beside your copy; on a phone or iPad portrait it opens a separate panel.
   Return to your copy and check that unsaved words are still there.
5. If you want native steps, choose **Organise into steps**. Available AI help
   follows your account preferences. The optional guide groups details, supplies,
   instructions and a preview. Advanced tools are available under More.
6. Start a project from the version you want to use. Existing projects keep
   their previous version. You can continue reading the original at any time.

As-written steps keep their stitch arithmetic unchecked. Navigation should
never change a counter. Earlier projects keep the exact pattern version they
started with.

### Try a little help

The manual path works without an AI connection. If you'd like help, choose
**Want a hand?** during import.

For local OCR, the operator installs a supported language under the pattern
settings. Try a scanned page, compare the recognized text with its picture, and
continue into an editable draft. OCR stays on the server.

For AI help, set up a hosted connection under **Import assistance** or choose
one offered by the operator. Check the destination, selected source and spending
estimate before sending. Try the suggestions together, change anything you like,
and save a native version yourself. Close the help window while it works, reload,
then return through **Your AI suggestions**. Earlier choices should stay in the
same working draft. Some long patterns need another previewed request.

Local LLM connections are for operators. They can also offer a default hosted
connection and set spending limits. Check usage after a request; unknown charges
should remain clearly marked until an amount is recorded.

## Make something

Open a project and move through its native steps. Try another size, a repeat and
**Compare with the source**. If your place doesn't fit a size, the app should ask
where you'd like to go.

Count a few rows, undo one, add a note, then reload. Add your own working step
and a bookmark. They should bring you back to the same source place. Try the
timer, a reminder, a progress photo and a couple of project parts.

Choose **Keep offline**, disconnect and reload. Read, move and count a little.
Reconnect and check that your changes arrive once. In a second window, try
changing the same note or place so you can see how a conflict is handled.

On a phone, try Focus view, larger step text and Keep screen on. Try counting
keys while focus is on the counter, then type in a note. Typing should leave
the counter alone. Visit **Stitch abbreviations** for the labelled US and UK
meanings. Your pattern's own terminology should stay as written.

## Read a chart

Choose **Read a chart** on a pattern with a supported grid. Select its region
and legend. Compare the grid, colours or symbols, direction and row numbering
with the original. Save your edits, then **Use this chart** and **Save this
version**. Keep uncertain cells available for another look.

Start a project on that saved version. Move through cells, rows and repeat
turns; add a bookmark and try reopening offline. Check that the chart's source
and your place return, with counters unchanged. Assembly drawings can stay as
reference diagrams beside written steps.

## Fill your stash

Add an invented yarn, a dye lot and an amount. Hold some for a project, then
record using some. Compare on-hand, held and available amounts. Try a shopping
entry and receive it into the stash. Your stock should change only when you
choose an action that changes it.

Type a barcode, then try the camera on a real label during the device checks.
Scanning should leave stock alone. An approved catalog suggestion can fill a
new lot form for you to check. Suggest a product as Robin and review it as an
administrator. Private lot notes, prices and quantities should stay private.

For a catalog CSV, download the template from **Product catalog**, **Import**.
Keep barcodes as text so leading zeros stay. Known column names are matched for
you; check the mapping and measurement units before previewing. For a column
containing units such as `50 g` or `2 oz`, choose **Read the unit written in each
cell**. Look through the preview and choose replacements deliberately. Changing
the mapping should ask for another preview before publication. Unused columns
stay with the retained source CSV and are outside the public product facts.

## Try the pattern actions

Open **More actions** on a pattern. Every action should have a readable name.
Try **Offer to Community** with an invented pattern you made yourself. Check
that it opens the form and explains what is needed before a preview is available.

Create a project from another invented pattern, then choose **Delete pattern**.
Cancel first. Open it again and leave **Delete the projects too** unchecked to
keep the project and its saved version. Try the checked choice on another
disposable pattern and project. Read the warning before deleting their saved work.

## Share a little

Use each account's existing username. Share selected stock details or a
pattern with Robin, previewing what Robin will see. If copying is allowed, add
a copy, then end the share. Reading through the ended share should stop; the
permitted private copy should remain.

Choose native written instructions or charts explicitly when passing them on.
Check the source file and the explanations you'll send. Private conversion
notes should stay with you. Try a permitted remix or Community submission,
review its snapshot as an administrator, and look at the published result.

If you want to try Timeline, post as a new member with nothing to set up, then
add a preferred name and choose an audience in My Account. Check a follower request, a selected audience and a public post.
Turn the profile off, then back on. Try blocking and reporting with invented
content. Review a report, check its retained evidence, and lift or keep a hold
as appropriate. Guest access follows the server's chosen guest settings.

## Look after the studio

An administrator can manage these in Settings:

| Setting | Where to look |
|---|---|
| AI availability, server timezone, proxy and website addresses | Server settings |
| Personal and shared hosted AI, operator local models, defaults, spending and usage | Import assistance |
| Outgoing mail, sender, public address and test messages | Mail server |
| Local OCR language packs and pattern conversion | Patterns |
| Backup schedule, retention, download and checking | Backups |
| Invitations, registration and guest browsing | Guests and registration |

Saved choices take precedence over deployment defaults. Mail fields should stay
editable even when defaults came from environment variables. A different mail
destination should ask for its password again. Simply opening a settings screen
should send no email or provider request.

Make a managed backup, download it and check it. Rehearse a restore into a new,
empty volume using [the deployment guide](DEPLOYMENT.md). Keep the original
installation while you check the restored patterns, project pins, notes, counts,
photos, shares and stash. Everybody signs in again. Mail passwords and AI
connections need setting up again after restoration.

Docker ports, mounted folders, permissions and temporary storage remain host
settings. Check the actual proxy address and public HTTPS connection in your
home setup before opening the app to other people.

## Try it on the devices you use

These checks still need the owner and the real setup:

- Safari on the iPhone, including Add to Home Screen, airplane mode, reading and
  counting after a reload, and a photo from its camera.
- A phone and tablet beside real yarn: source panels, touch targets, small
  diagrams, contrast, keyboard access and comfortable reading.
- A real camera barcode, screen wake lock and Bluetooth counting remote. Check
  that one press counts once and typing counts nothing.
- Timer behaviour after locking the phone or closing the app.
- Unraid startup, restart, HTTPS/proxy handling and a backup stored elsewhere.
- Whether the imported wording and chart match the pattern you meant to use.
  Test-making is a separate hands-on check.

Keep a note of anything awkward, including wording that sounds stiff or steps
that take too much effort. The owner gives final acceptance before publication
or production deployment.

When you've finished with a disposable preview, remove its container and volume:

```sh
docker rm -f stitch-preview
docker volume rm stitch-preview-data
```

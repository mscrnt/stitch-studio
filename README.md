# Stitch Studio

A private, self-hosted crochet studio: keep your patterns, start projects and
count rounds. It runs as one container with one SQLite database, and needs no
cloud account, AI service or GPU.

**Status: in preparation, not complete.** Some [project and workbench features](docs/RELEASE_READINESS.md#still-to-be-built-before-the-release)
are still to be built. What exists was tested in containers, not yet on real phones or a server. The images that
GitHub builds are interim versions for trying it, not the finished release, which will be [0.1.0](docs/RELEASING.md). Each person has a
[library of their own](#people); images from before this was built do not have that. See [what is ready and what is not](docs/RELEASE_READINESS.md), the
[walkthrough](docs/OWNER_WALKTHROUGH.md) to try it, and the [limitations](#current-limitations).

## Run it

Requires Docker with Compose. The defaults need no configuration:

```sh
docker compose up -d --build --wait
```

Open <http://127.0.0.1:8080>. The first visit asks you to create the owner
account; there is no default login. The owner password needs
at least 12 characters.

To change the port, address, storage or time zone, copy `.env.example` to `.env` and edit
it. By default the app is reachable only from the same computer; set
`STITCH_BIND=0.0.0.0` to use it from a phone on your home network. Offline use on
a phone, and scanning with its camera, also need [https](#use-without-a-connection).

For Unraid, the images that GitHub builds, updates and an `https` address, see
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

| Task | Command |
|---|---|
| Follow the logs | `docker compose logs -f` |
| Stop, keeping all data | `docker compose down` |
| Reset the password of the only administrator | `docker compose exec app python -m app.cli reset-password <username>` ([more](#a-forgotten-password)) |
| Make or restore a backup | See [Backups](#backups) |

`docker compose down -v` deletes the data volume, including every pattern.

### Storage and permissions

Everything persistent is under `/data`: `recipes.db`, `recipes/` (original
files), `revisions/` (the files as they arrived, and the pattern versions that projects keep), `backups/`
(backups in `full/`, and databases saved before an upgrade), `stock/` (pictures in the stash), `yarns/`,
`branding/` and `logs/`. The rest of the container is read-only.

The process runs as UID:GID `99:100` (Unraid's `nobody:users`) from the start.
It never runs as root and never changes file ownership. A Docker volume works
as is. A host folder must already belong to the configured user:

```sh
sudo mkdir -p /path/to/stitch-data
sudo chown 99:100 /path/to/stitch-data     # match STITCH_UID:STITCH_GID
```

If it does not, the container stops and prints the `chown` command to run.

To use a Docker volume with another user than 99:100, prepare it once before the first start. Docker gives an empty volume back
to 99:100 each time, so it needs something in it:

```sh
docker compose run --rm --no-deps --user 0 --cap-add CHOWN --cap-add DAC_OVERRIDE --entrypoint sh app \
  -c "mkdir -p /data/logs && chown -R 1500:1500 /data"
```

### Upgrades and recovery

Make and download a [backup](#backups) before every update. Then [restore it](#restore-a-backup) into a new
volume with the new version, and keep the old volume and image until you are satisfied. They are the way back.
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md#3-update-and-go-back) has every command, also for versions from before backups.

A new version can also upgrade the old volume itself. All database changes of a start are then made together. If
any of them fails, or the computer stops halfway, none of them remain: the database keeps its old structure
and records, the container stops and the log says why. Solve the problem and start again. Never delete
`recipes.db-wal` or `recipes.db-shm`; they can hold your newest records. An older version refuses to start on an upgraded
volume.

Before such an upgrade the app saves its database in `/data/backups/`, for example as `before-v0002-<time>.db`. These
copies help to find out what went wrong. They hold no pattern files and are not a [backup](#backups). Do not put one
in the place of a newer database: files and records would no longer belong together, and browsers
would keep wrong copies without noticing.

## People

The first account is an administrator. Under **Settings → User Management** an administrator
adds people, makes them administrators or members, and turns accounts off and on.

- **Nothing is shared.** Patterns, labels, projects, notes, the stash, the shopping list and the numbers in Statistics
  belong to the person who made them. Nobody else sees them in the app, also not an administrator, and an address of
  somebody else's pattern or picture answers as if it did not exist.
- Only the [Community patterns](#community-patterns) are there for everybody who signs in, and for
  [guests](#guests-and-new-members) if an administrator allows it. You can also
  [show one item or one pattern to one person](#sharing-with-one-person), on purpose and read only.
- **Whoever runs the server can read everything** in its data folder and in [backups](#backups). Accounts keep
  people apart in the app. They are no protection from the person who has the disk.
- Records from older versions, when patterns and the stash were shared, may have no known owner. They are kept, and nobody sees
  them until [the person who runs the server says whose they are](docs/DEPLOYMENT.md#records-without-an-owner).
- A new person gets a temporary password. It is shown once, works for 24 hours, and opens
  only the page to choose an own password. Give it to the person directly. The app never
  sends a password by email.
- A password needs at least 12 characters, and at most 72 bytes: 72 plain letters, or fewer
  with accents, other scripts or emoji. Longer ones are refused, not shortened. Passwords
  from before this rule keep working until they are changed.
- Changing or resetting a password, turning an account off and resetting two-factor
  sign-in end that person's sign-ins everywhere.
- Nobody can turn off, demote or delete their own account, and there is always an
  administrator who can sign in.
- Only an account without projects, notes, patterns of its own or stock history can be deleted. Others stay
  turned off, so the history of the stock stays complete.
- After several wrong passwords, sign-in pauses for up to 15 minutes.

### Guests and new members

A new installation is closed: nobody sees anything without signing in, and only an administrator can add people.
**Settings → Guests and registration** changes that. It always says first how it is now.

| Registration | What happens |
|---|---|
| **By invitation only** (at first) | An administrator makes an invitation or creates the account |
| **After approval** | Whoever can open the app can ask for an account, with a name and a password. Nothing opens for them before an administrator lets them in under **User Management**. They hear how it stands when they sign in |
| **Open to everybody** | Whoever can open the app enters an email address, gets a link there, and chooses a name and a password with it. Then they are a member. Needs [a mail server](#mail) |

- **An invitation** is a link that you give to one person yourself. It is shown once, works once, ends after 1, 7 or 30 days, and
  can be withdrawn. It can be for one name only. It works in all three settings, and the app never sends it.
- Everybody who joins is an ordinary member. Only an administrator can make somebody an administrator.
- Changing the setting changes nothing for members, nor for requests that are already waiting.
- **Open to everybody** works only while the app can send mail. Until then nobody can make an account that way, and the page says so. There is no account
  before the link was used, so nothing waits for anybody's approval. Invitations, requests and existing accounts need no mail.
- A confirmed address shows that somebody reads that mailbox, not who they are. On an address that strangers can reach, **Open to everybody** means everybody.
- **Guests** can look at the published Community patterns, and at nothing else. That needs both settings, **Let guests in without an
  account** and **Show Community patterns to guests**. They see each pattern in full, with who it is from, why it may be offered and its
  terms. They see no drafts, no names of members and no numbers about the library. Their browser keeps no copy for offline use, but
  what somebody has read or saved cannot be taken back.

### Mail

The app works without mail. With a mail server of yours it can send links for new accounts and forgotten passwords, a welcome message
and your update notes. Under **Settings → Mail Server** an administrator enters it, and these two things:

- **Connection security.** Encrypted with STARTTLS or from the start, with a certificate that is valid for the name of the server. If that does not work, nothing is
  sent: the app never goes on without it. **Not encrypted** is for a mail server in your own network, and addresses on the internet are refused then.
- **Address of this Stitch Studio**, where the links lead. Outside your home network it has to start with `https://`.

**Send Test** sends one message with the saved settings and says in words what is wrong. The password of the mail server is never shown again, and you
enter it again for another server. Whoever runs the server can also set all of this [in the environment](docs/DEPLOYMENT.md#mail-from-the-environment).

A link works once. One for a new account or an address ends after two hours, one for a forgotten password after 30 minutes, and each ends when a newer one has arrived.
Opening it changes nothing; the button on the page does.

A **welcome message** that an administrator sends under **Settings → Users** has a link of its own, for that account and the address it went to. Whoever signs
in to that account with it, and chooses their own password if they had a temporary one, has confirmed the address: there is nothing else to press and no
second message. It works for seven days, and ends earlier when the password is reset or the address changes. An address that an administrator only typed in
proves nothing until then. A welcome text of your own without `{LINK}` gets the link added at the end.

### A forgotten password

**With a confirmed address** you choose a new password yourself: **Forgot your password?** sends a link there. You confirm your address under
**Settings → My Account** with your password and the link in the message. An address that only an administrator typed in does not count, and a new
one counts only after you confirmed it. The new password signs you out everywhere. Two-factor sign-in stays. The page says the same for every address, so it does not tell who has an account.

**Otherwise** ask an administrator, who chooses **Reset password** and gives you a temporary one. Your
projects stay. Changes on your device that were not sent yet are sent after you have
chosen a new password, and never as somebody else.

If no administrator can sign in, use the computer that runs the app. The command asks
for the new password and never takes it as part of the command line:

```sh
docker compose exec app python -m app.cli reset-password <username>
```

| Option | Use |
|---|---|
| `--reset-two-factor` | The phone with the codes is lost, too |
| `--enable` | The account was turned off |
| `--password-stdin` | Read the password from the first line of the input, for scripts |

**Turning an account off does not erase devices.** Projects that the person kept offline
stay readable in that browser until they sign out there or the site data is deleted.

### Sharing with one person

Nothing is shared until you share it, one thing with one person at a time.

1. Sharing uses your account **username**, so there is no second name to set up.
   Someone with a temporary password needs to choose their own password before sharing.
   Username lookup shows no email address or other account details. End individual shares from **My Library → Shared**, which also has a **Share** button for any of your patterns or stash items.
2. Press **Share** on a stash item or on a pattern, and enter the other person's username. You can include `@`.
   - **An item** always shows its type and name, and only the details you tick: colour, brand, fibre, gauge, how much you have, its
     picture and so on. Prices, purchases, notes, where it is kept, the barcode, its history and your projects are never shown. The
     other person sees later changes to the ticked details. Nothing can be used, reserved or changed by them.
   - **A pattern** is shown as the version it has now. Later changes are not shown until you change the share. You say where it
     comes from: your own work, shared with permission, or unknown. With an unknown origin it can only be looked at. A Community
     pattern keeps its own terms, and a pattern that was shared with you can be passed on only if that was allowed, and with no
     more than you were allowed. What you say about permission is not checked by the app. Everything a pattern came with (Community
     terms, and who shared it before you on which terms) is shown to the next person before they decide, and stays with every copy.
   - You choose separately whether they may keep a copy, make their own version or pass it on. Only the copy is offered so far; the
     other two are recorded for later.
3. **Show what they will see** shows exactly that before anything is shared.

What was shared with you is under **Shared → Shared with me**, read only and only with a connection. **Add to my library** makes
your own copy if that was allowed. The copy says where it came from and stays when the share ends or the original changes. Its
exports carry that history: as text at the end of a text or Markdown export and on the PDF made from the text, as `shared.txt`
beside the original files, which stay exactly as they were, and in the JSON.
**Shared by me** lists your shares: **Change** replaces one, **End** stops it at once. What was already downloaded or copied
with permission cannot be taken back. Deleting the pattern ends its share. An archived item is not shown while it is archived.

### The timeline

Your account is who you are here: other members see your username, and you can post, comment, like and follow with nothing to set up.
Nothing is posted for you, and your email address is never shown. You can also share privately using your account username.

1. **My Account → Profile → Edit** adds a preferred name, which is shown with your username beside it, a few words and a picture, all
   optional. You also choose who may open your profile page: only you, members (the start), or everybody, including guests if the server
   lets guests browse.
2. **Social → New post** takes some words and up to eight pictures, uploaded or chosen from your projects, and every time you choose
   who it is for: only you, people you pick, your followers, or everybody. Each picture is drawn again with no hidden details such as the place
   it was taken. A post is a copy of its own: changing or deleting the project or the photo later does not change it.
3. Others ask to follow you, and see your posts for followers only after you let them in. You can remove a follower at any time.

Likes and comments are for the people who can read the post. **Edit words** changes only the words of your post, which then shows
"edited"; who sees it, its pictures, likes and comments stay. A post can be narrowed in place (from everybody to followers, for example).
More people, also more chosen people, means a new post without the old comments and likes, and the old post stays as it was. **Withdraw** takes a
post away from everybody else at once, and **Delete** removes it.

**Turn off** hides your profile, posts, comments and likes until you turn it on again. **Delete profile** removes all of them for good,
after showing how many there are, and leaves your profile off and private until you turn it on yourself. **Export my posts** gives a ZIP with your own profile, posts, pictures, comments and likes, and whom
you follow. None of it touches your patterns, stash or projects. An account that is turned off or deleted disappears from the timeline the same
way. Administrators see no more of it than anybody else, except what somebody reports to them.

If the administrators allow guests to browse (**Settings → Guests and registration**), people without an account can read the posts and
profiles that are for everybody, also by a direct link (`#timeline`, `#post/...` or `#people/...` after the address). Nothing else is shown to them.
The timeline needs a connection.

### Blocking and reports

**Block** on somebody's page, or on something they shared with you, works both ways: neither of you sees the other's profile, posts, comments,
likes or pictures any more, also under other people's posts. Following ends both ways, you leave each other's chosen people, and every share
between you ends. Copies already added stay, with their credit, and nobody is told. Guests still read what is for everybody. **Settings → My
Account → Blocked people** lists whom you blocked, by the name you saw then; **Unblock** brings none of it back. You need no profile to block.

**Report** is on every post, comment and profile of somebody else, and on whatever is shared with you; a guest is offered to sign in. The
server keeps a copy of exactly what you see then, with its pictures or files, and the reason you give (up to 2000 characters). It keeps
nothing you could not see, and reporting hides nothing by itself. A report holds up to 12 files and 50 MB; when something shared with you
is larger, or a file of it cannot be read, nothing is sent and you are told. Only administrators see a report, and not who sent it. **My reports**
shows your own: the reason, when, and whether it was looked at or acted on. You can have 20 open and send 10 an hour.

Administrators find them under **Settings → Reports**. A report shows whether the reported thing is still as it was; only then can it be
hidden (a post, a comment, or somebody's whole social presence) or the share be ended. Each decision needs a reason, and says first what it
does. Something hidden stays hidden, also when its author edits it, posts it anew, or turns the profile off and on, until an administrator
shows it again. Its author is told. Hiding a profile takes away only the social part: the account, library and shares stay. A decided report,
its reason, what it kept and the notes, also the note given for showing something again, are deleted 90 days after the decision, or
sooner by **Delete report now**; what was decided and anything still hidden stay. Open reports keep everything until they are decided, also when the reporter or the reported account is deleted.

## Backups

**Settings → Backups**, for administrators, makes one ZIP file with everything that the
server keeps: accounts, patterns with all originals and versions, projects, stock, pictures and
settings. People can go on working meanwhile. Each backup is read back and checked
before it counts as good.

- **Every day or every week** is up to you; automatic backups are off at first. A backup that
  was missed while the computer was off is made after the next start.
- Backups older than the number of days you choose are removed after a new one
  succeeded. The newest good one always stays.
- They are in `/data/backups/full`, **on the same disk as everything else**. Download one now
  and then, or copy that folder, and keep it somewhere else.
- **Keep them private.** They are not encrypted and hold everybody's notes and password records.
- **Not in a backup:** sign-ins, temporary passwords, open invitations, links in messages, the mail password, the AI key and
  connection, your `.env` and proxy, logs, and what browsers keep offline or have not sent yet.
  [docs/BACKUP_FORMAT.md](docs/BACKUP_FORMAT.md) has the details.
- **Incomplete** means that files had already been missing or damaged in the library. The list
  shows which. An older good backup may still have them.

**Check** shows what is in a backup and whether it could be restored. For a large file, a proxy
in front of the app may refuse the upload or stop waiting. Then check it on the server, as a file that
only the app's user can read ([step 1 below](#restore-a-backup)):

```sh
docker compose run --rm --no-deps -v "$PWD/backup.zip:/backup.zip:ro" --entrypoint python app \
  -m app.cli check-backup /backup.zip
```

### Restore a backup

A backup is restored into new, empty storage, never over data that is in use. The old
installation stays as it is, and is your way back. If it still works, make one more backup
there first: what was recorded after a backup is not in it.

1. Put the file next to `docker-compose.yml` as `backup.zip`. Use the same version of the app as the
   backup, or a newer one. The file contains private notes and what protects the sign-ins, so on Linux
   let only the app's user read it, with the numbers that you set as `STITCH_UID` and `STITCH_GID`:

   ```sh
   sudo chown 99:100 backup.zip && sudo chmod 600 backup.zip
   ```

2. Restore into the new volume of a second installation, here called `stitch-restored`:

   ```sh
   docker compose -p stitch-restored run --rm --no-deps -v "$PWD/backup.zip:/backup.zip:ro" --entrypoint python app \
     -m app.cli restore-backup /backup.zip
   ```

   If anything is wrong with the file, the volume stays empty and the message says why. If the
   computer stops halfway, the app refuses to start on that volume: delete it and start again.
3. Start it on another port, sign in at <http://127.0.0.1:8081>, and look at your projects and stock:

   ```sh
   STITCH_PORT=8081 docker compose -p stitch-restored up -d --wait
   ```

4. To move over, stop the old one with `docker compose stop`. Then add the line
   `COMPOSE_PROJECT_NAME=stitch-restored` to `.env`, and run `docker compose up -d --wait`.
   To go back, remove that line again.
5. Everybody signs in again. Mail is off, so that a copy writes to nobody: enter its password and turn it on under **Settings → Mail Server**, and check the
   address of this Stitch Studio there. Enter the AI connection again if you use it.
6. Delete `backup.zip`, and later the old volume, when you are sure.

To restore into another version of the app, build or load that version under a name of its own, for example with
`STITCH_IMAGE=stitch-studio:NEW docker compose build`. Write `STITCH_IMAGE=stitch-studio:NEW` in front of both
`stitch-restored` commands too, and into `.env` in step 4. The old image keeps its name, so the way back stays open.

If `STITCH_DATA` in your `.env` is a folder, both installations would use it. Create a new
empty folder [with the right owner](#storage-and-permissions), write `STITCH_DATA=/path/to/new-folder`
in front of both `stitch-restored` commands, and change it in `.env` in step 4.

**After a restore the server's records count,** also where a browser had kept newer ones offline. What was
saved between the backup and the restore is only in the old installation. What a browser had not sent
yet is sent after the person signs in: counts are added to the restored ones, and for notes or a place that differ
the app asks. It is the same when you restore once more, or go back to the old installation.

## Patterns

**Add** brings in patterns in three ways. Each one waits in your own list until you have
looked at it, corrected its name and details, and saved it. Until then nobody else sees it, and
giving up leaves nothing behind.

| From | What | Limits |
|---|---|---|
| Files or a folder | PDF; JPEG, PNG and WebP pictures, which become the pages of one pattern in the order of their names; text and Markdown files (`.txt`, `.md`, UTF-8) | 50 MB per PDF, 20 MB per picture, 80 pictures, 1 MB per text |
| Pasted text | Plain text or Markdown | 1 MB |
| A web address | The text of one public page, or a file it points to directly | 5 MB per page, files as above |

- **The file you added is kept exactly as it was.** Cropping, turning, reordering and editing
  text change a copy. Each file has its SHA-256 hash, and **Export** gives it back byte for byte.
- **Text is read before optional AI help.** The app uses a PDF's text layer where it can.
  Clear scans and ordered pictures can use local OCR when the person running the studio
  has installed a language pack. You review the result beside the source. Details such as
  designer, gauge or hook size are suggested only where stated, and you can change them.
- **The same file twice is noticed.** You can open the pattern that is there, keep both or go back.
- **A web page is read once, by the server, when you ask.** Its text is suggested and the page
  itself is kept. Pictures, scripts and links are not loaded. If the page refuses programs or
  needs an account or payment, the app does not work around it: save the file, or copy the text.
- **Choose the part you need.** Website previews can offer sections under **Text to bring in**.
  Keep the supplies, sizes and notes you’ll need, or leave the whole page selected. The original
  page stays available. Switching sections asks before replacing text you have edited.
- **Search** looks in names, details, labels and the whole text. Favorites are your own.
- **History** lists the versions of a pattern. A project keeps the version it was started with.

**Export** on a pattern or a project gives the original files, the text, Markdown, a PDF to
print, or everything in one JSON or ZIP file with hashes. A project's export has your counters,
notes and place as the server has them, and only you can make it. The format is described in
[docs/EXPORT_FORMAT.md](docs/EXPORT_FORMAT.md). An export is not a backup.

### Community patterns

**Community** offers patterns to read and, if you like one, to add. Six starters come with the app:
a mug rug, a dishcloth, a granny square, a headband, a ball and a pouch, in English with US crochet terms.
Nothing is in anybody's library until that person adds it.

- **Nobody has made the starters from these texts yet.** The app says so on each of them. Their stitch counts
  were calculated and checked. How big they get depends on your yarn, hook and gauge.
- **Add to my library** makes one copy that belongs to you. You can edit it, start projects and export
  it like any other pattern. Nobody else sees it, also not administrators.
- **Pressing twice, or again after a lost answer, adds one copy.** After you delete it you can add it anew.
- **A newer version never changes your copy.** Community shows which version you have and which one is there now.
- **The terms go along.** Every export names who the pattern is from and contains the terms in full.
- **Administrators** choose **Manage** there to write patterns, offer them, change them and archive them. Each needs
  a source, the reason why it may be offered, and its terms. Every change is a new version, and if two administrators
  change the same pattern, the second one sees both versions first. Updates of the app do not undo their changes.
- **Remix** makes your own private version of a Community pattern, where its terms allow it, with everybody before you credited.
  The six starters allow it. A remix starts as not tested.
- **Offer to Community** sends one of your own patterns, exactly as its preview shows, for an administrator to review.
  Nothing is published until they approve it. **My submissions** shows what happened to it, and you can withdraw it at any time.
- This is a list inside your own app. Nothing is sent to or fetched from other people's installations.

## Projects

Start as many projects from one pattern as you like. Each has its own name,
status, row, round, stitch and repeat counters (plus any you add), notes and
place in the pattern.

- **A project keeps its pattern.** The files are copied and hashed when the project
  starts. Editing the pattern later does not change the project; a new project gets
  the new version. A missing or altered file is reported, never replaced.
- **Every count is recorded once.** A click is stored in the browser before it is
  sent, so it can be sent again without counting twice. Undo and redo work per counter.
- **Two devices do not overwrite each other.** When notes or the place changed
  elsewhere, you choose which to keep.
- **Projects are private to their owner.** Other people, including administrators,
  cannot see, change, finish or delete them.
- A pattern cannot be deleted while you have projects with it. Delete those first, in the project or on the pattern's page.
- **Statistics** count your own patterns, stash and projects, the projects by their real status.
- A project from an older version can be about a pattern that now belongs to somebody else. It keeps the version it was
  started with, and says that the pattern is not in your library.

Every project also has a **Progress** section. All of it is as private as the project itself:

- **Parts** that you name, for example a body, two arms and a head. Tick them off, and the project shows how many are done.
  Nothing is guessed from the pattern, and without parts there is no percentage.
- **Working time** runs only between **Start** and **Pause** or **Stop**. Nothing else is watched. Times can be added and corrected, and
  what an entry said before stays readable. Times of one project that overlap count once.
- **The timer asks when it cannot know.** If the app was closed, the device's clock was changed or the timer ran for more than
  12 hours, you say how much was work. Until then nothing is counted. When your sign-in ends, the timer pauses and keeps the time until then.
- **Reminders** appear in the app only: in the project and on Projects in My Studio. There is no message, sound or mail.
- **Photos** are stored as new pictures without the place where they were taken and without other hidden details. Adding one needs a connection,
  and it counts as saved only when the server has it.

The counters under Tools are general ones and belong to no project.

Counts and notes kept per pattern by an earlier version move to the project they
clearly belong to. When that is unclear, nothing is guessed: the project offers
them, and you decide.

## Stash, materials and shopping

Your **Stash** has your yarn, hooks and tools, and
supplies such as stuffing or safety eyes. Each dye lot is its own entry, with its
amount in skeins, grams, metres or pieces.

- **Keep yarn for a project.** Held yarn stays in your stash and is reserved for
  that project. Recording use takes it out of the stash, and you can give back
  what is left over. Finishing or deleting a project releases what it still holds.
- **Nothing disappears quietly.** Every change is a new line in the history and can be
  undone with another line. More than there is, or than your other projects left free, is refused.
  A change sent twice after a lost answer counts once.
- **Nobody else sees it.** Another person with the same yarn has an entry of their own, and scanning a barcode
  looks in your own stash only.
- **Unknown stays unknown.** Grams and metres are compared with skeins only when you
  recorded both for that lot. Similar yarn is suggested from its label data, with what
  agrees, differs or is missing; make a swatch.
- **The shopping list changes no stock** until you choose **Received** and say how much came.
- All three lists can be downloaded as CSV.

**Calculators** cover size from a swatch, changing gauge, even increases and decreases,
yarn needed for simple shapes, and hook sizes with their sources. They use no AI, change
nothing, and show how the result was worked out.

Changing the stash, materials and shopping list needs a connection.

When you upgrade, earlier yarn counts become skeins and other items become pieces. Old
prices stay as text and are left out of totals. An entry whose old number was negative, was no
number, or differs from its history is marked **Needs a look**. Nothing is deleted.

## Use without a connection

Open a project while connected and choose **Keep offline**. Its pattern files are
downloaded and checked against their recorded hashes. From then on the app starts
and the project opens without a connection: pages, counters, undo and redo, notes,
place, parts, reminders and working time. The rest of the app says that it needs a connection.
Progress photos are kept only if you choose that too, in the project under **Progress photos**.

When the connection returns, your changes are sent in order and each counts once.
The status next to the project tells you where your work is:

| Status | Meaning |
|---|---|
| All saved on the server | Done |
| Saved on this device, not sent yet | Safe to close; sent later |
| Not stored on this device and not sent yet | The browser refused to store it. Keep the page open: counts are sent once they can be stored |
| Not everything is saved | The same notes or place changed elsewhere, or a change was refused. Both versions are kept until you decide |

- **It needs a secure address.** Browsers allow offline use only over `https`, or at
  `localhost`/`127.0.0.1` on the computer that runs the app. At an address like
  `http://192.168.1.20:8080` everything works online, but nothing can be kept. Put
  the app behind a reverse proxy with a certificate that your devices trust.
- **Offline copies are not a [backup](#backups).** The browser can delete them when space runs
  low, and clearing site data removes them along with anything not sent yet.
- **Anyone who can use the browser profile can open the offline copies.** They are
  not encrypted. Opening them does not count as signing in to the server.
- **Signing out removes everything of yours from the browser,** in every window. If
  something was not sent yet, or the browser cannot tell, you are asked first. Signing
  out without a connection works too; the server session then ends when the browser
  next reaches the server. If the browser fails to remove your data, you are told, it
  stays closed, and removal is tried again at every start. Other people's unsent work
  in the same browser is never touched.
- When your sign-in expires, unsent changes wait until you sign in again. Nobody
  else who signs in on that browser can see or send them. What you are typing or drawing on a pattern page also stays
  while you sign in again, but only as long as that page is open: closing or reloading it loses the text.
- A new app version waits until you choose **Update now**, and keeps unsent changes. **Settings → About** shows the version of the open
  window and of the server.

## Scan barcodes and use shop links

**Scan barcode** in the inventory reads EAN-13, EAN-8, UPC-A and UPC-E with the camera,
from a photo, or from the number you type. It looks in your own stash first. If the
product is there, you can open it, record that you bought more, or add another dye lot.
If not, the number goes into a new entry.

- Scanning never changes your stock. Only a purchase you enter and confirm does.
- The picture is read on your device. It is not sent anywhere, and no lookup service is
  asked: a barcode the app has not seen before is only a number.
- The camera needs `https`, or `localhost` on the computer that runs the app. Photos and
  typing work everywhere. The camera goes off when a code is read, and when you close or
  leave the page.

**Link to the product** in an entry keeps the address of a shop's page. Press **Read the
page** and the server fetches that one page and suggests name, brand, colour, fibre,
weight, length, barcode and picture. You check and correct them; nothing is
saved before you save. What you typed yourself is kept, and the page's value is shown next
to it. The shop's price is kept with the date as the shop's price, never as what you paid.

How much a page says depends on the shop. If it refuses programs or states no product
data, the link is kept and you fill in the rest; a page's title can be taken over as the
name. The app does not work around a refusal, sign in to shops or buy anything.

## Privacy

- Operators can use **User Management, Manage, View as user** for a clearly
  labelled, read-only support preview. It opens in a separate tab, expires after
  20 minutes and leaves the normal account open. Changes and AI requests are
  blocked. Opening a preview is recorded in the administrative activity log.

- Patterns, files and all other personal data require signing in. Without it, only
  first-time setup, sign-in, sign-out, joining and a forgotten password, the health check, the version
  and the app's name and icons answer, and the Community patterns if guests may see them.
- Fonts and icons are bundled; they do not need a font service. Provider requests require import consent.
- A shop's page and picture, or a pattern's web page, are fetched only when you ask for them. The
  other side sees the server's internet address and the page you asked for, but no name, cookie or stock. Addresses
  inside your own network are refused.
- A member may choose under **My Account, Profile** to show the Gravatar picture of the email address this server
  confirmed for them until they add a picture of their own. It starts off. The server, not the browser, asks Gravatar
  with an identifier made from that address, so Gravatar (Automattic) sees the server's address and that identifier. The
  address is not added to the profile. The picture is redrawn, kept in memory only and used for up to a day; a
  restart forgets it. Only that member's own visits ask again. Backups and personal exports keep the choice, never the picture.
  Automattic's privacy policy is at https://automattic.com/privacy.
- Turn on optional AI help under **Settings, Server settings**. It starts off.
  An operator configures the shared default, which can be a local model and is
  usable by all members. If the operator allows personal hosted connections,
  members set those up under My Account. Personal import preferences control
  automatic assistance, and AI suggestions remain editable. AI never approves
  imported instructions automatically. See [AI import assistance](docs/AI_IMPORT.md).
- Administrators can choose the server timezone and network options in the same
  screen. Mail, OCR languages, backup schedules, connections and spending limits
  also have controls in Settings. Environment variables supply initial defaults;
  choices saved in the app take precedence. Docker ports, mounted storage and
  container permissions remain host settings.
- Optional local OCR reads scanned PDF pages and ordered pictures without a provider or GPU. The
  operator explicitly installs verified language data; weights are not included
  in images or backups. This works independently of the AI feature switch.
  See [reading scanned pages](docs/OCR.md).
- Mail is sent only if an administrator sets up a mail server, and never contains a password. Your address is seen by you and by administrators,
  and goes to that server only for messages to you.

## Develop

The backend is Python (FastAPI) in `app/backend`; the frontend is React and Vite
in `app/frontend`. Use Node 22 or newer.

Frontend with live reload, against the running container:

```sh
cd app/frontend
npm ci --legacy-peer-deps
npm start                  # with STITCH_API_PROXY=http://127.0.0.1:8080 set
```

### Test

From `app/frontend`:

```sh
npm run typecheck
npm run test:projects
npm run test:stash
npm run test:library
npm run test:household
npm run test:viewer
npm run validate:locales
npm run build
npx playwright install chromium      # once, for the browser tests
npm run test:viewer:browser
npm run test:navigation:browser
```

Backend tests, inside the image that ships (from the repository root, after a build):

```sh
docker run --rm --entrypoint sh -v "$PWD/app/backend:/src:ro" --tmpfs /work:mode=1777 stitch-studio:local \
  -c "cp -r /src/. /work && cd /work && python -m unittest discover -s tests"
```

End to end: builds the image, then sets up, imports, works on two projects from one
pattern, restarts and recreates the container in a real browser. It uses
throwaway storage and its own image name, and never reads your `.env`. The second
command does the same for the stash, materials, shopping list and calculators. The third
checks offline use: lost connections and answers, two windows and devices,
expired sign-ins also on a pattern page, signing out, full storage and app updates. The fourth checks barcodes and
shop links, with a film instead of a camera and a pretend shop on a closed network. The fifth
imports, finds, edits and exports patterns of every kind, with a pretend website. The sixth manages
accounts and backups, restores one into a second volume and compares the two. The seventh opens and leaves
every kind of dialog with the keyboard alone, and measures all pages as they are drawn: contrast in eight
palettes, light and dark, sizes on a phone, and all six languages. The eighth reads and adds Community patterns
as three people, works on one without a connection, and restores a backup with two personal copies. The ninth records
parts, working time, reminders and photos as two people, with lost connections, changed clocks and full storage, and goes on with them in
a restored library. The tenth looks for the words of three people on every page and in every answer of the others, also after a change of
accounts in one browser. With `--upgrade-from` and the name of an image from before the libraries were parted it starts there, and gives
the old records to their owners with the commands for it. The eleventh compares what the app, its server and the image say about their version, online and
offline. With `--next` and the name of an image with another version, it also updates to that one while a window is open. The twelfth comes
without an account: as a guest, with a request, with an invitation and by registering, also after a lost answer and in a browser that still
holds somebody else's unsent work, and an administrator opens and closes all of it meanwhile. The fourteenth has one person share a yarn
and a pattern with another by sharing name, with a lost answer and a copy, while everybody else is refused. The fifteenth has three people
and a guest take part in the timeline: who sees which post, follows, comments after a lost answer, narrowing, withdrawing, and six languages. The sixteenth
has members block and report by clicking, and an administrator decide with the evidence in front of them. Run the fourth
and fifth one after the other, because they use the same network:

```sh
python scripts/smoke_compose.py --output smoke-output
python scripts/smoke_compose.py --suite stock --output smoke-output
python scripts/smoke_compose.py --suite offline --output smoke-output
python scripts/smoke_compose.py --suite scan --output smoke-output
python scripts/smoke_compose.py --suite library --output smoke-output
python scripts/smoke_compose.py --suite household --output smoke-output
python scripts/smoke_compose.py --suite access --output smoke-output
python scripts/smoke_compose.py --suite community --output smoke-output
python scripts/smoke_compose.py --suite progress --output smoke-output
python scripts/smoke_compose.py --suite privacy --output smoke-output
python scripts/smoke_compose.py --suite version --output smoke-output
python scripts/smoke_compose.py --suite admission --output smoke-output
python scripts/smoke_compose.py --suite mail --output smoke-output
python scripts/smoke_compose.py --suite sharing --output smoke-output
python scripts/smoke_compose.py --suite social --output smoke-output
python scripts/smoke_compose.py --suite moderation --output smoke-output
```

The image as a package: how it starts, stops and refuses, updates from two older versions, a backup moved to a new
version and back, a pretend proxy, and the licenses inside. It takes about a minute and uses the options of the Unraid
template. The older images are built from their commits first:

```sh
git archive d7e26df | docker build -t stitch-studio:st005 -
git archive 5501070 | docker build -t stitch-studio:st006 -
python scripts/check_package.py stitch-studio:local --before stitch-studio:st005 --backup stitch-studio:st006 --output package-output
```

The collector of sources, the Unraid template and the rights of the workflows; and the version of the app and what gives a tested image its name.
Both with invented data and without a network:

```sh
python scripts/test_publication.py
python scripts/test_release.py
```

[The workflow](.github/workflows/image.yml) builds the image of a commit on `main`, runs the backend tests, the package checks and the first
browser suite on it, and publishes exactly this image together with its sources. [Another one](.github/workflows/release.yml), which only a person starts,
gives such an image the name of its version. [docs/RELEASING.md](docs/RELEASING.md) explains versions and both workflows.

## Current limitations

- Offline use covers projects you kept. Starting, renaming or finishing a project,
  adding counters, the pattern library and stock need a connection. It was tested in
  desktop Chromium, also at phone size, but not yet on real phones, in Safari or
  Firefox, or as an installed app.
- The timer belongs to one browser. Another device does not see that it runs, only what was saved.
- Photos cannot be added without a connection. A removed photo cannot be brought back.
- Undo and redo reach back over the 25 newest changes of a counter while offline.
- A browser that refuses to store anything can read and save notes online, but not count.
- Changes that storage refused exist only in their own window, and are not listed when
  you sign out in another.
- A project shows the pattern's pages, or its text when it has no pages. Drawings on the pages
  stay with the pattern and are not part of the project's version.
- The old inventory addresses still work, with stricter rules: amounts are text such as
  `"2.5"`, an amount is changed only through a purchase, correction or use, taking more than
  there is is refused instead of stopping at zero, and an entry with a history is archived
  instead of deleted. What a project uses is recorded at the project.
- UK hook numbers are listed only where a readable source was found (2.25 to 6 mm). Yarn
  estimates assume simple shapes and one even fabric.
- Scanning was tested in desktop Chromium at phone size, with drawn barcodes and a film as
  the camera. It was not yet tried on a real Android phone or iPhone, or on real labels.
- Shop links read the product data that a page itself publishes (JSON-LD or OpenGraph). Pages
  that publish it another way or build it with scripts give little or nothing. Checked on
  2026-12-15 with four Michaels and three Amazon products: Michaels refuses programs, and
  Amazon's pages state no such data, so only the link is kept, with Amazon's page title.
- Importing a web page was tested with a pretend website. How well the text of a real page is
  recognised depends on the page, so look through it before you save. Pages that build their text
  with scripts give nothing, and pages behind a login or payment are not imported.
- The text of a PDF follows the order inside the file. Columns and tables can come out mixed up.
- For patterns from before this version, the files found in the library are recorded as their
  originals. Whether they were edited earlier is unknown, and they are labelled that way.
- The PDF made from a text names the characters its font lacks, such as most emoji, by their number.
- An export cannot be imported again yet.
- Sharing shows one item or one pattern to one person, read only. Nothing can be handed over, there is no common stash for people
  who live together, and an own version or passing on can be allowed but is not offered yet. There are only two roles,
  administrator and member.
- Shared things are not kept for use without a connection.
- The starter patterns were not made by hand yet, only calculated. They are in English, and the app says so in the
  other five languages.
- An administrator does not see other people's patterns, but the list of backups says how many patterns, projects and yarns there are in all.
- A backup needs about three times the database and twice the pattern pages as free space while it is
  made, and copies everything each time. Backups are not encrypted and are not sent anywhere.
- Restoring works only on the server and only into empty storage. The preview in the browser
  restores nothing. It was tested with made-up data on one computer, not on Unraid.
- Whoever may register can find out whether a username exists, because it is refused then. Whether an address has an account is told to nobody but its owner.
- A message is sent once, or twice if the mail server was away. If the app stops before that, ask again. Whether it arrives is up to the mail servers:
  this was tested with a pretend one only. Links that were asked for are counted per address, three in an hour, in memory.
- Wrong passwords, requests and registrations are counted per internet address, at most ten in 15 minutes, in memory. The count starts again when the app
  restarts. Behind a proxy everybody shares one count unless `TRUSTED_PROXIES` is set.
- The viewer substitutes Helvetica, Times, Courier, Symbol and ZapfDingbats when a PDF does not
  embed them, so letters can look a little different. Project versions saved before this keep their
  old pages, where arrows and stars may be missing, and say so.
- The texts were translated without native speakers reading them. Internal names (`recipes`, `KNITTING_*`) are unchanged.
- Text contrast (4.5:1, large text 3:1), touch sizes (44 pixels) and the keyboard were checked by a program in desktop
  Chromium. That is not a certification, and no screen reader was tried.
- The Unraid template was checked against Unraid's source code, and its container options were run on Docker Desktop. It was
  not yet installed on an Unraid server. The proxy rules were tested with a pretend proxy, not with a real one.
- The image is tested on linux/amd64 only. There is none for ARM.
- Only one container may use a data folder. The app makes sure of it with a lock, and does not start on storage without locks, such as some network shares.

## Origin and license

Built on [Knitting Library](https://github.com/ZeetLex/knitting-library) by
Kjetil Ihrstad, used under the [MIT License](LICENSE). Every imported file is
listed with its source and hash in
[docs/upstream/import-manifest.json](docs/upstream/import-manifest.json):

```sh
python scripts/import_manifest.py check      # verify
python scripts/import_manifest.py refresh    # after editing an imported file
```

The starter patterns in `app/backend/app/community/seeds` were written for Stitch Studio and are under the MIT License, too.

The image also contains software under other licenses, among them Poppler under the GPL. Its folder `/licenses` has the list
and the notices; [licenses/README.md](licenses/README.md) explains them.

## Project documents

[Specification](docs/PROJECT_SPEC.md) · [Architecture](ARCHITECTURE.md) ·
[Roadmap](ROADMAP.md) ·
[Install and publish](docs/DEPLOYMENT.md) · [Versions and releases](docs/RELEASING.md) · [Old commit IDs](docs/COMMIT_IDS.md) · [Walkthrough](docs/OWNER_WALKTHROUGH.md) · [Release readiness](docs/RELEASE_READINESS.md) · [Testing](TESTING.md) · [Export format](docs/EXPORT_FORMAT.md) · [Security](SECURITY.md) ·
[Third-party licensing](THIRD_PARTY_LICENSES.md)

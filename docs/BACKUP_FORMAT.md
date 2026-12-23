# Backup format

This describes the file that **Settings → Backups** makes. How to make, keep and restore
one is in the [README](../README.md#backups). An export of a pattern or project is something
else: see [EXPORT_FORMAT.md](EXPORT_FORMAT.md).

## The file

Schema version 38 makes every account its person's social identity. Each account
that had no profile gets one: on, seen by members, with no preferred name, words
or picture, and nothing posted. Profiles that existed keep every choice, also
names, visibility and being off. An account whose last recorded social choice
was to delete its profile gets one that is off and private, so the choice stays
made; a deletion from before the activity log has no record and cannot be told
apart. Every account made from now on has its profile at once. A preferred name
may now be empty: the username is the public name. The same happens when an
older backup is restored.

Schema version 37 adds short-lived administrator preview grants. These follow
the active parent sign-in and both accounts. All preview grants are removed
from backup copies, including copies made with foreign-key cascading disabled.
They cannot resume from a restored archive. Ordinary sign-ins and private data
are unchanged by the additive upgrade.

Schema version 36 adds private creation receipts and markers for versions written
in Stitch Studio. Receipts retain the exact submitted section plan so an
interrupted creation can be retried. Deleting the pattern clears that plan but
keeps the replay tombstone. Account deletion removes its receipts. Existing
projects keep their pinned authored instructions and supplies. Earlier backups
gain empty tables; restored unfinished work waits for an explicit retry.

Schema version 35 adds private pattern folders and membership, plus the source
versions explicitly attached to social posts. The existing revision references
carry their files. Restored posts use their current audience, blocks and holds
for every file answer. Earlier backups gain empty new tables. Deleting a source
pattern removes its post links; a report already made keeps its own file bundle.

Schema version 34 adds private, resumable import-guide choices: the stage,
pattern name, stated details and a metadata concurrency guard. The rows follow
their native draft's retention and deletion and travel in managed backups.
Only explicit final use applies these details to the pattern and captures a
new source snapshot. Original files and existing project pins remain unchanged.

Schema version 33 adds personal import-assistance choices and a sidecar for
new imports using background AI help. Earlier imports remain unchanged. Backup
and restore interrupt queued help and never restart provider requests. Connection
keys and request content follow the existing exclusion rules. Personal opt-out
choices and completed draft suggestions are retained.

Schema version 32 adds each person's chosen start page to `user_preferences`.
Existing accounts keep the previous resume behavior. The choice travels with
managed backups and restores; it grants no access to hidden or unavailable data.

Schema version 31 adds `ai_import_consent_images`, a short-lived sidecar for
explicitly previewed source images in an AI request. The existing consent table
and all earlier files stay unchanged. Image bodies and consent bodies are removed
from the backup copy, including on connections without foreign-key cascading;
the validator rejects an archive that still contains either. Restore starts no
provider request. Original pattern files and completed native content retain
their existing backup behavior.

Schema version 30 adds immutable `native_formats` metadata for newly approved or
transferred version-2 native documents. Earlier files stay version 1, with no
sidecar and no changed bytes. Backups keep this metadata; restore upgrades older
archives with an empty table and never reinterprets an existing approval. Orphan
metadata is removed with its approved file or transfer. No device schema changes.

Schema version 29 adds immutable `image_readings` sidecars for frozen picture
versions. Their reading PDFs are referenced blobs, included even while waiting
for native review; ordered input hashes and renderer versions stay in the
database. No existing revision or asset row is changed. Approved carriers keep
their reading file and source previews directly. Restore starts no conversion
and does not need OCR language data to read retained results.

Optional OCR language packs under `DATA_ROOT/models/ocr` are not in a backup.
Reinstall them explicitly after a restore. Retained extraction manifests, their
original source files, native drafts and approvals are included through their
existing references and do not need the model pack to be read. Restore starts no
recognition job. See [OCR.md](OCR.md).

Schema version 28 also keeps private AI suggestions, safe provider outcome codes
and their chosen native-draft targets. Original passages and suggestions remain
private pattern data. The native draft supplies the source snapshot and blob
references; removing an extraction does not break a retained suggestion. Results
expire after 30 days and disappear with the draft, pattern or account. Completed
native approvals retain their existing lifecycle. Restore starts no provider
request, even when a previous request was unfinished.

Schema version 27 adds a shared default, expiring private source previews,
consent retry receipts and separately recorded checked costs. Backup copies omit
every private preview body; the validator refuses a copy that contains one.
Checked costs, the configured default and operation tombstones survive restore,
so a lost reply cannot silently reserve or send another request. Restored
connections remain disabled; an unavailable default is not offered to members.
Restart also discards preview bodies and never resumes provider work. The live
installation's previews are unchanged when making a backup.

Schema version 26 keeps import-attempt accounting. In the backup copy, definitely
unsent attempts are cancelled and release their reservations; an attempt that
may have reached a provider keeps its exposure with an unknown outcome. Restoring
does not retry it. Accounting contains hashes and usage, not prompts or pattern
text. Assisted import provider execution is still pending.

Schema version 25 adds private import-assistance connections, dated rates and
spending settings. A backup keeps the configuration and limits, removes API keys
and settings-request receipts, disables every connection and clears approved
local-server addresses. Set up credentials and local approval again after restoring.
Making a backup does not change connections in the running installation.

Schema version 24 also keeps native-import progress and the explicitly chosen
reviewed result. In a backup copy, unfinished extraction/conversion is marked
interrupted; restoring never sends it off to run again. The running installation
keeps processing normally while its backup is made. Original files, retained
drafts and approved instructions use their existing file references. Request
records prevent an old retry from silently creating another conversion, even
after its progress record expires. These records are removed with the account.

Since schema version 22, project reading positions, working steps and bookmarks
can also name an exact approved chart, size, drawn cell and repeat turns. Existing
file and written-pattern places are preserved on upgrade and restore. Chart JSON,
source files and source crops are kept through their pinned revision references.

A ZIP file named `stitch-studio-<UTC time>-<id>.zip`. Every entry is stored without
compression, so a checker never has to unpack anything that could grow.

| Path | Content |
|---|---|
| `manifest.json` | The description below |
| `database/recipes.db` | The whole SQLite database, written anew without the records listed under [Left out](#left-out) |
| `files/recipes/…`, `files/yarns/…` | Pattern pages and yarn pictures as the app works with them |
| `files/revisions/blobs/…` | Every original, every pattern version and every progress photo in two sizes, named after its SHA-256 hash |
| `files/stock/…` | Pictures in the stash, named after their hash |
| `files/branding/…` | The installation's own icon |

**It holds everybody's data**, whoever makes it: all patterns, projects, notes, photos and stashes, and whose each of them is. After a
restore each person has their own again. Administrators can make and download it, so they can read in the file what the app does not show them.

It also holds the Community catalog with all its versions and terms. The app does not add or change anything in the catalog that is already there.

A backup from before schema version 8 can be restored and is upgraded at the first start. What has no known owner in it is kept, and nobody sees it until
[somebody says whose it is](DEPLOYMENT.md#records-without-an-owner).

Since schema version 21 it has each person's chart drafts that are still kept, with every saved version of each, the picture of its
region and the short record of each request about one, and the approved charts of every version with the file and page each was read
from. Approved charts are part of the pattern's versions and are kept as long as a version has them. A chart draft that was waiting or
being read when the backup was made is marked as interrupted in it, and nothing starts again by itself after a restore. Drafts whose
30 days are over are not in it. A backup from before has none, and its versions have no charts.

Since schema version 23 it also keeps explicitly chosen chart transfers: their immutable JSON and source crops, the share or
Community round/version they belong to, and the independent revisions received by copies, remixes and adoptions. The sender's
private chart review notes are absent from transfers. Sources remain exact original files. Existing project chart places (schema 22)
and received components survive restore; old archives upgrade with empty transfer sidecars and gain no shared charts automatically.

Since schema version 20 it has the written patterns that were passed on: what each share, each round sent to Community and each
Community version carries (the document made for it, as in [EXPORT_FORMAT.md](EXPORT_FORMAT.md#passed-on-written-patterns), and never
the sender's private notes), and which versions of a copy received one, from where and when. A backup from before has none: what was
shared or published then carries no written pattern, and nothing else changes. A passed-on document that nothing refers to any more is
not in it.

Since schema version 19 it has the place in the approved written pattern of each project's reading position, working steps and bookmarks.
A backup from before has none: projects open at the pattern's pages, and nothing else changes.

Since schema version 18 it has each person's written-pattern drafts that are still kept, with every saved version of each and its
document, the source text they were read from, and the short record of each request about a draft. Approved written patterns are part of
the pattern's versions and are kept as long as the version is. A draft that was waiting or being read when the backup was made is marked as
interrupted in it, and nothing starts again by itself after a restore. Drafts whose 30 days are over are not in it, or are gone at once in
a restored library. A backup from before has none.

Since schema version 17 it has each person's source text extractions that are still kept: what was asked for, its state, and its result
file. One whose 30 days were over when the backup was made is not in it, nor is its file. An extraction that was waiting or running when the
backup was made is marked as interrupted in it, and nothing starts again by itself after a restore. It also has the short record of each
request about an extraction (who, the request's id, what it asked for and a hash of it), kept until the account is deleted, so that an old
request never starts anything again. Extractions whose 30 days are over by the time a restored library runs are gone at once and deleted
soon after. A backup from before has none.

Since schema version 16 it has the product catalog: every approved revision of every product, archived ones too, where each came from
(a suggestion or a row of an import, never a person), the suggestions that people sent with each round that is still kept and the feedback on it,
and confirmed imports with their rows and uploaded file. A request that was already answered is answered the same after a restore. An import that
was uploaded or previewed but not confirmed is not in a backup: it is marked as expired, without its file, and has to be uploaded again. Suggestions
and files whose 90 days are over when a restored backup starts are forgotten then, as they would have been. A backup from before has an empty catalog.

Since schema version 15 it has each person's working steps and project bookmarks, the step that a project was last at, and each person's menu and
reading-size preferences. A backup from before has none of them: nobody has steps or bookmarks, and every menu shows everything.

Since schema version 14 it has remixes with everything they were made from, submissions to Community with each round that was sent and its files,
and the files of Community versions that are a PDF or pictures. What was not published and whose 90 days are over when a restored backup starts is
forgotten then, as it would have been. A backup from before has no remix and no submission; its Community starters get their rights at the first start.

Since schema version 13 it has blocks, reports with the copies they kept, decisions and what is hidden. A decided report whose 90 days are over when a
restored backup starts is forgotten then, as it would have been. A backup from before has none of them, so nobody is blocked and nothing is hidden.

Since schema version 12 it has the social profiles, posts with their own copies of pictures, follows, likes and comments, the same after a restore.
Pictures that were sent for a post that was never posted are not restored. A backup from before has no profile in it; restoring it gives
each account its default profile as schema version 38 does, and posts nothing.

Since schema version 11 it has the sharing names, every share including ended ones, and the copies that people made of shared patterns with where they came
from. After a restore the same things are shared and every copy is still its owner's. A backup from before has no sharing name in it, so nothing is shared.

Since schema version 9 it has the settings for guests and registration, requests for an account that nobody has decided yet, and who was let in or declined. All of it
is the same after a restore. A backup from before that has only members, and starts closed: by invitation only, and no guests.

There are also the parts, reminders, working times and photos of every project (since schema version 7). A backup from before that has none of
them and can still be restored; the first start adds the empty tables. A timer that was running is not in a backup, because
only the browser knows about it.

The database and the files are from one moment: files that the library changes are
copied under the same locks that every change takes.

## The manifest

| Field | Meaning |
|---|---|
| `format`, `format_version` | `"stitch-studio-backup"` and `1`. The version goes up when an older app could no longer read the file correctly |
| `id`, `kind` | A random ID, and `manual` or `scheduled` |
| `captured_at` | The moment that the records and files are from, in UTC |
| `created_at` | When this file was written |
| `schema_version` | The database version |
| `database` | `path`, `size` and `sha256` of the database |
| `files` | `path` (below `files/`), `size` and `sha256` of every file |
| `problems` | Files that the library itself had already lost: `path` and `missing`, `damaged` or `unusable_name`. Empty for a complete backup. The app only says how many of which folder, because names of files can be somebody's. `python -m app.cli check-backup` on the server lists them |
| `included`, `excluded` | The two lists below, as words |

## Left out

| Word | What, and what to do after a restore |
|---|---|
| `sign_ins` | Sessions and half-finished sign-ins. Everybody signs in again with their own password |
| `temporary_passwords` | They stop working. An administrator gives a new one |
| `open_invitations` | They stop working. An administrator makes new ones. Which ones there were stays in the list |
| `mail_links` | Links that were sent for new accounts, addresses and forgotten passwords. They stop working, and people ask for new ones. Confirmed addresses stay. Since database version 10 |
| `mail_password` | Mail is off after a restore. Enter the password again under **Settings → Mail Server**, check the address of the app there, and turn it on. Until then nobody can make an account by email or replace a forgotten password themselves |
| `ai_key_and_connection` | The key and the ChatGPT connection of the optional AI. Set them up again. Jobs that were waiting are marked as interrupted, so nothing is sent by itself |
| `ravelry_credentials` | The username and password of the read-only Ravelry app, and saved Ravelry search results. Ravelry search is off after a restore. Enter them again under **Settings, Server settings, Ravelry search** and turn searching on. Since database version 42 also the client secret of **Ravelry accounts for members**, its authorizations on their way and every member's connection. The client ID and the address stay: enter the secret again there, then members connect again under **My Account, Connections**. Since database version 43 also the Ravelry answers kept for each connection and Ravelry's waits for it. The key file `DATA_ROOT/.ravelry.key` is never in a backup. Since database version 39 |
| `server_configuration` | `.env`, the Compose file, certificates, proxy and tunnel. Keep these yourself |
| `logs` | Log files |
| `other_backups` | Other backups and the database copies from before upgrades, and the list of backups |
| `offline_copies` | Projects kept in browsers, and changes that a browser has not sent yet |
| `catalog_previews` | Product catalog imports that were uploaded or previewed and not confirmed, with their files. Upload the file again. Since database version 16 |

Pictures that were suggested by a shop's page and never saved are also left out.
Bcrypt password records and two-factor secrets **are** in a backup, because people could not
sign in without them. Whoever has the file can read everybody's notes and can try
to guess passwords without any limit. It is not encrypted.

## What is checked

Making a backup ends with the same check that the preview, `check-backup` and
`restore-backup` use. A file is refused if any of this is not so:

- It is a complete ZIP with only the paths above: no absolute paths, `..`, links,
  duplicates, compressed or encrypted entries, and no more data than the file is long.
- Its format and database version are known to this version of the app. An older database is
  accepted and upgraded at the first start. One from a newer app is not.
- It has exactly the files of the manifest, each with the stated size and hash.
- SQLite finds the database intact, and no record refers to one that is missing.
- Every file that a record needs is there, except those that `problems` names.
- There are no sign-ins in it, and no invitation that could still be used.

The manifest is read only if its lists and objects are not nested more than 100 deep.

## What a restore changes

The records stay as they are in the backup, with their version numbers. A restore only removes
sign-ins, ends temporary passwords and open invitations, adds itself to the list of actions, and **gives the library a new random
name** (`library_id` in `app_settings`), also when the same backup is restored again. No clock is involved.

Browsers keep copies for use offline, and compare version numbers to see which copy is newer. Across a restore those
numbers mean nothing. So every request names the library that the browser knows (`X-Stitch-Library`).
If that is not the one that the server has, the server answers `409 library_restored` and does nothing
else. The browser then learns the new name with `/api/auth/me`, drops its copies of the old records, fetches
the kept projects again, and takes whatever numbers the server has. Going back to the old installation is the same.

- Counts that were not sent keep their ids and are sent. The server recognises one that the backup already
  has. An undo of a count that the backup does not have is refused, and the app asks what to do with it.
- Notes and places that were not sent lose the version they were written on (`base_revision: null`). The server
  saves them only where nothing has been written yet, or the same. Otherwise the app shows both versions and asks.

- The same goes for parts, reminders and working times: new ones are sent, and a change of one that is different on the server is asked about.
- A timer that was running does not run on. The app asks how much of it was work.

The name does not change when somebody copies the data folder or puts back an old database by hand. Browsers
cannot notice that, so use `restore-backup`.

The order on the disk: first the marker `.restore-incomplete` and its folder, then everything unpacked and
checked in `.restore`, then the move into place with the database last, and then the marker is removed. Each step is
written to the disk (`fsync`) before the next. If that fails, the restore fails and removes what it
made. If that is not possible either, the marker stays, and the app does not start there.

Limits: 200,000 files, and a manifest of 64 MB. A check in the browser accepts up to
64 GB, if the proxy in front of the app does too.

The hashes show damage. They do not prove who made the file: somebody who changes a
backup can also change its manifest. Restore only files that you made and kept yourself.

# 0.2.0: Bring your Ravelry library into Stitch Studio

Status: candidate for review, 2026-12-23. Stages 1 to 3 are built: operator
setup and metadata search ([stage 1](#stage-1-as-built)), members connecting
their own Ravelry accounts ([stage 2](#stage-2-as-built)) and importing PDFs from
their own Ravelry libraries ([stage 3](#stage-3-as-built-pdfs-from-a-members-own-library)).
The candidate has version `0.2.0` and database version 47. It is not published:
0.1.1 stays the published release until 0.2.0 is reviewed and released.
The starting point is released 0.1.1, commit
`3a4072434a0830d3d52c19d4e822388c764ea4cd`. Development was on
`feature/0.2.0-ravelry`; the candidate is prepared on
`feature/0.2.0-release-candidate`.

## What someone should be able to do

An operator sets up their installation's Ravelry connection in the app. Members
can find patterns and yarn, keep useful details with attribution, and optionally
connect their own Ravelry accounts. Connected members can choose PDFs from their
personal libraries and bring them into the existing reading and editing flow.
Their AI import preference applies there too. The original PDF stays available
with its pictures, beside the editable pattern.

Keep the ordinary route short: choose a pattern, import it, then read or edit it.
Connection details and recovery belong in account/settings screens. No new MCP
server, model service or separate database is required for this integration.

## Permission and access boundaries

The operator supplied Ravelry's written response to the proposed integration:
the proposal was accepted, and downloading and storing members' PDFs was
expressly allowed. The operator confirmed that this approval includes the
described optional AI-assisted import workflow.

Ravelry also specified a display restriction: general application credentials
may provide pattern, yarn and designer metadata to people who have not
authenticated with Ravelry. They may not provide Ravelry users' photos, and
long-form notes should not be included in that general view.

Apply these rules at the server, including file responses and caches:

| Content or action | Initial behavior |
|---|---|
| General discovery | A documented metadata allowlist: identifiers, names, designer attribution, canonical links and supported factual fields |
| Photos and long-form notes | Available only through the requesting member's authorized Ravelry connection; excluded from general responses |
| Personal library and PDF downloads | Use that member's connection and access; the operator's account cannot authorize another member's library |
| Imported PDF and derived draft | Private to the importing member by default, with durable Ravelry provenance |
| Optional AI help | Use the existing member preference, provider disclosure, spending limits and editable suggestions; preserve the original |
| Sharing or Community publication | Import grants no new redistribution rights; Ravelry restrictions must survive copies, exports and derived assets |

Do not infer permission from a public-looking photo URL, from cached bytes, from
another member's successful download, or from the operator having credentials.
Metadata results must omit protected fields rather than passing through raw API
objects. A shared metadata cache must never contain member-only responses.

The first implementation keeps API-fetched user content out of shared/public
paths. Extending that access requires an explicit, tested design that still
requires the appropriate Ravelry authentication for each viewer. Existing
non-Ravelry pattern sharing keeps its behavior.

## Registration and configuration

For member connections, register **OAuth 2.1**. The operator supplied Ravelry's
current OAuth 2.1 documentation, confirming the contract below. An OAuth 2.0 key
cannot be used at these endpoints. Do not use an operator's personal Basic Auth
credentials as a substitute for member authorization.

| Part | Ravelry's documented requirement |
|---|---|
| Authorization endpoint | `https://auth.ravelry.com/oauth2/auth` |
| Token endpoint | `https://auth.ravelry.com/oauth2/token` |
| PKCE | Required on every authorization request: `code_challenge_method=S256`, with the matching `code_verifier` at exchange |
| Access-token lifetime | One hour |
| Refresh permission | Request `offline_access` to receive a refresh token |
| Client authentication | Client ID and secret in the Authorization header at code exchange and refresh |
| Redirect URI | Must exactly match a registered URI |
| Unauthorized responses | Handle HTTP 401 by asking the member to reconnect; do not silently switch to an operator credential |

Bind each pending authorization to the current local account and sign-in session,
with a single-use, expiring state and a fresh PKCE verifier. Do not keep tokens in
the browser or let the callback choose the local account from request parameters.

Keep ordinary member authorization separate from PDF-download authorization.
Normal connections request `offline_access`. Request `library-pdf` when a member
chooses a library PDF: Ravelry documents a shorter token lifetime and possible
expiry after rate limits for this scope. Store tokens by member and purpose;
do not assume the normal one-hour lifetime for a PDF token. Expiry in the PDF
flow must not overwrite or invalidate the ordinary connection in our storage.

`deliveries-read` is for purchases and gifts; request it only if the selected
library journey needs that endpoint. `patternstore-read` and the limited
`patternstore-pdf` concern stores the member administers, not ordinary personal
library imports. Do not request those, `forum-write` or `message-write` for this
release. A personal Basic key cannot supply `library-pdf` access. The older
`offline` scope is for OAuth 2.0, not this OAuth 2.1 registration.

Each installation has its own operator-configured application credentials.
General metadata access uses separate credentials: a Ravelry app of the kind
"Basic Auth: read only access". Ravelry's documentation allows that kind to call
the methods not marked as authenticated, which include pattern and yarn search.
Do not assume that OAuth client credentials authorize API reads.

`/api/integrations/ravelry/callback` is the application's callback path. For the
current server that is `https://stitchstud.io/api/integrations/ravelry/callback`.
The operator's setup shows the exact value to register for an installation, built
from its configured HTTPS address; other installations use their own.

Application secrets and member tokens stay server-side, using established secret
storage. Configuration must be possible in the app. Backups, settings exports,
logs and browser responses must not expose credentials. Members need connection
status, reconnect and disconnect controls; operators need a test-connection action.

The operator-provided API documentation also names the personal-library
endpoints for stage 3: `GET /people/{username}/library/search.json` to list a
member's library, and `POST /product_attachments/{id}/generate_download_link.json`
to download a file, which needs the `library-pdf` scope and is limited to 100
requests a day. Still unverified against Ravelry itself: whether a refresh
returns a new refresh token (both cases are handled), and how an authorization
is withdrawn. The documentation names no revocation endpoint. The
[API documentation](https://www.ravelry.com/api) redirects this development browser
to sign-in; the operator-provided excerpt establishes the authentication facts
above. Do not infer library permissions from `offline_access`, which provides
refresh access rather than authorizing every resource. A third-party OAuth 2.0
example is not sufficient evidence for this OAuth 2.1 flow.

## Implementation order

1. **Connection and metadata discovery.** Operator setup/test, bounded API
   client, allowlisted pattern/yarn results, attribution and friendly errors.
   Inspect an imported listing as metadata; do not turn its description into
   working instructions.
2. **Connect a member account.** Authorization-code flow with state and PKCE,
   session-bound single-use callbacks, the least required scopes, protected
   tokens, refresh and disconnect. Confirm Ravelry's exact protocol first.
3. **Choose and import a personal pattern.** Preview the selected library file,
   download only authorized files, preserve the original and source provenance,
   and enter the existing PDF/Markdown/editable-draft flow. Optional AI assistance
   follows the member's saved preference. A cancelled or interrupted import can
   recover without duplicate library items.
4. **Check the complete experience.** Phone and tablet first, reconnect/expired
   authorization, revoked downloads, source access, backup/restore and a 0.1.1
   upgrade. Preserve old projects and their pinned files.

Deliver each stage as a usable slice. Fixtures can verify the contracts before
credentials are configured; a real API check is a separate recorded result.
Do not publish or deploy this branch as part of preparing the plan.

## Stage 1 as built

An administrator opens **Settings, Server settings, Ravelry search**, enters the
username and password of a read-only Basic Auth app, tests the connection and
turns searching on. Members then see **Search Ravelry** on their Patterns page.
A search returns 20 patterns or yarns a page. Each result shows its name, its
designer or yarn company, whether a pattern is free, and a yarn's weight, yardage
and grams, with a link that opens it on Ravelry. No photos, notes or other fields
are passed on.

| Rule | Behaviour |
|---|---|
| Address | Fixed at `https://api.ravelry.com`; redirects are refused, so the password goes nowhere else |
| Answer size | At most 2 MiB from Ravelry; at most 64 KiB kept for one search |
| Kept results | Only the listed fields, never Ravelry's raw answer, encrypted (see Encryption). 15 minutes by default, 5 minutes to 24 hours, or 0 to keep nothing. These are the answers to the installation's own read-only password, the same for every member, so Ravelry's `private` alone does not stop them being kept, as its API documentation describes keeping answers and asking again with their ETag. `no-store` and `Vary: *` keep nothing. `no-cache` or a `max-age` of 0 keep an answer only to ask Ravelry again with its ETag before every reuse. `max-age`, `s-maxage`, `Age` and `Expires` can only make the time shorter. When Ravelry's instructions stop an answer being reused, the server log says which, naming only those instructions. A malformed `max-age`, `s-maxage` or `Age` (anything but ASCII digits) makes a page stale at once; very large values count as about 68 years before the operator's limit applies |
| Checking again | A stored ETag is sent back. A "not modified" answer with caching instructions of its own follows those, within the operator's limit; one without any keeps the earlier limit. Expired results are never shown when Ravelry fails |
| Limits | 1000 kept searches and about 16 MiB in all; at most four requests to Ravelry at once, and the same search is asked only once at a time |
| Slowing down | When Ravelry answers 429, every search waits for its `Retry-After`, in seconds or as a date, up to a week; a longer wait counts as a week, and an unreadable one as a minute. Saving the same password again keeps the wait; removing or replacing the credentials ends it |
| Every result | Rechecks that the member is still active and that searching is on with the same settings. Saving settings, removing the key or forgetting results makes earlier results unusable, including answers still on their way |
| Credentials | Encrypted with a key in `DATA_ROOT/.ravelry.key`; never shown again, logged, exported or backed up. A restored copy has searching off |
| Encryption | The key file holds 32 random bytes, readable by the app's user only. Separate keys are derived from it (HKDF-SHA256): the password is sealed with AES-256-GCM and bound to its username; each kept page is sealed with AES-256-GCM and bound to its entry and settings version; entries are named by an HMAC-SHA256 of the search, so the database does not show what anybody searched for. A lost or replaced key means entering the password again; kept pages are then asked for again |
| Search words | Sent in the body of a POST, so they are in no address, access log, proxy log or browser history. Answers say `Cache-Control: no-store` and the offline worker never keeps API answers |

Not in stage 1: member Ravelry accounts (OAuth 2.1), personal libraries, PDF
downloads and imports. No real Ravelry account was used in the automated checks;
a mocked Ravelry stood in for it.

## Stage 2 as built

An administrator opens **Settings, Server settings, Ravelry accounts for members**
and enters the OAuth 2.1 app's client ID and secret and the installation's
`https://` address. The page then shows the exact redirect URI to register with
Ravelry, with a copy button. A member opens **My Account, Connections**, chooses
**Connect Ravelry**, allows it on Ravelry's own page and comes back to the same
section, which says how it went. Stitch Studio never asks for a Ravelry password.
The section shows the connected Ravelry username, **Check the connection**,
**Connect again** when Ravelry needs it, and **Disconnect**.

| Rule | Behaviour |
|---|---|
| Authorization | Authorization code with S256 PKCE and a fresh verifier every time, scope `offline_access` only, client ID and secret in the Basic Authorization header at exchange and refresh, never in the body. Built with oauthlib 4.0.1 (BSD-3-Clause) |
| Callback | Its state is single-use and expires after ten minutes. It is bound to the member, their sign-in, its purpose, the setup's generation and the exact redirect URI. It is claimed atomically before Ravelry is asked, so a replayed, parallel or late answer connects nothing. Another member, another sign-in, a signed-out or disabled member, or a changed setup each end it. The answer is a 303 to `/#ravelry=<outcome>`, which the app takes out of the address at once, with `Referrer-Policy: no-referrer`, so the page it leads to is asked for without a Referer. The app's access log shows the callback without its query; a reverse proxy's own log needs the same (DEPLOYMENT.md, section 4) |
| Identity | Read from `current_user.json`; only the Ravelry id and username are kept. A later check that finds another Ravelry account asks the member to connect again |
| Token answers | Each field is checked before oauthlib reads it: string tokens without control characters, a bearer token type, a string scope, and a positive whole number of seconds. A lifetime Ravelry leaves out is the documented hour; a given one is used, at most an hour; one that is no duration (null, 0, negative, words, a fraction) is a broken answer, not an hour. A broken answer makes no connection at the callback |
| Tokens | Sealed with AES-256-GCM under keys derived from `DATA_ROOT/.ravelry.key`, bound to the member, the purpose and the setup's generation. They are never sent to the browser, logged, exported or backed up. A lost or replaced key means connecting again |
| Refresh | Shortly before the hour ends, one at a time per member, without retry loops. A new refresh token replaces the old one, and without one the old one is kept. Only Ravelry's own refusal (`invalid_grant`, `invalid_client`, `unauthorized_client`, `access_denied`, `invalid_scope`, `unsupported_grant_type`) asks the member to connect again. A busy, unreachable or garbled Ravelry, or an answer of the wrong shape, keeps the stored connection unchanged and says so; the server answers 409 with Ravelry's code, never the 502, 503 or 504 that mean this server could not be reached. A change made meanwhile is never overwritten |
| Setup changes | A different client ID, secret or address, or removing the setup, ends every connection and every authorization on its way. The administrator is asked first when members are connected |
| Admin preview | Shows whether a connection exists, not whose, and changes nothing |
| Storage | Database version 42 adds the setup, pending authorizations and connections. Connections have a purpose: only `normal` is written now; `library-pdf` is kept for stage 3's separate PDF token, so that it never replaces the normal one. Deleting an account deletes its rows; backups, copies and restores drop the secret, the pending authorizations and the connections |
| Disconnect | Erases the connection here. Ravelry may still list the app as allowed; the member can remove it there |

No real Ravelry account was used in the automated checks. An invented Ravelry
stood in for the server's token and identity requests, and a browser route for
Ravelry's authorization page. A real authorization by the owner is still to come.
The refresh lock holds within one process, and Stitch Studio always runs as one.

### Ravelry content through a member's own connection

A member who has connected sees Ravelry on Social, in Community and in **Search
Ravelry** through their own account. The read-only Basic Auth app of stage 1 is
optional: it is only used for members who have not connected. With only the
OAuth 2.1 app set up, connected members see Ravelry and the others do not.

| Rule | Behaviour |
|---|---|
| Which way | A usable connection asks Ravelry with that member's own access token. Without one, the read-only app is used if it is set up. A connection that has to be made again never falls back to the read-only app: the page says **Connect again** and opens **My Account, Connections**. An admin preview always uses the read-only app, never the member's token |
| What is shown | Exactly the fields of stage 1, from the same projection. Nothing one member's request brings back is shown to anybody else |
| Token refused | When Ravelry refuses the access token (401), it is renewed once and asked again. A second refusal asks the member to connect again. Ravelry refusing one item (403, 404) or failing (5xx) leaves the connection as it is |
| Kept answers | In the connection's own encrypted partition, never in the shared one: sealed with AES-256-GCM, bound to the connection, the entry, the setup's generation and the search settings' version, and named by an HMAC-SHA256 under a key of its own. The operator's time limit, 0 included, the caching instructions and ETag rules of stage 1 hold. An expired answer is never shown when Ravelry fails |
| Ending | Disconnecting, connecting again, Ravelry ending the authorization, a changed OAuth setup, changed or removed search settings, forgetting results, deleting the account and restoring a copy each delete the connection's kept answers. An answer still on its way when the connection ends, goes or is replaced, or the account is turned off, is not shown and not kept: the member is asked to connect again or to try again. One still on its way when only the search settings change or are cleared is shown and not kept. A Social or Community list comes from one connection: if it changes while the list is put together, none of it is shown. A key that cannot seal or name a kept answer is a lost key: the member connects again and nothing is written |
| Limits | 200 kept answers and 2 MiB for one connection, 5000 and 64 MiB for all members together, oldest and expired first. A `Retry-After` from Ravelry holds for that connection only. The four requests to Ravelry at once are for the whole server |
| Storage | Database version 43 adds the kept answers and the waits. Both go with their connection; backups, copies and restores keep neither |

An invented Ravelry stood in for these requests in the automated checks.

### My Library, Social and My Studio

Signing in opens **My Library** unless the member chose another start page in
**Settings, Menu**. The places are always in this order: My Library, Social,
My Studio and My Account on a computer; My Library, Social, My Studio and Menu
on a phone, where the Menu lists the same four first.

| Place | What it holds |
|---|---|
| My Library | One's own patterns, **Shared** and Community patterns. Shared shows what others shared with the member and what the member shared, and **Share** opens a chooser of the member's own patterns and stash items before the usual share form. One button sets the card size: each press moves to the next size, and the choice is kept per member on this device |
| Social | The posts, what was called Home before. **Feed**, **Following** and **My posts**, each newest first, most liked first or oldest first, a page at a time in every order. **Trending** lists up to five posts the member may see that were liked or answered in the last seven days, among the 200 newest, with the same audience, block and hold rules as the feed. It stands beside the posts on a wide screen; on a narrow one a **Trending** button in the feed's bar opens it. People to follow are found from Trending. Further pages load by themselves as the end of the feed comes into view: at most three in a row without the reader scrolling, then **Show more**. A page that failed is asked once more by itself, after the wait Ravelry or the server asked for, then **Try now** |
| My Studio | Projects, the stash and the tools, with the member's own reminders and shopping list beside the projects. **Continue** opens the latest project that is not finished, also when Projects is hidden in the menu, and hides or shows nothing |

With a Ravelry connection, Trending also lists the five patterns with the most
Ravelry favourites among the Ravelry patterns shown, and Following shows what the
member's own Ravelry friends did in Ravelry's last 30 days: added a project,
stash or handspun photo, queued a pattern or added a favourite. It shows the
friend's username, what kind of thing it was, its title and when, with a link to
the friend's Ravelry page. Photos, notes and other addresses stay on Ravelry. It
is asked under the username Ravelry confirmed for that connection, with that
member's own token, and kept only in that connection's sealed partition. Members
without a connection, and the read-only app, never ask for it.

| Rule | Behaviour |
|---|---|
| Start page | Database version 44 adds My Library as a start page and makes it the default. Saved **Continue where I left off** choices become My Library, because the old default could not be told apart from a choice; anybody can choose it again. The start page is where signing in, a new tab or a window opened from the app opens; a reload in the same tab, or the browser bringing that tab back, goes back to where one was. A place the server has not heard of yet only counts for someone who chose Continue where I left off |
| Older links | A saved place or link to the old Shared page opens My Library, Shared |
| Ordering | Most liked is by likes, then the newer post. A page's place in each order is kept in its own cursor, so no post is shown twice or skipped while reading on |
| Trending, public | Guests get the same list from the public posts only, with `Cache-Control: no-store` |

The friends activity request follows Ravelry's API documentation. Like the rest of
stage 2 it was checked against an invented Ravelry only; no real Ravelry account
was used.

### Pattern details and photos

Opening a Ravelry pattern on Social or from Trending shows its details in Stitch
Studio, with **Open on Ravelry** beside them. The details are asked for only when
the dialog opens, one request for that one pattern.

| Rule | Behaviour |
|---|---|
| Facts | Designer, craft, publication day, price or Free, yarn weight, gauge, yardage, sizes and favourites, each only when Ravelry gives it in the documented shape. Anybody who may see Ravelry here gets these |
| Description | Only through the member's own connection: up to 6000 characters of plain text. Markup, scripts, styles and links are left out |
| Photos | Only through the viewer's own live connection: up to six, each with the credit Ravelry gives it. The browser asks Stitch Studio for photo N of that pattern; the server takes the address only from that pattern's details as the member's connection gives them now, asked again first when out of date |
| Image hosts | Only `images4-a`, `images4-b`, `images4-d` and `images4-f.ravelrycache.com`, over HTTPS on port 443. A photo elsewhere is left out and only its host name is logged. This is a reviewed, deliberately short list; some real photos may not show |
| Fetching | No redirects, no credentials, cookie or Referer to the image host. The host's address is checked to be public at the very connection made; TLS is verified for its name. Five seconds, 3 MiB and two downloads at once |
| What is served | JPEG, PNG or WebP by its own bytes, at most 2000 by 2000 pixels, decoded and written anew without its embedded data, `Cache-Control: private, no-store`. Nothing is kept on the server, and photos are never in offline copies |
| Ending | A connection that ends, changes or has to be made again while a photo comes gets nothing of it. A preview never shows photos |

An invented Ravelry and invented image hosts stood in for these requests in the
automated checks.

## Stage 3 as built: PDFs from a member's own library

A connected member opens **My Library, Ravelry library PDFs**. It lists the PDFs in
their own Ravelry library, 24 a page, with covers. **Files** shows a pattern's
files. Importing needs a second, separate permission. **Allow PDF downloads** asks
Ravelry for `offline_access library-pdf` on Ravelry's own page. Connections shows
that permission, with **Allow again** and **Remove PDF downloads**. **Import** on a
PDF brings that one file into the member's import queue. There they review it as
any upload and save it to My Library. The original PDF is kept and opens in the
reader. Nothing makes a project, post, share or AI request by itself.

| Rule | Behaviour |
|---|---|
| Whose library | Only the member's own: the list is asked under the username Ravelry verified for their connection. A volume's files are asked only for a volume that their own library page lists. No username, address or other member's library comes from the browser |
| PDF permission | A connection row of its own (`library-pdf`), for the same Ravelry person as the ordinary connection. A refused, expired or narrowed PDF token ends only that permission, and the ordinary connection carries on. A new ordinary connection, disconnect, account removal or a new OAuth setup ends it |
| Download links | Asked for only when the member presses Import on one file, never for a card, a list or a check. The address Ravelry gives is used once in memory. It is never logged, kept, answered, cached or written into provenance. When Ravelry asks to wait (429), that wait is kept for the PDF permission alone, and no link is asked for until it ends |
| Download host | Only `pdf.ravelrycache.com`, exactly, over HTTPS on port 443. It was reviewed from the host name a real member's import named. Any other host is refused, and only its name is logged |
| Fetching | The photo transport's checks: one lookup, a public address checked at the very connection, verified TLS for the name, no redirects, no credentials, cookie or Referer. One 120-second deadline and two downloads at once for the server. `application/pdf` only, which the bytes must confirm (`%PDF-`, then the PDF reader), at most the upload limit. The file on its way is readable by the server's user only and removed when the download ends or the server starts |
| One import, once | The device names each import. Asking again after a lost answer gives the same import, and the same file is never downloaded twice while it waits or is in the library. An import is recorded before Ravelry is asked anything, so its status and Cancel work from the start. Cancel stops it before a download link, during the download or before it waits. The page follows a running import for up to three minutes, then offers **Check again**, which never starts a second download |
| Staying private | An imported pattern carries a permanent private origin (`pattern_provider_origins`), kept in exports, backups and copies and following the pattern into the library. Sharing, remixing and Community publication refuse it. A source name typed by hand never makes a pattern one of these |
| Storage | Database version 45 adds `ravelry_library_imports` (no token or address; dropped from copies of the data) and `pattern_provider_origins`. Earlier records are untouched, and a failed or interrupted upgrade leaves version 44 as it was |
| Preview | An administrator's preview of a member lists nothing and imports nothing |

An invented Ravelry, an invented download host and a local TLS host stood in for
these requests in the automated checks. A real member's import through Ravelry
was used to learn the download host.

## Sign-in names in any case

A Stitch Studio username now signs in whatever its case: `Admin`, `admin` and
`ADMIN` are one account. The account keeps the spelling it was made with, and
its ID, password, two-step check, admission and being turned off are unchanged.
Passwords stay case-sensitive. A Ravelry connection is not a way to sign in.

| Rule | Behaviour |
|---|---|
| Which names are one | Unicode's canonical caseless match: NFD, full case folding, then NFC for the stored key. `Straße` is `STRASSE`, a final `ς` is `σ`, the ligature `ﬁ` is `fi`, and an `é` typed as one character or as `e` with an accent is one name. Nothing else is folded: full-width `Ａ` stays apart from `A`, `²` from `2`, and spaces inside a name count |
| Making accounts | Setup, an administrator's new account, registering and joining by mail all refuse a name that differs from an existing one only in case. Registering for oneself still also refuses lookalikes, as before. An invitation for one name is still used with exactly that spelling |
| Who decides | Database version 46 stores each account's key (`users.username_key`) under a unique index, so of two accounts made at the same time only one gets the name. A trigger refuses an account without a key |
| Upgrade | Version 46 gives every account its key. If two accounts already share a name in different cases, it refuses to upgrade and says how many, naming nobody, and version 45 stays as it was. Which account keeps the name is for an administrator to decide |
| Elsewhere | The attempt limit, sharing by username and the reset-password command use the same key |

## Notes, Preferences and pictures

| Change | Behaviour |
|---|---|
| Notes and links while reading | A member's private notes on a pattern (database version 40) can be opened while reading it, from **Notes and links**. An address written plainly in the notes as `http://` or `https://` becomes a link that opens in a new tab. Nothing is fetched for a link, and the notes themselves are not changed |
| Patterns in projects | A project can pin further patterns (database version 41), each with its own reading place |
| Preferences | **Settings, Preferences** holds the menu, the start page and the reading size. My Library, Social, My Studio, the account, Settings and signing out are always in the menu |
| Pattern Editor | My Studio's heading offers the Pattern Editor: write a new pattern, import one, or choose one of one's own patterns to edit. It only shows the ways into the existing forms; opening it makes nothing |
| Gravatar picture | Database version 47 adds a choice under **My Account, Profile**, off by default, to show the Gravatar picture of the member's confirmed email address until they add a picture of their own. The server, not the browser, asks Gravatar with an identifier made from that address, and only pictures rated G are used. The redrawn picture is kept in memory only and used for up to a day. It stops being used when the choice is turned off, the address changes, the member adds their own picture or deletes their profile. Backups keep the choice, never the picture |

## Focused coverage

The existing sharing/privacy tests exercise local identities and file rights.
They do not cover a second service's identity or its metadata/content boundary.
Add the smallest server cases that demonstrate those distinct failures:

- A general result accidentally includes a photo URL, long note or private field.
- One member receives another member's API response, token or downloaded file.
- A stale, replayed or account-switched OAuth callback connects the wrong account,
  or a shorter-lived PDF token replaces the member's ordinary token.
- A redirect forwards credentials or downloads from an unapproved destination.
- A lost import response creates duplicates, or disconnect leaves a cached route
  serving content that now requires authorization.
- Source provenance disappears through copies, native drafts, exports or shares.

Extend the existing import/browser scenarios for selecting a library PDF and
returning to reading/editing. Reuse the existing backup and upgrade checks for
new persisted records. Do not multiply every permission case across all browsers
or repeat unchanged full release runs for each small correction.

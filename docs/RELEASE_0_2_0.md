# 0.2.0: Bring your Ravelry library into Stitch Studio

Status: development, 2026-12-21. Stage 1 (operator setup and metadata search)
is implemented on this branch and waiting for review; see
[Stage 1 as built](#stage-1-as-built). Member accounts and PDF import are not
implemented yet.
The starting point is released 0.1.1, commit
`3a4072434a0830d3d52c19d4e822388c764ea4cd`. Development is on
`feature/0.2.0-ravelry`, with version `0.2.0-dev.1`.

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

Reserve `/api/integrations/ravelry/callback` as the application's callback path.
For the current server that would be
`https://stitchstud.io/api/integrations/ravelry/callback`. This is a planned route,
not a working connection yet. Register that exact value for this installation;
other installations use their own configured HTTPS origin.

Application secrets and member tokens stay server-side, using established secret
storage. Configuration must be possible in the app. Backups, settings exports,
logs and browser responses must not expose credentials. Members need connection
status, reconnect and disconnect controls; operators need a test-connection action.

The remaining provider details to verify are the resource scopes, refresh-token
rotation/revocation behavior, and personal-library/download endpoints. The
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

Not in this stage: member Ravelry accounts (OAuth 2.1), personal libraries, PDF
downloads and imports. No real Ravelry account was used in the automated checks;
a mocked Ravelry stood in for it.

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

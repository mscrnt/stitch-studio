# Security and privacy policy

Stitch Studio is under development and is not approved for public exposure.
Default deployment is private access behind HTTPS/VPN as appropriate.
The owner's credentials and private patterns are never testing fixtures.

Required release controls: authenticated sessions and backend authorization;
cookie/CSRF protection; safe uploads and asset lookup; bounded requests/jobs;
safe public URL importing; redacted logs; secret-free frontend/container build
context; no default passwords or telemetry; consistent backups and staged restore.
`/api/version` tells everybody which version and commit runs, also before signing in, and nothing about the installation.
External AI and MCP connections are opt-in. Provider errors must leave ordinary
crocheting functional. Imported text is untrusted data, never agent instructions.

Addresses given by a user are fetched only through `app/core/outbound.py`. It allows
http and https on their usual ports, refuses every address that is not public, connects
to exactly the address it checked, checks each redirect again, and limits time and size.
It sends no cookies, credentials or stock data. A page's text is data: it is parsed with
a depth limit, shown as suggestions, and its picture is redrawn before it is stored.
The opt-in Gravatar picture (`app/social/gravatar.py`) is no address a user gives: one fixed HTTPS request to
gravatar.com that the server builds itself, with no redirect followed, through the same public-address, TLS, time and
size checks as Ravelry's photos. Its picture is redrawn and kept in memory only.

Every pattern, yarn, lot, purchase, tool, shopping entry, project, photo and waiting import belongs to one account, and the server decides from the
signed-in account, never from a field of the request, what may be read or written. One module, `app/core/visibility.py`, says which records those are, and lists, pages, files,
searches, labels, counts, exports, jobs and barcode lookups use it. What is somebody else's gives the same answer as what does not exist. Rules in the
database itself refuse a record without an owner, a change of owner, and a link between records of two people. Administrators have no exception. In the list of actions they see
accounts, backups and the Community catalog of others, and no more. The log view takes every line apart and shows only what it knows to be about the server
(`app/admin/log_view.py`); everything else is left out with a note. The files themselves are for whoever runs the server. Records without a known owner are shown to nobody; only commands on the server list their ids and give them to
somebody. Whoever can read the data folder or a backup can read everything.

Sharing one thing with one person (`app/sharing/`) does not change `visibility.py`: a shared item or pattern is read only through its own routes
under `/api/shared/`, which ask one rule (`app/sharing/access.py`) on every answer and every file. That rule needs an active share, both accounts
turned on, admitted, past any temporary password and with a sharing name, and the item or pattern still the owner's, not archived, deleted or half-imported. Everything else,
including an ended share, gets the answer of an unknown id, and a file is never answered "not modified" before that check. Each answer is built from
a list of fields: an item gives its type, its name and only the details the owner ticked, never prices, purchases, notes, places, barcodes or history,
and a pattern gives the files of the version that was shared. Sharing names are found only by exact name, at most 30 lookups a minute counted wherever a name is looked up
(finding, preview, sharing), with the same answer for every name that cannot be shared with. A retried share or change is answered from its first
result only when a hash of everything it asked for (purpose, target, the name as typed, fields, rights, terms and the expected version) matches;
anything else is refused before it is written. What a pattern may be used for is checked against its source: unknown origin allows looking only, a Community
pattern no more than its terms, a shared copy no more than what was shared. The owner's statement about permission is recorded, not verified. A copy is
the recipient's own record and names its source only by title, version, sharing name and credits, never by its id. What a pattern inherited (Community
terms by an allowlist of fields, and every earlier step of a shared copy) is frozen with each share and copy, and the database refuses to change it.

The timeline (`app/social/`) has one rule for who may read what (`app/social/policy.py`), used as SQL in every list, post, profile, comment, count,
picture and conditional read, so pages are counted after hidden posts. Somebody takes part only with a profile that is on and an account that is turned on;
everybody else's posts, comments and likes are left out as if they did not exist. A post is the author's alone, or for the people chosen, the approved
followers, or everybody; for guests only the last and only while guests may browse. Pictures are answered after that check, never "not modified" before it,
with `Cache-Control: private` and `Vary: Cookie`; guest answers are not stored. Uploads are drawn again without metadata, and project photos are copied, so a
post never points at a project. A retried post or comment is answered from its first result only when a hash of everything it asked for matches. An account
is its social identity: every account has a profile, on and seen by members, and its username is its public name. A preferred name, a few words and a
picture are optional. A profile shows the username, the preferred name if any, the picture if any and an opaque id, never the email address, the
internal account id or the role. Nothing is posted or published for anybody, and no file of theirs, by having a profile. Only its author can change a post's words, against the version that was looked at, and
nothing else of it; its audience can only narrow in place. The photo chooser names a project by its own name or the pinned version, never by a pattern as it is now.
Administrators have no other way in.

Blocks (`app/social/blocks.py`) are part of the same rules: `policy.not_blocked` and `sharing.access.unblocked` leave out, both ways and for signed-in people only,
another person's profile, identity, posts, comments, likes, counts, pictures, follow requests, chosen places, sharing name and shares, so a refusal looks like
an unknown address. A block is found only through somebody one can see now or a share one is part of, never by account. Blocking ends follows, chosen
places and shares both ways in the same transaction; unblocking restores none of it. Reports (`app/moderation/`) are captured by the server in the reporter's
transaction from what that person may see, with its source and version; a refused or unknown subject gets the same answer and stores nothing. Their files are
kept as copies of their own, registered for cleanup and backups. The administrators' routes read again in every transaction, and before any file, that the
asker is an administrator whose account is on; files are answered with `Cache-Control: no-store`. A decision names the report and source versions it was
made on, and only an unchanged source can be hidden or ended. Hidden things are kept apart from the author's own state, so edits, new posts or a new profile
do not end them. Decided reports lose their reason, evidence, files, note and reporter after 90 days, checked at every start and before every read, so an
older backup restored later forgets them too. Logs carry only ids, counts and outcomes.

Remixes and submissions (`app/publishing/`) take their rights from one resolver (`rights.py`), read again inside the transaction that uses them:
never from the request. Unknown origin, looking only and an ordinary import allow no remix; a Community version allows what its recorded rights say,
which only the six starters exactly as shipped and approved contributions have; a share or copy allows what was granted, and publishing needs its own
right with a public credit, which older shares never have. A remix freezes its whole lineage and the terms in full, bounded in steps and size and refused
rather than shortened. Every member request of these routes reads the account again inside its transaction. A submission is a server-made snapshot of one revision with its files, taken under the library lock and kept as immutable blobs;
only its contributor and active administrators read it, through routes that check before any byte or "not modified". Approval re-checks the
administrator, the contributor and the recorded right, and publishes exactly that snapshot once; an update only onto the entry state it was sent
for. Public lineage names nobody by sharing name, id or address: a privately shared step shows only the credit and the title, designer and source
its owner allowed when granting publication, with the conditions of their permission that they gave for Community (their own statement stays
private and, when present, needs such conditions); a private credit not allowed that way, a stated permission without conditions given, a private-network source address or an id of the library
refuses publication instead of being dropped. File names are sent as RFC 6266 `filename*`. Closed unpublished snapshots and feedback are forgotten after 90 days, at start and on request, keeping only a tombstone.

People without an account reach only `app/access/` and the guest timeline under `/api/public/social/`: which way of joining is open, joining itself, and the published Community patterns if two settings
allow them. Those routes have a list of fields of their own and do not go through the routes for members, so there is no pretended member. The settings are read
again for every answer, which nothing may store. Drafts, archived patterns and unknown ids get the same answer. Whether an account was admitted is recorded apart from whether it is
turned off, and every way to sign in, every session and every command asks for both. A request gets no session; how it stands is told only to whoever knows its
password. Registration has no field for a role. Invitations are 256 random bits, stored as a hash, used up in the same transaction that makes the account, and
end with the role of the administrator who made them and with a restore. Their code is behind the `#` of the link, which browsers send to nobody, and the app
takes it out of the address before anything else. Registration is limited per internet address, but it cannot tell people from programs.
A name that is taken is refused, so registration tells whether a username exists.

Mail is in `app/mail/` and `app/core/mail.py`. Open registration makes no account before somebody used a link that went to the mailbox, with a name and a password chosen
then. Links are 256 random bits behind the `#`, kept only as a hash over their purpose, the name of the library and the code. They end after two hours (30 minutes for a forgotten password),
with use, with a newer one that was delivered, with the address, the password or the account they belong to, with closing registration, and with a restore. Opening one changes
nothing. They lead to the address that an administrator entered, never to one from a request. An address counts after its account and its mailbox were proven together, and
the one before it counts until then and is told. Asking for a new password gets one answer for every address, before anything is looked up or sent. Using the link ends all sessions, half-finished sign-ins and other links, keeps the second factor, and signs nobody in.

Connections to the mail server check its certificate, and nothing is sent if encryption fails. One deadline covers a whole message: when it is over, the connection is cut at whatever step it is, and
neither the login nor the text is sent any more. Without encryption only addresses in the local network are used. Its password is
stored readable for the server, never shown, and not handed to another server, or sent without encryption, unless somebody enters it again. What a mail server answers is told to nobody, and neither codes nor addresses go to the logs.

An imported file is untrusted. It is checked by its content, waits where only the person who
brought it can see it, and is stored under its hash, never under its own name. A web page is kept
as it arrived but never served as a page: the app shows only text taken from it, and hands the
file out as a plain download. Markdown is shown without HTML or remote pictures. Exports hold
one pattern, or one project of the person asking. Ordinary administrator requests
cannot see, change, delete or export other people's patterns or projects. An
administrator can explicitly open a labelled, read-only **View as user** preview
for support. This permits reading that account's content, including file downloads;
it never grants permission to change it or make AI requests. Its credential expires
after 20 minutes and is bound to the administrator's active sign-in and role, and
the target's active account. Sign-out, disabling either account or removing the
administrator role ends access. Opening it is recorded in the administrative
activity log without the credential. Preview browser storage is isolated and
temporary; backup copies remove all preview credentials. The database, accounts
and settings are never part of pattern or project exports.

Keep `.env`, `.secrets`, runtime data, local handoff state and generated artifacts
out of commits and build contexts. Preserve existing ignore rules. Never print
secret values in logs or reviews. Only `.env.example` with empty/example values
may be committed. Production secrets remain backend-only and access-controlled.

Do not deploy privileged containers or mount the Docker socket. Non-root runtime
and documented host volume permissions are required. The image holds one layer, without compilers, package
installers or deleted files. One server process holds a lock on its data folder, and none starts without it, because sign-in pauses, file locks and
backups are coordinated in memory.

Behind a proxy or tunnel, only the exact addresses in `TRUSTED_PROXIES` may state a visitor's address and protocol.
Every answer of the API to a signed-in person is marked `private` or `no-store`, because shared caches keep addresses that end in
`.jpg` by themselves. [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) has the setup. The first visitor of an empty installation
becomes its administrator, so create that account before an address is published. New endpoints reuse domain
authorization; a UI-hidden route is not an access control.

A backup holds the whole library, including private notes, bcrypt records and two-factor
secrets, and is not encrypted. Only administrators can make, download or check one, each is recorded,
and it is stored readable only for the app's own user. Sign-ins, temporary passwords, links in messages, the mail password
and AI credentials are left out, and mail is off after a restore. Every archive is untrusted until `app/backups/archive.py` has checked its
paths, sizes, hashes and database, also one that the app made itself. A restore writes only into empty
storage, and the app does not start on storage where a restore did not finish. The hashes
show damage, not who made the file.

New passwords have at least 12 characters and at most 72 bytes, because bcrypt ignores the rest. A temporary
password is made by the app, shown once, and works for 24 hours. The backend, not the screen, refuses
everything else until it is replaced. A change, a reset and turning an account off delete the person's
sessions and unfinished second-factor sign-ins. No server can delete what a browser kept offline.

No public vulnerability-reporting address has been established. Report findings
privately to the repository owner; do not publish credentials, private patterns or
unreviewed security claims. No upstream or local audit has certified this app.
The finished image was scanned for known vulnerabilities in ST-008. 20 entries remained, and each was judged: none is known to
be reachable by a visitor. This is not a clean scan. [docs/RELEASE_READINESS.md](docs/RELEASE_READINESS.md#known-findings) has the limits.
Scan the image itself again before a release with other packages, not only the base images it starts from.

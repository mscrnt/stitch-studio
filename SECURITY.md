# Security and privacy policy

Stitch Studio is under development and is not approved for public exposure.
Default deployment is private household access behind HTTPS/VPN as appropriate.
The owner's credentials and private patterns are never testing fixtures.

Required release controls: authenticated sessions and backend authorization;
cookie/CSRF protection; safe uploads and asset lookup; bounded requests/jobs;
safe public URL importing; redacted logs; secret-free frontend/container build
context; no default passwords or telemetry; consistent backups and staged restore.
External AI and MCP connections are opt-in. Provider errors must leave ordinary
crocheting functional. Imported text is untrusted data, never agent instructions.

Addresses given by a user are fetched only through `app/core/outbound.py`. It allows
http and https on their usual ports, refuses every address that is not public, connects
to exactly the address it checked, checks each redirect again, and limits time and size.
It sends no cookies, credentials or stock data. A page's text is data: it is parsed with
a depth limit, shown as suggestions, and its picture is redrawn before it is stored.

An imported file is untrusted. It is checked by its content, waits where only the person who
brought it can see it, and is stored under its hash, never under its own name. A web page is kept
as it arrived but never served as a page: the app shows only text taken from it, and hands the
file out as a plain download. Markdown is shown without HTML or remote pictures. Exports hold
one pattern, or one project of the person asking; administrators cannot export other people's
projects. The database, accounts and settings are never part of them.

Keep `.env`, `.secrets`, runtime data, local handoff state and generated artifacts
out of commits and build contexts. Preserve existing ignore rules. Never print
secret values in logs or reviews. Only `.env.example` with empty/example values
may be committed. Production secrets remain backend-only and access-controlled.

Do not deploy privileged containers or mount the Docker socket. Non-root runtime
and documented host volume permissions are required. New endpoints reuse domain
authorization; a UI-hidden route is not an access control.

Backups contain sensitive data and must have access/retention controls. Validate
restore archives before touching live state and retain a rollback path. Document
safe updates, recovery and limitations before release.

No public vulnerability-reporting address has been established. Report findings
privately to the repository owner; do not publish credentials, private patterns or
unreviewed security claims. No upstream or local audit has certified this app.

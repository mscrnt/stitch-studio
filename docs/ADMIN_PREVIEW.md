# View as user

In User Management, open Manage for an active account and choose View as user.
The preview opens in a separate tab with that person's theme, navigation and
private content. Its banner stays visible, with a return button. The normal
administrator tab and the person's own sign-ins remain unchanged.

This is an explicit support permission. Ordinary administrator requests still
receive the normal ownership refusal for another person's resources. Opening a
preview is recorded in the administrative activity log with actor, target and
expiry, without the credential or pattern content.

The server allows reads and file downloads in the preview, and refuses writes,
sign-in changes, provider requests and legacy GET-based 2FA setup before those
handlers run. Grants expire after 20 minutes, and every request rechecks both
accounts plus the parent's administrator role, active sign-in and expiry.
Backup copies remove grants even with SQLite foreign-key cascading off.

The file-like `/admin-preview.html` entry bypasses older service workers' cached
SPA shell and is served without caching. The credential arrives in a fragment,
which the app removes immediately, and is held only in that tab's session
storage. Normal local/session storage is replaced by isolated in-memory storage
within this view. A separate temporary IndexedDB database and BroadcastChannel
keep previews apart from real drafts, queues, timers and kept projects. Leaving
the page attempts to remove that temporary database. The preview does not
register or update a service worker. It needs a connection.

Phone and iPad sizing remain part of the owner walkthrough. Desktop emulation
does not verify physical touch gestures, Safari installation or device storage.

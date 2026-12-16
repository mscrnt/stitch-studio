# Stitch Studio

A private, self-hosted crochet studio: keep your patterns, start projects and
count rounds. It runs as one container with one SQLite database, and needs no
cloud account, AI service or GPU.

**Status: foundation, projects, offline use and stash (ST-001 to ST-004A), in development.** Not yet released, not
deployed, and not approved for public exposure. See [limitations](#current-limitations).

## Run it

Requires Docker with Compose. The defaults need no configuration:

```sh
docker compose up -d --build --wait
```

Open <http://127.0.0.1:8080>. The first visit asks you to create the owner
account; there is no default login. The owner password needs
at least 12 characters.

To change the port, address or storage, copy `.env.example` to `.env` and edit
it. By default the app is reachable only from the same computer; set
`STITCH_BIND=0.0.0.0` to use it from a phone on your home network. Offline use on
a phone, and scanning with its camera, also need [https](#use-without-a-connection).

| Task | Command |
|---|---|
| Follow the logs | `docker compose logs -f` |
| Stop, keeping all data | `docker compose down` |
| Reset a lost password | `docker compose exec app python -m app.cli reset-password <username>` |

`docker compose down -v` deletes the data volume, including every pattern.

### Storage and permissions

Everything persistent is under `/data`: `recipes.db`, `recipes/` (original
files), `revisions/` (the pattern versions that projects keep), `backups/`
(databases saved before an upgrade), `stock/` (pictures in the stash), `yarns/`,
`branding/` and `logs/`. The rest of the container is read-only.

The process runs as UID:GID `99:100` (Unraid's `nobody:users`) from the start.
It never runs as root and never changes file ownership. A Docker volume works
as is. A host folder must already belong to the configured user:

```sh
sudo mkdir -p /path/to/stitch-data
sudo chown 99:100 /path/to/stitch-data     # match STITCH_UID:STITCH_GID
```

If it does not, the container stops and prints the `chown` command to run.

### Upgrades and recovery

Before a new version changes the database, it saves a complete copy as
`/data/backups/`, for example `before-v0002-<time>.db`. All database changes of a start are then
made together. If any of them fails, or the computer stops halfway, none of them
remain: the database keeps its old structure and records, the container stops
and the log says why. Solve the problem and start again. Never delete
`recipes.db-wal` or `recipes.db-shm`; they can hold your newest records.

To go back to an older version, stop the app, list the copies, save the current
database and put the copy from before the upgrade in its place. Then start the
older version. Everything recorded since the upgrade stays only in `replaced.db`:

```sh
docker compose stop
docker compose run --rm --entrypoint ls app /data/backups
docker compose run --rm --entrypoint python app -c \
  "import sqlite3; sqlite3.connect('file:/data/recipes.db?mode=rw', uri=True).backup(sqlite3.connect('/data/backups/replaced.db'))"
docker compose run --rm --entrypoint python app -c \
  "import sqlite3; sqlite3.connect('file:/data/backups/<copy>?mode=rw', uri=True).backup(sqlite3.connect('/data/recipes.db'))"
```

These copies hold only the database, not the pattern files, so they are not a backup.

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
  cannot open them. On the pattern page, an administrator sees everyone's project
  names, dates and ratings, and can finish, edit or delete them.
- A pattern cannot be deleted while it has projects.

The counters under Tools are general ones and belong to no project.

Counts and notes kept per pattern by an earlier version move to the project they
clearly belong to. When that is unclear, nothing is guessed: the project offers
them, and you decide.

## Stash, materials and shopping

The stash under **Inventory** belongs to the household: yarn, hooks and tools, and
supplies such as stuffing or safety eyes. Each dye lot is its own entry, with its
amount in skeins, grams, metres or pieces.

- **Holding is not using.** A project can hold yarn. It is then still in the house, but
  not available to others. Recording use takes it out of the stash, and you can give back
  what is left over. Finishing or deleting a project releases what it still holds.
- **Nothing disappears quietly.** Every change is a new line in the history and can be
  undone with another line. More than there is, or than others left free, is refused.
  A change sent twice after a lost answer counts once.
- **Others see amounts, not your project.** The household sees how much is held and used.
  Only you see for which project, and only you can change it.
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
and the project opens without a connection: pages, counters, undo and redo, notes
and place. The rest of the app says that it needs a connection.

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
- **Offline copies are not a backup.** The browser can delete them when space runs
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
  else who signs in on that browser can see or send them.
- A new app version waits until you choose **Update now**, and keeps unsent changes.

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

- Patterns, files and all other personal data require signing in. Without it, only
  first-time setup, sign-in, sign-out, password-reset requests, the health check
  and the app's name and icons answer.
- The app makes no network connections on its own. Fonts and icons are bundled.
- A shop's page and picture are fetched only when you ask for them. The shop sees the
  server's internet address and the page you asked for, but no name, cookie or stock. Addresses
  inside your own network are refused.
- AI text recognition is off and hidden. `STITCH_AI_ENABLED=true` only reveals
  its settings; an administrator must still configure and enable a provider.
- Password-reset mail is sent only if an administrator configures SMTP.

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
expired sign-ins, signing out, full storage and app updates. The fourth checks barcodes and
shop links, with a film instead of a camera and a pretend shop on a closed network:

```sh
python scripts/smoke_compose.py --output smoke-output
python scripts/smoke_compose.py --suite stock --output smoke-output
python scripts/smoke_compose.py --suite offline --output smoke-output
python scripts/smoke_compose.py --suite scan --output smoke-output
```

## Current limitations

- Offline use covers projects you kept. Starting, renaming or finishing a project,
  adding counters, the pattern library and stock need a connection. It was tested in
  desktop Chromium, also at phone size, but not yet on real phones, in Safari or
  Firefox, or as an installed app.
- Undo and redo reach back over the 25 newest changes of a counter while offline.
- A browser that refuses to store anything can read and save notes online, but not count.
- Changes that storage refused exist only in their own window, and are not listed when
  you sign out in another.
- A project shows the pattern's pages. Drawings on the pages and recognised text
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
- Any signed-in household member can see, edit and delete every pattern. Finer
  permissions are ST-006.
- The ZIP export holds every user's data, so only administrators can make it. It is
  not a tested backup. Verified backup and restore is ST-006.
- The viewer substitutes Helvetica, Times and Courier when a PDF does not embed
  them. Symbol and ZapfDingbats are not supported, so a chart or key that relies
  on them may be wrong or blank. The original file is always kept intact.
- The 12-character minimum covers only the first owner account. Accounts an
  administrator adds, password changes and resets accept 8 (ST-006).
- Crochet wording is complete in English. The other five languages still use
  some knitting terms, and internal names (`recipes`, `KNITTING_*`) are unchanged.
- Unraid packaging is ST-007.

## Origin and license

Built on [Knitting Library](https://github.com/ZeetLex/knitting-library) by
Kjetil Ihrstad, used under the [MIT License](LICENSE). Every imported file is
listed with its source and hash in
[docs/upstream/import-manifest.json](docs/upstream/import-manifest.json):

```sh
python scripts/import_manifest.py check      # verify
python scripts/import_manifest.py refresh    # after editing an imported file
```

## Project documents

[Specification](docs/PROJECT_SPEC.md) · [Architecture](ARCHITECTURE.md) ·
[Roadmap](ROADMAP.md) · [Checkpoint](docs/PROJECT_STATE.md) ·
[Testing](TESTING.md) · [Security](SECURITY.md) ·
[Third-party licensing](THIRD_PARTY_LICENSES.md)

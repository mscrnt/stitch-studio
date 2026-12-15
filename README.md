# Stitch Studio

A private, self-hosted crochet studio: keep your patterns, start projects and
count rounds. It runs as one container with one SQLite database, and needs no
cloud account, AI service or GPU.

**Status: foundation and projects (ST-001, ST-002), in development.** Not yet released, not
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
`STITCH_BIND=0.0.0.0` to use it from a phone on your home network.

| Task | Command |
|---|---|
| Follow the logs | `docker compose logs -f` |
| Stop, keeping all data | `docker compose down` |
| Reset a lost password | `docker compose exec app python -m app.cli reset-password <username>` |

`docker compose down -v` deletes the data volume, including every pattern.

### Storage and permissions

Everything persistent is under `/data`: `recipes.db`, `recipes/` (original
files), `revisions/` (the pattern versions that projects keep), `backups/`
(databases saved before an upgrade), `yarns/`, `branding/` and `logs/`. The rest of the container is read-only.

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
`/data/backups/before-v0001-<time>.db`. All database changes of a start are then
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
- **Every count is recorded once.** Clicks that cannot be sent wait in the browser,
  show as unsaved and are sent again without counting twice. Undo and redo work per counter.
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

## Privacy

- Patterns, files and all other personal data require signing in. Without it, only
  first-time setup, sign-in, sign-out, password-reset requests, the health check
  and the app's name and icons answer.
- The app makes no network connections on its own. Fonts and icons are bundled.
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
throwaway storage and never reads your `.env`:

```sh
python scripts/smoke_compose.py --output smoke-output
```

## Current limitations

- Opening a project needs a connection to the server. Clicks and notes made during
  a short interruption are kept, but full offline use is ST-003. Signing out
  discards notes that were not saved yet.
- A project shows the pattern's pages. Drawings on the pages and recognised text
  stay with the pattern and are not part of the project's version.
- Starting a project does not touch your stock. Choose yarn afterwards with the gear
  button on the pattern page; reservations are ST-004.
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

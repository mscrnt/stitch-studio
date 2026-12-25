# Install, update and publish

For running Stitch Studio on an Unraid server or another Docker host. For a first look on your own
computer, the [README](../README.md#run-it) is enough.

**What was tested and what was not.** The commands and container options here were run on Docker Desktop
(linux/amd64) with disposable data. The template was checked against the source code of Unraid's Docker
page, not on an Unraid server. The proxy rules were checked with a pretend
proxy, not with a real one. No real server, proxy, DNS entry or phone was touched.

**Not the finished release.** Every person has their own patterns, projects and stash, and nothing is shared. Images from before
that was built (database version 7 and older) let everybody with an account see and change the patterns and the stash, so do not use them with real
data. An update from one of them needs [one more step](#records-without-an-owner).

Steps marked **(owner)** change a real server or what the internet can reach. Nobody should do them
without the owner's decision.

## 1. Get the image

GitHub builds the image from a commit on `main` for linux/amd64, runs the automatic checks on it, and publishes exactly that image at
`ghcr.io/mscrnt/stitch-studio`. For each one there is a [release](https://github.com/mscrnt/stitch-studio/releases) with the name
`image-` and the commit. It has the digest and the version in `image.json`, the list of what is inside, and the sources that belong to it.

| Name | Leads to |
|---|---|
| `ghcr.io/mscrnt/stitch-studio@sha256:…` | Always the same image. **Use this one on a server.** It is `pull` in `image.json` |
| `ghcr.io/mscrnt/stitch-studio:sha-COMMIT` | The image of that commit, with the full ID |
| `ghcr.io/mscrnt/stitch-studio:tested` | The newest one that passed the automatic checks. It changes, and it says nothing about phones or your server |
| `ghcr.io/mscrnt/stitch-studio:0.1.0` | A released version. **There is none yet.** [RELEASING.md](RELEASING.md) says how an image gets one |

```sh
IMAGE=ghcr.io/mscrnt/stitch-studio@sha256:DIGEST
docker pull $IMAGE
```

Which version runs is shown under **Settings → About**, and by `/api/version` without signing in.

If this asks for a sign-in, the package is still private, as every new one is. Its owner opens it on GitHub and chooses **Package settings →
Change visibility → Public**, once **(owner)**.

### Or build it yourself

Give every build a name of its own, so that the previous one stays available. `SOURCE_REVISION` is what the app will say about where it comes from:
the commit, or that there were changes after it.

```sh
VERSION=$(git rev-parse --short HEAD)
docker build --platform linux/amd64 --build-arg SOURCE_REVISION=$(python scripts/version.py source) -t stitch-studio:$VERSION .
docker save stitch-studio:$VERSION | gzip > stitch-studio-$VERSION.tar.gz
sha256sum stitch-studio-$VERSION.tar.gz > stitch-studio-$VERSION.tar.gz.sha256
```

Copy both files to the server. There, in their folder **(owner)**. The server does not know `VERSION` yet: write
what stands in the file's name.

```sh
VERSION=622524b
sha256sum -c stitch-studio-$VERSION.tar.gz.sha256
docker load -i stitch-studio-$VERSION.tar.gz
docker images stitch-studio
```

Keep the file until you are sure that you will not go back to this version. Two builds of one commit are
not identical: Alpine's packages are the newest on that day. `/licenses/inventory.tsv` in the image says
which ones it got.

**If you give an image to somebody else,** read [licenses/README.md](../licenses/README.md) first. It contains
programs under the GPL, and their source has to go with it. For an image from GitHub, that is the release of its commit. For a build of your own
you have to collect it.

## 2. Install

### On Unraid

1. Ask the server which ports are taken, and make a template for it with the digest of the image and a free port. `SERVER` is its address.
   The second command refuses a port that is taken, a tag instead of a digest, and a folder outside appdata:

   ```sh
   ssh root@SERVER 'ss -Htln; docker ps --format "{{.Ports}}"' > taken.txt
   python scripts/unraid_template.py --image $IMAGE --port 8480 --taken taken.txt --output my-stitch-studio.xml
   ```

2. Copy `my-stitch-studio.xml` to `/boot/config/plugins/dockerMan/templates-user/` on the server **(owner)**.
3. **Docker → Add Container → Template → stitch-studio**, look through it and press **Apply** **(owner)**. Unraid downloads the image
   and starts it in its ordinary bridge network. Nothing about other containers or networks changes.
4. Open `http://SERVER:8480` and create the administrator right away, before anybody else can reach it.

`python scripts/unraid_template.py --check FILE` says later whether a file from the server still is the template with other values only.
Unraid does not find updates for an image that is named by its digest. That is on purpose: [an update](#3-update-and-go-back) is a decision, with a backup
before it. The template in the repository itself names `:tested` and works as it is, but then **Update** in Unraid can bring another version.

An image that you built yourself and loaded needs one name only, and that name under **Repository**. Unraid looks at the first name of an
image, and would try to download one that it does not recognise.

| Setting | Meaning |
|---|---|
| Data | `/mnt/user/appdata/stitch-studio`. Unraid creates a missing folder for 99:100. Keep it on one pool, as is usual for appdata |
| `--user=99:100` under **Extra Parameters** | The user it really runs as. To change it, change this and the owner of the folder together. `PUID` and `PGID` do nothing |
| Time zone | Unraid passes its own. Do not add an empty `TZ` field: it would win, and mean UTC |
| Trusted proxies | Only for [section 4](#4-an-https-address) |
| `STITCH_GRAVATAR` | Not in the template: on unless a variable says `off`. On, the server asks Gravatar for members' random pictures, and for the Gravatar picture of an address when a member chooses it. Off, it asks Gravatar for nothing and shows members' first letters |

If the container stops again at once, read its log. It says what is wrong, for example which folder
belongs to somebody else. It never changes the owner of your files itself.

### With Compose, or with Docker alone

Compose builds the image itself, or uses the one named by `STITCH_IMAGE`. It never downloads one, so run `docker pull` first:

```sh
cp .env.example .env         # then edit it
docker compose up -d --wait
```

This is the same container without Compose. `IMAGE` is the name from section 1, `TZ` is your time zone,
and `127.0.0.1` means that only this computer can reach it:

```sh
IMAGE=ghcr.io/mscrnt/stitch-studio@sha256:DIGEST
docker run -d --name stitch-studio --restart unless-stopped \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -e TZ=America/Los_Angeles -p 127.0.0.1:8080:8080 -v stitch-data:/data \
  $IMAGE
```

| | Unraid template | Compose | Docker alone |
|---|---|---|---|
| Settings are in | The template form | `.env` | The command |
| User | Extra Parameters | `STITCH_UID`, `STITCH_GID` | `--user` |
| Reachable from | The home network | This computer, until `STITCH_BIND` says otherwise | As written in `-p` |
| Data | A folder | A volume, or a folder with `STITCH_DATA` | As written in `-v` |
| Builds the image | No | Yes | No |

### Logs, health and stopping

```sh
docker logs --tail 50 stitch-studio
docker inspect -f '{{.State.Health.Status}}' stitch-studio
docker stop stitch-studio
```

`healthy` means that the database is ready and files can be stored. After a stop signal, requests get 7 seconds
to finish and after 8 the app ends in any case, so the 10 seconds that Docker and Unraid wait are
enough. Exit code 0 is an ordinary end. 1 means that unfinished work was left or that it could not start; the log
says which. 137 means that it was killed. A backup that was interrupted is marked as failed,
and the good ones stay.

The files in `/data/logs` and `docker logs` have whole addresses and error messages, and those can name patterns, pictures and search words of
everybody. **Settings → Live Logs** in the app shows administrators less: which kind of request it was, the app's own messages, and of an error its type and
where in the code it happened. Read the files on the server when that is not enough.

Times in the logs follow `TZ`. The app stores everything in UTC, and the browser shows your own time. An
automatic backup comes 24 hours or 7 days after the one before, whatever the time zone, so in summer it is an hour later on
the clock than in winter.

**One container per data folder.** A second one refuses to start while the first is running. The app also refuses
storage that has no file locks, such as some network shares: use a disk of the server. More server
processes are not possible either: `WEB_CONCURRENCY` is ignored, because locks, backups and the pause
after wrong passwords live in the one process.

## 3. Update, and go back

The new version gets a new folder with a restored backup. The old container, folder and image stay as they
are, and are the way back. **Never let two versions use one folder.**

1. Ask everybody to stop for a moment. What is recorded after the backup stays in the old installation only.
2. **Settings → Backups → Make a backup**, then **Download**. Keep this file until the end.
3. Get the new image, as in section 1. `IMAGE` is its name with the digest everywhere here.
4. Make an empty folder for the new version **(owner)**. `NEW` is a short name for it:

   ```sh
   mkdir /mnt/user/appdata/stitch-studio-NEW
   chown 99:100 /mnt/user/appdata/stitch-studio-NEW
   ```

5. Put the backup into a folder that only root can open **(owner)**. It contains private notes, password hashes and what
   protects the sign-ins, so do not leave it in a shared folder, and never make it readable for everybody:

   ```sh
   install -d -m 700 -o root -g root /mnt/user/appdata/stitch-restore
   mv /path/to/backup.zip /mnt/user/appdata/stitch-restore/backup.zip
   chown 99:100 /mnt/user/appdata/stitch-restore/backup.zip
   chmod 600 /mnt/user/appdata/stitch-restore/backup.zip
   ```

   `99:100` is the user of the container: write yours if you changed it. The file must belong to that user. The folder
   does not have to let it in, because Docker, as root, hands over only the file.
6. Restore the backup with the new image. Nothing is changed if the file is damaged or the folder is
   not empty:

   ```sh
   docker run --rm --network none --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777 --cap-drop ALL \
     -v /mnt/user/appdata/stitch-studio-NEW:/data -v /mnt/user/appdata/stitch-restore/backup.zip:/backup.zip:ro \
     --entrypoint python IMAGE -m app.cli restore-backup /backup.zip
   ```

7. Switch over **(owner)**. On Unraid: **Edit** the container, set **Repository** to the new image and **Data** to the new
   folder, then **Apply**. With Compose, follow the [README](../README.md#restore-a-backup).
8. Sign in, and look at projects, stock and pictures. Everybody signs in once more.

**To go back (owner):** set **Repository** and **Data** to the old values and **Apply**. Sign-ins and data are
as they were before the switch. What was recorded in the new version stays in its folder. Browsers notice the
change: a restored library has a name of its own, so they fetch their copies again, send
waiting counts once, and ask about notes that differ.

When you are satisfied, delete `/mnt/user/appdata/stitch-restore`, the old folder and the old image. Unraid may
list the old image as an orphan before that, and can remove it. It can be downloaded again by its digest, so write that down. Of a build of
your own, keep the `.tar.gz`.

**A faster way** is to give the new image the old folder. Make and download a backup first. The app upgrades its
database at the start, completely or not at all. Going back then means restoring that backup into a
new folder with the old image. An older version refuses to start on an upgraded folder. The
`before-v….db` files in `/data/backups` only help to find out what happened: they hold no pattern files, and putting one
into a newer folder would mix two states and leave browsers with wrong copies.

### Records without an owner

Up to database version 7, everybody shared the patterns, the stash and the shopping list, and for most of them nothing
says whose they were. Version 8 gives each record to the one person who is known to own it. It does not guess: the others are kept
completely, but **nobody sees them in the app, also not an administrator**, until you say whose they are. The log names their number at every start,
and administrators find a note in **Settings → User Management**. Projects belonged to one person before, and stay theirs.
Only very old ones that name no account can be among the records without an owner.

1. Ask the running app what there is. The answer has ids and numbers, no titles. Ids of old patterns were made from their titles, though:

   ```sh
   docker exec stitch-studio python -m app.cli ownership-report
   ```

   `patterns` and `stash` list the ids. What is in one group of `stash` belongs together, for example a yarn, its dye lots and a project that holds
   some of them. `known_to_accounts` and `entries_by_accounts` are hints from old records: who imported a pattern, has a project with it or changed
   the amount. They do not prove whose it is. Both name the ids of accounts, and `accounts` lists those, the oldest account first.
2. Write down whose they are, in a file `owners.json`. People are named by account name or id. `"rest"` means everything that is not
   named elsewhere in the file, and there can be a list of `"projects"`, too. If it all belongs to one person, `{"assign": {"anna": "rest"}}` is enough:

   ```json
   {
     "assign": {
       "anna": {"patterns": "rest", "yarns": "rest", "lots": "rest", "shopping": "rest"},
       "robin": {"patterns": ["an-id-from-the-report", "another-id"]}
     }
   }
   ```

3. Try it. This checks the whole file against the database and changes nothing:

   ```sh
   docker exec -i stitch-studio python -m app.cli assign-ownership - < owners.json
   ```

4. Make a backup in **Settings → Backups**. Then do it:

   ```sh
   docker exec -i stitch-studio python -m app.cli assign-ownership - --apply < owners.json
   ```

It happens completely or not at all, and the database from just before is kept as `before-ownership-….db` in `/data/backups`. You can leave
records out and name them later. An owner can only be given once and is never changed by the command, so a mistake means restoring the backup from step 4.

Refused are unknown ids and accounts, accounts that are turned off, records that already have an owner, and giving two people what belongs
together. If that is what you want, for example because one person's project holds yarn that is now somebody else's, add `"separate": true` beside
`"assign"`. Then those links are taken apart: the hold ends, and the amounts and the history stay as they are.

A project whose pattern goes to somebody else keeps the version it was started with. So does a project when that other person deletes the pattern.
A backup from before version 8 can still be restored; it is upgraded at the first start and then needs the same steps.

### From a version without backups

Versions before ST-006 (commit `5501070`) have no **Backups** page. Stop the container, copy the whole folder, and give
the copy to the new version **(owner)**:

```sh
docker stop stitch-studio
cp -a /mnt/user/appdata/stitch-studio /mnt/user/appdata/stitch-studio-NEW
```

With a Docker volume instead of a folder:

```sh
docker run --rm --user 0 --network none -v OLD-VOLUME:/from:ro -v NEW-VOLUME:/to \
  --entrypoint cp IMAGE -a /from/. /to/
```

People stay signed in, and the old folder with the old image is the way back. Before you go back, sign out on
every device: these old versions cannot tell browsers that the library changed.

### If no administrator can sign in

```sh
docker exec -it stitch-studio python -m app.cli reset-password USERNAME
```

The [README](../README.md#a-forgotten-password) has the options.

## 4. An https address

Phones need `https` for the camera and for offline use. At `http://192.168.1.20:8480` the rest works.
Any reverse proxy or tunnel that has a trusted certificate can stand in front of the app. Which one is up to you, and the address does
not have to be public: a proxy at home is enough. The app asks for four things:

- The proxy sends plain `http` to the port of the app, for example `http://192.168.1.20:8480`.
- It adds the visitor's address to `X-Forwarded-For` and sets `X-Forwarded-Proto`. Most do, some only after a setting.
- **Trusted proxies** names the exact address that the proxy connects from. Steps 2 to 4 below are the same for every proxy.
- It neither changes nor stores what the app answers, and lets uploads of the size through that you need.

**The Ravelry callback in the proxy's log.** When a member connects Ravelry, Ravelry sends their browser to
`/api/integrations/ravelry/callback?code=…&state=…`. The code works only together with the client secret and a
one-time verifier that only this server has, but it still should not be kept anywhere. The app leaves that query out
of its own access log; it cannot change the log of your proxy. Pass the address on to the app unchanged, query
included, and keep the query out of the proxy's log, or do not log that one path. In nginx, for example:

```nginx
location = /api/integrations/ravelry/callback {
    access_log off;
    proxy_pass http://192.168.1.20:8480;   # with the same proxy_set_header lines as for the rest of the app
}
```

Other proxies and tunnels have their own way: a log filter that removes the query of an address, or a rule that does
not log one path. The proxy, and anything in front of it such as a tunnel or CDN, still sees the address while it
passes it on.

**Before the address is public:** create the administrator at the private address. Until then, whoever opens the
page first becomes the administrator. Nothing else is open to visitors at first. Before you change that under **Settings → Guests and registration**,
[read what each setting does](../README.md#guests-and-new-members): **Open to everybody** lets in whoever has an email address. Limits for guests and registration are counted per visitor only if **Trusted proxies** is right.

### Initial mail defaults

Set up mail in the app under [Settings, Mail server](../README.md#mail).
For a first installation, the variables below can supply initial defaults.
Choices saved in the app take precedence and remain editable. To provide a
default through Compose, use `environment:` in your own override file. Empty
variables have no effect; an empty value deliberately saved in the app clears
that setting.

| Variable | Value |
|---|---|
| `KNITTING_MAIL_ENABLED` | Initial `true` or `false`; administrators can change it in the app |
| `KNITTING_MAIL_HOST`, `KNITTING_MAIL_PORT` | The mail server, and its port (587) |
| `KNITTING_MAIL_SECURITY` | `starttls`, `ssl` (encrypted from the start, usually port 465) or `none` (only a server in the local network) |
| `KNITTING_MAIL_USERNAME`, `KNITTING_MAIL_PASSWORD` | Both or neither |
| `KNITTING_MAIL_FROM` | The sender, for example `Stitch Studio <stitch@example.com>` |
| `KNITTING_MAIL_ORIGIN` | The address that people open, for example `https://stitch.example.com`. Links in messages lead there, never to an address from a request |
| `KNITTING_MAIL_ANNOUNCEMENTS_ENABLED` | `true` sends update notes to the members, too |

Whoever may look at the container's settings in Docker can read a password there. A wrong value only stops mail: the app starts, and the page says what is wrong.

**Changing the address** of the app: change it under **Mail Server**, too. Links that are on their way lead to the old one.

### An example: Cloudflare Tunnel

`stitch.example.com` stands for your address **(owner)**:

1. Find out how `cloudflared` runs, and add a **public hostname** to the tunnel:

   | `cloudflared` runs | Service | What the app sees as the sender |
   |---|---|---|
   | directly on the server, not in a container | `http://localhost:8480`, with the port of the app on the server | The gateway of the app's Docker network |
   | in a container, in the same own Docker network as the app | `http://stitch-studio:8080`, always 8080 | The address of the `cloudflared` container |
   | in a container, anywhere else | `http://192.168.1.20:8480`, with your server's address and port | Depends on the network: look it up in step 2 |

   Inside the `cloudflared` container, `localhost` is that container and not the server. The service is `http`
   because this part stays inside your server. Visitors use `https`, and Cloudflare holds the certificate. There is no need to
   turn off any certificate check.

2. Open `https://stitch.example.com` once and look who asked:

   ```sh
   docker logs --tail 5 stitch-studio
   ```

   A line begins with the sender's address and port, for example `172.17.0.1:51234 - "GET / HTTP/1.1" 200`.

3. Open **Settings, Server settings, Network options**. Put exactly this address
   into **Trusted proxy addresses**, for example `172.17.0.1`, and save. The app then believes the
   visitor's address and `https` from this sender, and from nobody else. Container addresses can change. Give
   `cloudflared` a fixed one in its own network (`--ip`), or make a small network only for these two
   and trust its range, for example `172.30.5.0/29`. Never enter `0.0.0.0/0` or your whole home network: then anybody in it
   could pretend to be somebody else.

4. Sign in through the public address, then check the last line:

   ```sh
   docker exec stitch-studio tail -n 1 /data/logs/auth.log
   ```

   It has to show the public address of your phone or connection, not the proxy's. Without this setting the app still works, but
   its cookies are not marked as `https` only, and wrong passwords of one visitor pause sign-in for everybody.

Leave **Other website addresses** empty for a proxy or tunnel. It is for a separate
website that uses this server. The environment defaults `TRUSTED_PROXIES` and
`ALLOWED_ORIGINS` are still supported; settings saved in the app take precedence.

### Everyday server settings

An administrator can change the server timezone and turn optional AI assistance
on or off under **Settings, Server settings**. Changes take effect when saved,
including after a restart. The timezone controls server logs; stored timestamps
stay in UTC and dates on each person's screen follow their device.

Use **Mail server** for outgoing mail, **Patterns** for local OCR language packs,
**Backups** for scheduling, and **Import assistance** for AI connections, shared
defaults and spending limits. Local AI remains available to operators only.
Saving a connection or enabling assistance sends no pattern to a provider.

**Ravelry search** lets members look up pattern and yarn details on Ravelry
from their Patterns page. It needs a Ravelry app of the kind **"Basic Auth: read
only access"**, made at [Ravelry's developer page](https://www.ravelry.com/pro/developer).
Enter that app's username and password, use **Test the connection**, then turn
searching on. This kind of app searches public details only; it can't see anyone's
own Ravelry account.

**Ravelry accounts for members** lets each member connect their own Ravelry
account from **My Account, Connections**. It needs a separate Ravelry app of the
kind OAuth 2.1. Enter its client ID and secret and the `https://` address members
open Stitch Studio with, then register the redirect URI the page shows, exactly.
Ravelry only returns to `https://` addresses. Changing the client, the secret or
the address ends every member's connection, and they connect again.
Keep the callback's query out of your proxy's log: see
[the Ravelry callback in the proxy's log](#4-an-https-address).

The password and the client secret are encrypted (AES-256-GCM)
with a key kept in `DATA_ROOT/.ravelry.key`, readable by the app alone. Neither is
shown again, written to logs, included in a settings export or kept in a backup;
keep that key file out of shared folders. Results are kept encrypted for 15 minutes
by default (5 minutes to 24 hours, or 0 to keep none), or less when Ravelry asks
for less. **Forget saved results** empties that store at once.

Environment variables provide deployment defaults. Administrators can replace
those choices in the app, including mail settings. Changing a mail destination
still asks for its password again. Ports, mounted folders, container identity
and temporary storage size are host deployment choices.

### Settings at Cloudflare

- **Caching:** leave it as it is, and add no "cache everything" rule. The app marks every private answer as
  `private` or `no-store`. To be sure, add a cache rule that bypasses the cache for paths that begin with `/api/`.
- **Nothing that changes pages:** turn off Rocket Loader, Email Address Obfuscation and automatic Web Analytics for this
  address. A device that keeps the app offline compares each file with its expected hash, and refuses changed ones.
- **Limits** (Cloudflare's documentation, 2026-12-16): on the Free and Pro plans an upload may have 100 MB,
  and Cloudflare gives up when an answer does not begin within about two minutes. The app itself takes 50 MB per PDF and 200 MB of
  pictures at once. Send large collections of pictures in parts or at home. Check a large backup
  [on the server](../README.md#backups) instead of in the browser.
- **Cloudflare Access** in front of the app is possible but was not tested. When its sign-in expires, requests are
  sent to another page. Counts then wait on the device, and app updates fail, until somebody signs in to Access again.
  An app on the iPhone Home Screen has a sign-in of its own. Try all of this on your own devices
  before you rely on it.

### On an iPhone

Open the `https` address in Safari and choose **Share → Add to Home Screen**. This has not been tested on a real iPhone
yet. A separate iPhone app that asks for your server's address is planned (ST-106) and does not exist.

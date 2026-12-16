# Install, update and publish

For running Stitch Studio on an Unraid server or another Docker host. For a first look on your own
computer, the [README](../README.md#run-it) is enough.

**What was tested and what was not.** The commands and container options here were run on Docker Desktop
(linux/amd64) with disposable data. The template was checked against the source code of Unraid's Docker
page, not on an Unraid server. The proxy rules were checked with a pretend tunnel, not with
Cloudflare. No real server, tunnel, DNS entry or phone was touched.

Steps marked **(owner)** change a real server or what the internet can reach. Nobody should do them
without the owner's decision.

## 1. Build the image and bring it to the server

The image is not published anywhere, so it cannot be pulled. Build it from the source and carry it over.
Give every build a name of its own, so that the previous one stays available:

```sh
VERSION=$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -t stitch-studio:$VERSION .
docker save stitch-studio:$VERSION | gzip > stitch-studio-$VERSION.tar.gz
sha256sum stitch-studio-$VERSION.tar.gz > stitch-studio-$VERSION.tar.gz.sha256
```

Copy both files to the server. There, in their folder **(owner)**. The server does not know `VERSION` yet: write
what stands in the file's name.

```sh
VERSION=2648b40
sha256sum -c stitch-studio-$VERSION.tar.gz.sha256
docker load -i stitch-studio-$VERSION.tar.gz
docker images stitch-studio
```

Keep the file until you are sure that you will not go back to this version. Two builds of one commit are
not identical: Alpine's packages are the newest on that day. `/licenses/inventory.tsv` in the image says
which ones it got.

**If you give the image to somebody else,** read [licenses/README.md](../licenses/README.md) first. It contains
programs under the GPL, and their source has to go with it.

## 2. Install

### On Unraid

1. Load the image as above. Give it one name only. Unraid looks at the first name of an image, and would
   try to download one that it does not recognise.
2. Copy `templates/stitch-studio.xml` to
   `/boot/config/plugins/dockerMan/templates-user/my-stitch-studio.xml` **(owner)**.
3. **Docker → Add Container → Template → stitch-studio.** Set **Repository** to the name that you loaded, for
   example `stitch-studio:2648b40`. Choose a free port. Press **Apply** **(owner)**.
4. Open the page and create the administrator right away, before anybody else can reach it.

| Setting | Meaning |
|---|---|
| Data | `/mnt/user/appdata/stitch-studio`. Unraid creates a missing folder for 99:100. Keep it on one pool, as is usual for appdata |
| `--user=99:100` under **Extra Parameters** | The user it really runs as. To change it, change this and the owner of the folder together. `PUID` and `PGID` do nothing |
| Time zone | Unraid passes its own. Do not add an empty `TZ` field: it would win, and mean UTC |
| Trusted proxies | Only for [section 4](#4-an-https-address-through-the-cloudflare-tunnel) |

If the container stops again at once, read its log. It says what is wrong, for example which folder
belongs to somebody else. It never changes the owner of your files itself.

### With Compose, or with Docker alone

Compose builds the image itself, or uses the one named by `STITCH_IMAGE`:

```sh
cp .env.example .env         # then edit it
docker compose up -d --wait
```

This is the same container without Compose. `VERSION` is the name that you gave the build, `TZ` is your time zone,
and `127.0.0.1` means that only this computer can reach it:

```sh
VERSION=2648b40
docker run -d --name stitch-studio --restart unless-stopped \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -e TZ=America/Los_Angeles -p 127.0.0.1:8080:8080 -v stitch-data:/data \
  stitch-studio:$VERSION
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
3. Build and load the new image with its own name, as in section 1.
4. Make an empty folder for the new version **(owner)**. `NEW` is the new version everywhere here:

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
     --entrypoint python stitch-studio:NEW -m app.cli restore-backup /backup.zip
   ```

7. Switch over **(owner)**. On Unraid: **Edit** the container, set **Repository** to the new image and **Data** to the new
   folder, then **Apply**. With Compose, follow the [README](../README.md#restore-a-backup).
8. Sign in, and look at projects, stock and pictures. Everybody signs in once more.

**To go back (owner):** set **Repository** and **Data** to the old values and **Apply**. Sign-ins and data are
as they were before the switch. What was recorded in the new version stays in its folder. Browsers notice the
change: a restored library has a name of its own, so they fetch their copies again, send
waiting counts once, and ask about notes that differ.

When you are satisfied, delete `/mnt/user/appdata/stitch-restore`, the old folder and the old image. Unraid may
list the old image as an orphan before that, and can remove it, so keep its `.tar.gz`.

**A faster way** is to give the new image the old folder. Make and download a backup first. The app upgrades its
database at the start, completely or not at all. Going back then means restoring that backup into a
new folder with the old image. An older version refuses to start on an upgraded folder. The
`before-v….db` files in `/data/backups` only help to find out what happened: they hold no pattern files, and putting one
into a newer folder would mix two states and leave browsers with wrong copies.

### From a version without backups

Versions before ST-006 (commit `2648b40`) have no **Backups** page. Stop the container, copy the whole folder, and give
the copy to the new version **(owner)**:

```sh
docker stop stitch-studio
cp -a /mnt/user/appdata/stitch-studio /mnt/user/appdata/stitch-studio-NEW
```

With a Docker volume instead of a folder:

```sh
docker run --rm --user 0 --network none -v OLD-VOLUME:/from:ro -v NEW-VOLUME:/to \
  --entrypoint cp stitch-studio:NEW -a /from/. /to/
```

People stay signed in, and the old folder with the old image is the way back. Before you go back, sign out on
every device: these old versions cannot tell browsers that the library changed.

### If no administrator can sign in

```sh
docker exec -it stitch-studio python -m app.cli reset-password USERNAME
```

The [README](../README.md#a-forgotten-password) has the options.

## 4. An https address through the Cloudflare tunnel

Phones need `https` for the camera and for offline use. At `http://192.168.1.20:8080` the rest works. For a private
address, a reverse proxy at home with a trusted certificate does the same without publishing anything.

**Before the address is public:** create the administrator at the private address. Until then, whoever opens the
page first becomes the administrator.

`stitch.example.com` stands for your address. These steps use the tunnel you have **(owner)**:

1. Find out how `cloudflared` runs, and add a **public hostname** to the tunnel:

   | `cloudflared` runs | Service | What the app sees as the sender |
   |---|---|---|
   | directly on the server, not in a container | `http://localhost:8080`, with the port of the app on the server | The gateway of the app's Docker network |
   | in a container, in the same own Docker network as the app | `http://stitch-studio:8080`, always 8080 | The address of the `cloudflared` container |
   | in a container, anywhere else | `http://192.168.1.20:8080`, with your server's address and port | Depends on the network: look it up in step 2 |

   Inside the `cloudflared` container, `localhost` is that container and not the server. The service is `http`
   because this part stays inside your server. Visitors use `https`, and Cloudflare holds the certificate. There is no need to
   turn off any certificate check.

2. Open `https://stitch.example.com` once and look who asked:

   ```sh
   docker logs --tail 5 stitch-studio
   ```

   A line begins with the sender's address and port, for example `172.17.0.1:51234 - "GET / HTTP/1.1" 200`.

3. Put exactly this address into **Trusted proxies** (`TRUSTED_PROXIES=172.17.0.1`), and apply. The app then believes the
   visitor's address and `https` from this sender, and from nobody else. Container addresses can change. Give
   `cloudflared` a fixed one in its own network (`--ip`), or make a small network only for these two
   and trust its range, for example `172.30.5.0/29`. Never enter `0.0.0.0/0` or your whole home network: then anybody in it
   could pretend to be somebody else.

4. Sign in through the public address, then check the last line:

   ```sh
   docker exec stitch-studio tail -n 1 /data/logs/auth.log
   ```

   It has to show the public address of your phone or connection, not the tunnel's. Without this setting the app still works, but
   its cookies are not marked as `https` only, and wrong passwords of one visitor pause sign-in for everybody.

`ALLOWED_ORIGINS` stays empty. It is only for a web page at another address that should use this server.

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

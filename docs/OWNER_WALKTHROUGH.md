# Walkthrough

Try what Stitch Studio can do now, once from beginning to end. Part 1 is everyday use and takes
about 40 minutes. Part 2 is for whoever runs the server. Use an empty installation and invented names. The
only patterns you need come with the app.

Words in **bold** are on the screen. If something does not happen as described, write down the step, the device
and the browser. What has been tested so far, and on what, is in [RELEASE_READINESS.md](RELEASE_READINESS.md).

**This is not the final version.** The large current row, bookmarks, full screen in a
project and some other things [are still being built](RELEASE_READINESS.md#still-to-be-built-before-the-release). They are missing on purpose here,
and this page will grow with them. The final yes to the release comes after that.

## Before you begin

Start an empty copy that only this computer can reach. `stitch-studio:st009a-rc1` is the image to try; build or load it
first ([DEPLOYMENT.md](DEPLOYMENT.md#1-build-the-image-and-bring-it-to-the-server)).

```sh
docker run -d --name stitch-preview \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -p 127.0.0.1:18110:8080 -v stitch-preview-data:/data stitch-studio:st009a-rc1
```

Open <http://localhost:18110>. Its data is in a volume of its own, so it touches no other installation.
`localhost` counts as a secure address, so the camera and offline use work there too. A phone needs `https`
([DEPLOYMENT.md](DEPLOYMENT.md#4-an-https-address-through-the-cloudflare-tunnel)).

When you are done, this deletes the copy and everything in it:

```sh
docker rm -f stitch-preview && docker volume rm stitch-preview-data
```

## Part 1: everyday use

### 1. Two people

| Do | What you should see |
|---|---|
| Open the address. Under **Create the first administrator**, invent a name and a password of at least 12 characters | **Home**, signed in. There is no default login |
| **Settings → User Management → Add User**, for example `robin`, as a member | A **Temporary password**, shown only now |
| Open a private window, which is a second browser here. Sign in as `robin` with that password | **Choose a new password**, and nothing else until it is done |

Use the private window for `robin` from here on, and the first window for yourself.

### 2. A pattern to begin with

| Do | What you should see |
|---|---|
| **Community** in the menu, then open the mug rug | The whole pattern, its terms and **Not physically tested**: nobody has made it from this text yet |
| **Add to my library**, then **Open my copy** | The pattern, marked **Only you** |
| **Text actions** (the three dots) **→ Edit**. Change a line, then **Save Changes** | Your text. The one in Community is unchanged |
| As `robin`: **Patterns** | Your copy is not there |
| **Start project**, give it a name, then **Start project** | The project with its own counters. It keeps the pattern as it is now |

### 3. Count, write and come back

| Do | What you should see |
|---|---|
| Count some rounds, then undo one | The number at once, and **All saved on the server** shortly after |
| Write something under **Notes**. Go to a place in the pattern that you will recognise, then reload the page | The counts, the note and the same place |
| **Keep offline** | **Available offline** |
| Turn off the network, or stop the app with `docker stop stitch-preview`. Reload, then count three more | A notice that there is no connection. The project still opens, and the counts are **Saved on this device, not sent yet**. A phone says **On this device only** |
| Turn it on again: `docker start stitch-preview` | The notice goes away, and exactly three rounds were added |
| As `robin`: **Projects** | Your project is not there. An administrator does not see other people's projects either |

### 4. How far it is

Open your project. On a phone, choose **Progress**. On a computer, scroll down beside the pattern.

| Do | What you should see |
|---|---|
| **Add a part**, for example `Front` and then `Border`, and **Close**. Tick `Front` | **Parts done: 1 of 2**, also on the project's card under **Projects** |
| **Start** under **Working time**. Open another page of the app, and come back | The time runs on, also at the top of the project |
| **Pause**, **Go on**, then **Stop** | The time is in the total and under **Recorded times** |
| **Recorded times → Add a time**. Give it an hour from yesterday, then **Save changes**. Add the same hour again | Both are listed, and the total grew by one hour |
| **Start** the timer, close the window, wait more than five minutes, and open the project again | **Your timer has a question**: how much of it was work? Nothing is counted before you answer |
| **Add a reminder** with a time that has just passed | **due now**, also on **Home** and **Projects**. No sound and no message |
| **Add a photo → Choose a photo**, with any picture, then **Save the photo** | The photo. `robin` has no way to see it, and neither has an administrator |
| **Keep them on this device**. Then stop the app as before, reload, and open the photo. Tick `Border` | The photo opens, and `Border` is **Not sent yet**. Start the app again, and it is saved |

### 5. Your own patterns in, and out again

| Do | What you should see |
|---|---|
| **Add something → Import pattern → Paste text**. Paste two lines, then **Look at it first** | A preview where you can correct the name and details. `robin` does not see it yet |
| **Save & next**. Do the same under **Files → Select files** with a PDF that `robin` may see, and **Start import** | Both are in **Patterns**, for both people. Only copies from Community are private |
| On the PDF's page: **Export → Original PDF, exactly as it arrived** | The same file that you added |

A web address can be read too, if its page is public. Pages behind a login or payment are refused.

### 6. The stash

| Do | What you should see |
|---|---|
| **Stash → Add to stash**: an invented yarn with a dye lot, two skeins, and the barcode `2012345678903` | One entry, for both people |
| In your project, under **Materials**: **Hold material**, one skein | The stash says one held and one available. `robin` sees that it is held, but not for which project |
| **Stash → Shopping list → Add an entry**, with a quantity. Then **Received**: choose your yarn, say how much came, and **Add to the stash** | Only now does the stash grow |
| **Stash → Scan barcode → Or type the number**, with the number above | Your yarn is found. Scanning alone never changes the stock |
| **Scan barcode → Use the camera**, with the barcode of something in the house | The number is read, and the camera goes off. A number the app has not seen says nothing about the product, so you fill that in |

### 7. When a sign-in ends

| Do | What you should see |
|---|---|
| As `robin`: open the PDF pattern, then **Edit pattern**, and type a note without saving it | |
| As administrator: **User Management → Manage** at `robin`, then **Reset password** | A new **Temporary password** |
| Back at `robin`'s window, after a few seconds | **Your sign-in has ended**, with the note still there |
| **Sign in again**, choose a new password, then **Save Changes** | The same window and note, now saved. Had somebody else signed in, nothing of `robin`'s would be there |

## Part 2: running it

| What | Do | What you should see |
|---|---|---|
| Make a backup | **Settings → Backups → Back up now**, then **Download** | A ZIP file. It holds everybody's notes and is not encrypted, so keep it private |
| Look inside | **Check a backup file**, with that ZIP | **This backup is complete and can be restored** |
| Nobody can sign in | `docker exec -it stitch-preview python -m app.cli reset-password NAME` | It asks for a new password, which works at once |

### Rehearse a restore

A backup that was never restored is only a hope. This restores it into a second, empty volume and leaves the first one alone.
Run it in the folder with the downloaded file, renamed to `backup.zip`. On Windows use PowerShell, write `${PWD}`
instead of `$PWD`, put each command on one line, and leave out `chown` and `chmod`.

```sh
sudo chown 99:100 backup.zip && sudo chmod 600 backup.zip
docker run --rm --network none --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777 --cap-drop ALL \
  -v stitch-rehearsal-data:/data -v "$PWD/backup.zip:/backup.zip:ro" \
  --entrypoint python stitch-studio:st009a-rc1 -m app.cli restore-backup /backup.zip
docker run -d --name stitch-rehearsal \
  --user 99:100 --read-only --tmpfs /tmp:size=1g,mode=1777,noexec,nosuid,nodev \
  --cap-drop ALL --security-opt no-new-privileges:true --stop-timeout 20 \
  -p 127.0.0.1:18111:8080 -v stitch-rehearsal-data:/data stitch-studio:st009a-rc1
```

Open <http://localhost:18111> in a private window and sign in. The patterns, projects, counts, notes, parts, times, photos and stock are there, also the
private ones, each for its own person. Then delete the rehearsal and the file:

```sh
docker rm -f stitch-rehearsal && docker volume rm stitch-rehearsal-data
rm backup.zip
```

Installing on Unraid, the address through the tunnel, updates and the way back are in [DEPLOYMENT.md](DEPLOYMENT.md).

## Only you can check these

No program can do them, and nobody has done them yet:

- On the iPhone that will be used, at the `https` address: **Share → Add to Home Screen** in Safari. Then sign in, scan a real yarn label with the camera, keep a project offline,
  and count in airplane mode.
- The timer on that iPhone: start it, lock the phone for a while, and see whether the time or the question is right. And a photo taken with its camera.
- The same address from outside your home, and whether `auth.log` shows the visitor's address and not the tunnel's.
- The installation on your Unraid server, a restart of the server, and a backup kept on another disk.
- Whether the starters work up as written. Only somebody who has made one can say so.
- Whether it is pleasant to use while crocheting.

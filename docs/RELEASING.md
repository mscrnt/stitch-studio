# Versions and releases

**0.2.3 is the current published release,** published on 2026-12-24. The first
release, 0.1.0, and its 0.1.1 update were published on 2026-12-21; 0.2.0 and its
0.2.1 and 0.2.2 updates on 2026-12-24. Changing the
version of a branch does not publish or deploy it. Each version is
released only after the steps [below](#from-a-commit-to-a-name) have run for its
reviewed commit. Earlier images and releases keep their identities.

## The version

It is in the file [VERSION](../VERSION), and nowhere else is it decided. Copies of it are in `package.json` and `package-lock.json` of the frontend and in
the `Dockerfile`. After a change of `VERSION`:

```sh
python scripts/version.py sync     # writes the copies
python scripts/version.py check    # says what does not fit, and fails then
```

| Version | Means |
|---|---|
| `0.1.0-dev.1`, `-alpha.1`, `-beta.1`, `-rc.1` | A prerelease, for trying out. The number at the end goes up |
| `0.1.0` | The finished release |
| `0.1.1` | Corrections of it |
| `0.2.0` | New features. Before 1.0.0 also what does not fit to the version before: the changelog says what, and how to update |

Some numbers have nothing to do with this one, and change only for their own reasons:

| Number | Where |
|---|---|
| Version of the database | The app's migrations. An update can raise it, see [DEPLOYMENT.md](DEPLOYMENT.md#3-update-and-go-back) |
| Formats of backups and exports | [BACKUP_FORMAT.md](BACKUP_FORMAT.md), [EXPORT_FORMAT.md](EXPORT_FORMAT.md) |
| `api`, the contract with other programs | `API_CONTRACT` in `app/backend/app/core/identity.py`. It goes up when something that such a program uses is taken away or means something else |
| The project this one is based on | [UPSTREAM_REVIEW.md](UPSTREAM_REVIEW.md) |

## What an image says about itself

The version and the source are written into an image while it is built, and no setting changes them afterwards. They are the same in all these places:

- **Settings → About** in the app. It shows the version of the open window and of the server, as these can differ for a while after an update,
  and says whether both are the same build. The window's own version is there without a connection, too;
- `GET /api/version`, for everybody, also before signing in. It says nothing about the people or the settings of a server:

  ```json
  {"product": "stitch-studio", "version": "0.1.0-dev.1", "revision": null, "source": "modified", "api": 1}
  ```

- the labels `org.opencontainers.image.version` and `org.opencontainers.image.revision`. The second one is there for every image, and is
  `modified` or `unknown` where there is no commit.

`GET /api/health` is only about health and does not have the version.

| `source` | `revision` | When |
|---|---|---|
| `commit` | The full ID of the commit | The build was told one. GitHub does that after it checked that nothing differs from the commit |
| `modified` | None | Files were changed after the last commit, or files that Git ignores went into the build |
| `unknown` | None | Nobody told the build, for example `docker compose build` |

A build cannot look at Git itself, because the repository is not part of it. So say it when you build, and let the script answer. It names a commit only if
nothing differs from it. A file that Git ignores counts, too, unless [.dockerignore](../.dockerignore) keeps it out of the build:

```sh
docker build --build-arg SOURCE_REVISION=$(python scripts/version.py source) -t stitch-studio:NAME .
```

The version cannot be given this way. A build with another `PRODUCT_VERSION` than the one in `VERSION` fails, and so does one with a short or invented commit.
Somebody who types a wrong full commit by hand is believed. What proves where an image comes from is the release of its commit on GitHub.

## From a commit to a name

Two workflows do this, and only the second one gives names:

| | [image.yml](../.github/workflows/image.yml) | [release.yml](../.github/workflows/release.yml) |
|---|---|---|
| Starts | When `main` gets a commit that changes the image | Only when a person starts it and types what is meant |
| Makes | One image, tested, with its sources | Nothing. It names an image that is there already |
| Names | `sha-COMMIT` and the release `image-COMMIT`; moves `tested` | `v0.1.0-rc.1` in Git, `0.1.0-rc.1` for the image, and a release with `release.json` |

To give a version its name:

1. Change `VERSION`, run `sync`, and describe the changes in the changelog. A final version needs this step, too: an image that calls itself `0.1.0-rc.1`
   never becomes 0.1.0, because it would keep saying `0.1.0-rc.1`.
2. Commit and push. GitHub builds the image and tests it.
3. Try **this** image, named by its digest: on devices, with a copy of real data, whatever that version needs.
4. On GitHub: **Actions → release → Run workflow**. Type the version, the full commit and the digest, which are all in `image.json` of the commit's release, and choose
   `prerelease` or `final`. Leave **publish** off first: then it only looks.
5. The same once more with **publish**.

It refuses, and changes nothing, unless all of this is true:

- the kind fits the version: one with a suffix is a prerelease, one without is final;
- the commit is on `main`, and all copies of the version in it say this version;
- the release of the commit is public and complete, and every file in it is the one in its `SHA256SUMS`;
- its checks passed, and they were about an image with this version and this commit;
- the run on GitHub that built it was successful, of this repository's workflow, on `main` and for this commit;
- the registry has the image with this digest, for linux/amd64, under the name of the commit, too, and its labels have this version and this commit;
- the names are free, or belong to exactly this already. That includes drafts of a release.

If GitHub or the registry does not answer, or refuses to, that counts as a no, never as "there is nothing".

Then it makes the Git tag, gives the image its second name, and publishes the release last. The image stays the same, byte for byte. If it is interrupted, start it
again with the same values: what is there is kept, and the rest is added. Starting it a third time changes nothing.

It looks at all names again before each step. It goes on with a draft only if that is the one it began for the same image and nobody changed it. If there is another draft, a second
one, or a file that it does not know, it stops, deletes nothing, and says which release a person has to look at. GitHub shows drafts only to those who may write, so a run
without **publish** cannot see them. The run with **publish** looks before it changes anything.

**A version means one thing for ever.** No name is moved or given again. After `v0.1.0-rc.1` is published, a new commit needs a new version before GitHub builds an image of it.
If something is wrong with a published version, the next one corrects it.

On a server, [use the digest](DEPLOYMENT.md#1-get-the-image) also when there is a version: names in a registry can be changed by whoever owns it, and a digest cannot.

## What was not tried yet

The second workflow named 0.1.1 and every version since, up to 0.2.3. `scripts/test_release.py` runs its script against a pretend GitHub and a pretend registry on one computer, with every refusal above, and with
interruptions after every step. It also has somebody else change names and drafts meanwhile. GitHub has no way to publish a draft only if nobody changed it since: between
the last look and the publishing there is one moment that cannot be closed. Whether GitHub lets a workflow's own token make a tag for a commit that is older than the newest one is known only after the first time. If
it does not, nothing is published, and the message says so.

# Release inputs (temporary, 0.1.0 only)

`apk-tools-v3.0.14.tar.gz` is the source archive of Alpine's apk-tools 3.0.14, which the image of 0.1.0 contains.
It is unchanged, with its `LICENSE` (GPL-2.0), as read from the address that its recipe gives:
`https://gitlab.alpinelinux.org/alpine/apk-tools/-/archive/v3.0.14/apk-tools-v3.0.14.tar.gz`, in
`main/apk-tools/APKBUILD` of aports at `4454b54876e1cccc7c6a462253931d0dd5e16008`.

- 415883 bytes
- sha512 `a2d43c36597bdb923f6ef0b911b839c8ba093c6d7553aab7b519582f7430ca4ae84e1c84b93415fb266e128b582aa14521cd6beaa118ad53c6daaa36f5d66435`, the recipe's checksum

Alpine's distfiles did not have it yet, and that address refuses GitHub's runners. So `image.yml` puts it into the
cache of `scripts/third_party.py` with `seed.py` before the collection, and the collector accepts it only with that checksum.
It is in the published sources of the image like every other archive. Nothing here goes into the image.

Remove this folder, its step in `image.yml` and the entry of `UPSTREAM` in `scripts/third_party.py` on main once
Alpine's distfiles have the archive. Images and releases that are published stay as they are.

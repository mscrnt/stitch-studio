"""Runs while the image is built: writes /licenses, the notices and the list of everything that is in the image.

    python image_notices.py NPM_NOTICES ALPINE_SHARE REPOSITORY_LICENSES OUTPUT

The list is made from what is really installed, not from a lock file. Alpine serves only the
newest build of each package, so its versions can differ from one build to the next. The commit
in the list names the exact build recipe, which names the source and its checksum.
"""
import importlib.metadata
import json
import os
import re
import shutil
import sys
from pathlib import Path

KIND = ("kind", "name", "version", "license", "source", "notices")
APORTS = "https://gitlab.alpinelinux.org/alpine/aports/-/tree"


def alpine(notices: Path, terms: Path):
    database = next(path for path in (Path("/usr/lib/apk/db/installed"), Path("/lib/apk/db/installed")) if path.is_file())
    for block in database.read_text("utf-8").split("\n\n"):
        field = {line[0]: line[2:] for line in block.splitlines() if line[1:2] == ":"}
        if field.get("o"):   # not a mere group of packages
            folder = notices / "alpine" / field["o"]
            if (terms / "licenses" / field["o"]).is_dir():
                shutil.copytree(terms / "licenses" / field["o"], folder, dirs_exist_ok=True)
            own = folder.is_dir() and any(folder.iterdir())
            yield "alpine", field["P"], field["V"], field["L"], f"{APORTS}/{field['c']} ({field['o']})", f"alpine/{field['o']}/" if own else ""


def python(notices: Path):
    for package in importlib.metadata.distributions():
        name, version = package.metadata["Name"], package.version
        folder = notices / "python" / f"{name}-{version}"
        for file in package.files or ():
            inner = file.parts[1:]
            if file.parts[0].endswith(".dist-info") and inner and (
                    inner[0] in ("licenses", "sboms") or inner[0].upper().startswith(("LICENSE", "COPYING", "NOTICE", "AUTHORS"))):
                target = folder.joinpath(*(inner[1:] if inner[0] == "licenses" else inner))
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(package.locate_file(file), target)
        stated = package.metadata.get("License-Expression") or (package.metadata.get("License") or "").strip().split("\n")[0]
        if not stated:
            stated = "; ".join(value.rsplit(" :: ", 1)[-1] for value in package.metadata.get_all("Classifier", ()) if value.startswith("License"))
        yield "python", name, version, stated, f"https://pypi.org/project/{name}/{version}/", f"python/{folder.name}/" if folder.is_dir() else ""


def usual_texts(expressions, terms: Path, output: Path) -> set[str]:
    """The text of every license that is named. Returns the names that have none, such as "Public Domain"."""
    names = {name for expression in expressions for name in re.split(r" (?:AND|OR|WITH) |[()]", expression) if name}
    (output / "spdx").mkdir(exist_ok=True)
    for name in sorted(names):
        if (terms / "spdx/text" / f"{name}.txt").is_file():
            shutil.copyfile(terms / "spdx/text" / f"{name}.txt", output / "spdx" / f"{name}.txt")
            names.remove(name)
    return names


def main(npm: Path, terms: Path, repository: Path, output: Path) -> None:
    shutil.copytree(repository, output, dirs_exist_ok=True)
    shutil.copytree(npm, output / "npm", dirs_exist_ok=True, ignore=shutil.ignore_patterns("npm.json"))
    version = os.environ["PYTHON_VERSION"]
    (output / "cpython").mkdir(exist_ok=True)
    shutil.copyfile(f"/usr/local/lib/python{version.rsplit('.', 1)[0]}/LICENSE.txt", output / "cpython/LICENSE.txt")
    rows = [*alpine(output, terms)]
    # Also for the sources that have no notice of their own: there the text of the license that they name is all there is.
    stated = [line.split("\t")[1] for line in (repository / "stated.tsv").read_text("utf-8").splitlines()[1:]]
    unknown = usual_texts({*(row[3] for row in rows), *stated}, terms, output)
    rows += python(output)
    for item in json.loads((npm / "npm.json").read_text("utf-8")):
        rows.append(("npm", item["name"], item["version"], item["license"], f"https://www.npmjs.com/package/{item['name']}/v/{item['version']}",
                     f"npm/{Path(item['notices'][0]).parent}/" if item["notices"] else ""))
    rows.append(("base", "Python", version, "PSF-2.0",
                 f"https://www.python.org/ftp/python/{version}/Python-{version}.tar.xz sha256:{os.environ['PYTHON_SHA256']}", "cpython/"))
    rows.sort(key=lambda row: (row[0], row[1].lower()))
    (output / "inventory.tsv").write_text("".join("\t".join(row) + "\n" for row in (KIND, *rows)), encoding="utf-8")
    without = [f"{row[1]} {row[2]}" for row in rows if not row[5]]
    print(f"{len(rows)} packages listed, {len(without)} without their own notice" + (": " + ", ".join(without) if without else ""))
    print(f"No usual text for: {', '.join(sorted(unknown)) or 'none'}")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))

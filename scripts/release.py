"""Packs dist/hound and dist/hound.exe into the archives of a release.

    sh scripts/blood.sh verify
    python scripts/release.py

Writes dist/release: a .tar.gz for Linux, a .zip for Windows and SHA256SUMS. Publishing is up to you;
the command to do it is printed at the end.
"""

import gzip
import hashlib
import io
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "dist" / "release"
DOCS = ["README.md", "LICENSE", "THIRD-PARTY-NOTICES.md"]


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, check=True).stdout


def declared_version():
    found = {}
    for name, pattern in [("package.blood", r'^\s*version: "([^"]+)"'), ("main.blood", r'name: "hound", version: "([^"]+)"')]:
        match = re.search(pattern, (REPO / name).read_text(encoding="utf-8"), re.M)
        if not match:
            sys.exit(f"no version in {name}")
        found[name] = match.group(1)
    if len(set(found.values())) != 1:
        sys.exit(f"versions differ: {found}")
    return found["main.blood"]


def check_binaries(version):
    newest = max((REPO / name).stat().st_mtime for name in git("ls-files", "*.blood").decode().split())
    for name in ["hound", "hound.exe"]:
        binary = REPO / "dist" / name
        if not binary.exists() or binary.stat().st_mtime < newest:
            sys.exit(f"dist/{name} is missing or older than the source: run scripts/blood.sh verify")
    # Only one of the two runs here.
    native = REPO / "dist" / ("hound.exe" if sys.platform == "win32" else "hound")
    said = subprocess.run([str(native), "--version"], capture_output=True, text=True, check=True).stdout.strip()
    if version not in said.split():
        sys.exit(f"{native.name} says {said!r}, the source says {version}")


def main():
    if git("status", "--porcelain").strip():
        sys.exit("there are uncommitted changes")
    version = declared_version()
    check_binaries(version)

    # From the commit, not the working tree: a checkout on Windows may have changed the line endings.
    names = DOCS + git("ls-files", "examples").decode().split()
    files = [(name, git("show", f"HEAD:{name}"), 0o644) for name in names]
    stamp = int(git("log", "-1", "--format=%ct"))
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)

    folder = f"hound-v{version}-linux-x64"
    linux = OUT / f"{folder}.tar.gz"
    with open(linux, "wb") as raw, gzip.GzipFile("", "wb", fileobj=raw, mtime=stamp) as packed:
        with tarfile.open(fileobj=packed, mode="w") as tar:
            for name, data, mode in [("hound", (REPO / "dist/hound").read_bytes(), 0o755), *files]:
                entry = tarfile.TarInfo(f"{folder}/{name}")
                entry.size, entry.mode, entry.mtime = len(data), mode, stamp
                tar.addfile(entry, io.BytesIO(data))

    folder = f"hound-v{version}-windows-x64"
    windows = OUT / f"{folder}.zip"
    with zipfile.ZipFile(windows, "w") as archive:
        for name, data, _ in [("hound.exe", (REPO / "dist/hound.exe").read_bytes(), 0), *files]:
            entry = zipfile.ZipInfo(f"{folder}/{name}", time.gmtime(stamp)[:6])
            archive.writestr(entry, data, zipfile.ZIP_DEFLATED)

    sums = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in [linux, windows])
    (OUT / "SHA256SUMS").write_bytes(sums.encode())
    print(sums + f"\ngh release create v{version} --title v{version} --notes-file NOTES.md dist/release/*")


if __name__ == "__main__":
    main()

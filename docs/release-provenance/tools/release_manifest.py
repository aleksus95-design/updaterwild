#!/usr/bin/env python3
"""Create and verify an offline SHA-256 manifest for a release payload."""

import argparse
import hashlib
import os
import re
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path


MANIFEST_NAME = "SHA256SUMS"
STAGING_PREFIX = f".{MANIFEST_NAME}-"
CHUNK_SIZE = 1024 * 1024
MANIFEST_LINE = re.compile(r"([0-9a-f]{64}) \*(.+)\n")
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}


class ManifestError(ValueError):
    """The payload or manifest cannot be used safely."""


def validate_component(name):
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    if (
        not name
        or name.startswith(" ")
        or name.endswith((".", " "))
        or stem in RESERVED_NAMES
        or any(ord(char) < 32 or ord(char) == 127 or char in '<>:"/\\|?*' for char in name)
    ):
        raise ManifestError(f"non-portable path component: {name!r}")
    try:
        name.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ManifestError(f"path component is not valid UTF-8: {name!r}") from exc


def portable_key(path):
    normalized = unicodedata.normalize("NFC", path)
    return unicodedata.normalize("NFC", normalized.casefold())


def is_staging_name(name):
    folded = portable_key(name)
    return folded.startswith(STAGING_PREFIX.casefold()) and folded.endswith(".tmp")


def checked_stat(path):
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ManifestError(f"symbolic link or reparse point: {str(path)!r}")
    return info


def inventory(root):
    if not stat.S_ISDIR(checked_stat(root).st_mode):
        raise ManifestError(f"payload root is not a directory: {str(root)!r}")

    files = {}
    has_manifest = False
    directories = [(root, "")]
    while directories:
        directory, prefix = directories.pop()
        seen_names = set()
        for path in directory.iterdir():
            name = path.name
            validate_component(name)
            relative = prefix + name
            if not prefix and is_staging_name(name):
                raise ManifestError(f"manifest staging path is reserved: {relative!r}")
            folded = portable_key(name)
            if folded in seen_names:
                raise ManifestError(f"portable path collision: {relative!r}")
            seen_names.add(folded)
            mode = checked_stat(path).st_mode
            if not prefix and folded == portable_key(MANIFEST_NAME):
                if name != MANIFEST_NAME or not stat.S_ISREG(mode):
                    raise ManifestError(f"reserved manifest path: {relative!r}")
                has_manifest = True
            elif stat.S_ISDIR(mode):
                directories.append((path, relative + "/"))
            elif stat.S_ISREG(mode):
                if relative == "-":
                    raise ManifestError("top-level file '-' is reserved by sha256sum for standard input")
                files[relative] = path
            else:
                raise ManifestError(f"not a regular file or directory: {relative!r}")
    return files, has_manifest


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_manifest(destination, content):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent, prefix=STAGING_PREFIX, suffix=".tmp", delete=False,
        ) as staged:
            temporary = Path(staged.name)
            staged.write(content)
            staged.flush()
            os.fsync(staged.fileno())

        if os.name == "nt":
            # Windows rename fails if the destination exists.
            temporary.rename(destination)
            temporary = None
        else:
            # POSIX rename can replace the destination. Link the completed file instead.
            os.link(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def create_manifest(root, files, has_manifest):
    if has_manifest:
        raise ManifestError(f"{MANIFEST_NAME} already exists")
    if not files:
        raise ManifestError("payload contains no files")

    content = "".join(f"{sha256(files[name])} *{name}\n" for name in sorted(files))
    publish_manifest(root / MANIFEST_NAME, content.encode("utf-8"))
    print(f"Created {MANIFEST_NAME} for {len(files)} file(s).")
    return 0


def read_manifest(path):
    expected = {}
    seen_files = {portable_key(MANIFEST_NAME)}
    seen_directories = {}
    with path.open("r", encoding="utf-8", newline="\n") as manifest:
        for line_number, line in enumerate(manifest, start=1):
            match = MANIFEST_LINE.fullmatch(line)
            if not match:
                raise ManifestError(f"invalid format on manifest line {line_number}")
            digest, name = match.groups()
            try:
                components = name.split("/")
                for component in components:
                    validate_component(component)
                if is_staging_name(components[0]):
                    raise ManifestError(f"manifest staging path is reserved: {components[0]!r}")
                if name == "-":
                    raise ManifestError("top-level file '-' is reserved by sha256sum for standard input")
            except ManifestError as exc:
                raise ManifestError(f"manifest line {line_number}: {exc}") from exc
            folded = portable_key(name)
            if folded in seen_files or folded in seen_directories:
                raise ManifestError(f"conflicting path on manifest line {line_number}: {name!r}")
            seen_files.add(folded)

            directory = name
            while "/" in directory:
                directory = directory.rsplit("/", 1)[0]
                folded = portable_key(directory)
                if (
                    folded in seen_files
                    or seen_directories.setdefault(folded, directory) != directory
                ):
                    raise ManifestError(f"conflicting directory on manifest line {line_number}: {directory!r}")
            expected[name] = digest
    if not expected:
        raise ManifestError("manifest contains no files")
    return expected


def verify_manifest(root, files, has_manifest):
    if not has_manifest:
        raise ManifestError(f"{MANIFEST_NAME} is missing")
    expected = read_manifest(root / MANIFEST_NAME)

    missing = expected.keys() - files.keys()
    extra = files.keys() - expected.keys()
    changed = [
        name for name in sorted(expected.keys() & files.keys())
        if sha256(files[name]) != expected[name]
    ]
    issues = (
        ("Missing file", sorted(missing)),
        ("Extra file", sorted(extra)),
        ("SHA-256 mismatch", changed),
    )
    for label, paths in issues:
        for name in paths:
            print(f"{label}: {name!r}", file=sys.stderr)
    if missing or extra or changed:
        return 1
    print(f"Verified {len(expected)} file(s).")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("create", "verify"))
    parser.add_argument("directory", type=Path, help="directory containing only the release payload and its manifest")
    args = parser.parse_args(argv)
    try:
        files, has_manifest = inventory(args.directory)
        action = create_manifest if args.command == "create" else verify_manifest
        return action(args.directory, files, has_manifest)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

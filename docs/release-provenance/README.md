# IP and release provenance starter kit

Use this optional kit to keep a verifiable record of the exact files published in
each release and the rights associated with them. It works alongside the existing
release and update process. Keep a distinct archive whenever you publish new
bytes, even if the release tag or asset name stays the same.

## Archive a release

1. Copy the exact final distribution files into a new `payload/` directory.
   Record the distribution channel or variant, such as PvE or PvP. Use separate
   directories for variants that use the same filenames. Keep the payload stable
   during both manifest creation and verification.
2. Record the full Git commit ID, release tag, asset identifiers, and publication
   details using the [provenance template](PROVENANCE.template.md). After publishing,
   compare the actual downloadable bytes with the archived payload and record
   when and how you checked. Record each observation separately if an asset changes.
3. Use the [rights template](RIGHTS.template.md) to record ownership and permissions.
   Use the [third-party notices template](THIRD_PARTY_NOTICES.template.md) for
   external components. Keep public notices and licence texts shipped with the
   release in the payload as distributed. Store private records separately with
   appropriate access controls.
4. Generate and verify the checksum manifest. Preserve it together with the
   payload and metadata in a versioned archive. Keep a separate trusted copy of
   the manifest, for example in a protected backup. The provenance template
   describes how to preserve an optional independent timestamp. Verify an
   archive again after transferring or restoring it.

An example for a PvE release follows.

```text
release-1.2.3-pve/
  PROVENANCE.md
  RIGHTS.md
  THIRD_PARTY_NOTICES.md
  timestamp/                  # Optional timestamp request and response
  payload/
    example.pak
    SHA256SUMS
```

For older material or a suspected unauthorized redistribution, follow the
[retrospective archiving and evidence guide](RETROSPECTIVE_ARCHIVING.md).

## Create and verify a manifest

Run these commands from the repository root with Python 3.9 or later. The tool
uses the standard library, reads large files in chunks, and works offline.

```sh
python3 docs/release-provenance/tools/release_manifest.py create "/path/to/archive/payload"
python3 docs/release-provenance/tools/release_manifest.py verify "/path/to/archive/payload"
```

On Windows, use the Python launcher.

```powershell
py -3 docs/release-provenance/tools/release_manifest.py create "C:\Archives\release-1.2.3-pve\payload"
py -3 docs/release-provenance/tools/release_manifest.py verify "C:\Archives\release-1.2.3-pve\payload"
```

The tool writes `SHA256SUMS` inside the payload directory and excludes that file
from the inventory. Creation requires at least one regular payload file and
refuses to overwrite a manifest. It publishes only a completed manifest. On
Linux, creation requires a filesystem that supports hard links for this step.
The tool reserves names matching `.SHA256SUMS-*.tmp` at the payload root. An
abrupt stop can leave a staging file there. Check that no creation command is
running and confirm it is a leftover before removing it and retrying.
Verification checks the exact recursive inventory of regular files, including
hidden files. Empty directories are allowed and are outside the inventory.

The manifest uses the GNU `sha256sum --binary` layout, with one
`64-digit lowercase SHA-256 *relative/path` record per line, UTF-8 encoding, and
LF line endings. Paths use forward slashes and are sorted for deterministic
output. For a trusted manifest created by this toolkit, GNU
`sha256sum --check SHA256SUMS` can verify listed files when run from the payload
directory. The toolkit's `verify` validates paths and also detects extra files.

Choose a trusted path to a locally controlled payload directory with no writers
active. The tool rejects symbolic links, Windows reparse points, and special
files at or below the payload root. It opens only paths found in the local
inventory. Avoid Windows-restricted characters, control characters, reserved
device names, leading or trailing ASCII spaces, and trailing dots. Names retain
their original spelling. Collisions are checked after Unicode normalization
and case folding. The filename `-` is reserved at the payload root because GNU
`sha256sum` uses it for standard input.

| Exit code | Meaning |
| --- | --- |
| `0` | Manifest created or verified successfully |
| `1` | A file is missing, extra, or has a different SHA-256 |
| `2` | Invalid arguments, malformed manifest, unsafe path or file type, I/O error, or manifest already exists during creation |

Use a manifest from a trusted copy when verifying evidence. If someone replaces
both the payload and its manifest, successful local verification only shows
that the two agree. SHA-256 establishes byte identity and integrity against a
trusted digest. Authorship, ownership, and permission require separate evidence.

## Optional GitHub protection

GitHub Immutable Releases lock the Git tag and release assets after publication
and produce a release attestation. When the repository feature is enabled, it
applies to future releases. Attach the complete asset set to a draft before
publishing it. If the current updater depends on replacing assets under the
same name, validate its download and update behavior with an isolated test
release before considering a rollout. Keep your own archive of the exact release
bytes and accompanying rights records.

[GitHub Immutable Releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)
· [Prevent changes to releases](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes)

## Toolkit licence

The [MIT licence](LICENSE) covers only the files supplied as part of this
starter kit in this directory. Existing repository content, release assets, and
third-party material remain subject to their own terms and permissions.

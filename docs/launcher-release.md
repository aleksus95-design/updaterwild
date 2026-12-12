# MIDWAY launcher updates and recovery

## Recover from an “Access denied” update loop on Windows

The 1.0.6 release documented a recovery for MIDWAY 1.0.4 and 1.0.5 when the
old updater repeatedly reports “Access denied” (Отказано в доступе).

1. Close all MIDWAY windows.
2. Download `MIDWAY.exe` from the official launcher release into a **separate folder**, such as `Downloads\MIDWAY-1.0.8`. [Official 1.0.8 release](https://github.com/aleksus95-design/updaterwild/releases/tag/launcher-2026.11.22.3018)
3. Open that folder and run the newly downloaded `MIDWAY.exe` directly. An old shortcut may reopen the affected copy.

The fix takes effect in the new executable. You can leave antivirus protection
enabled and keep your installed mods and game settings. [Original 1.0.6 instructions](https://github.com/aleksus95-design/updaterwild/blob/d5d4232baf9b91bda5f0a3566cbdbf8c58aa5b95/README.md#L9-L17)

## Check the distribution commit before tagging

Use the intended Rust version, legacy build and full commit ID from the release
candidate. The following example checks the 1.0.8 distribution in a local clone
using Bash, Git, jq and GNU `sha256sum`. Start a fresh Bash shell for these
checks. A failed check exits that shell.

```bash
set -euo pipefail
rust_version=1.0.8
build=2026.11.22.3018
dist=eb6496bb7cae33413986d8c5dcbff0b0a1dc0e16
repo=aleksus95-design/updaterwild
tag="launcher-$build"
primary="https://github.com/$repo/releases/download/$tag/MIDWAY.exe"
size=$(git cat-file -s "$dist:MIDWAY.exe")
sum=$(git cat-file blob "$dist:MIDWAY.exe" | sha256sum)
sha=${sum%% *}

git show "$dist:midway-rust-update.json" | jq -e \
  --arg v "$rust_version" --arg url "$primary" --arg sha "$sha" --argjson n "$size" '
  .version == $v and (.platforms["windows-x86_64"] |
    .url == $url and .sha256 == $sha and .size == $n and
    (.signature | type == "string" and length > 0))'

git show "$dist:launcher_update.json" | jq -e \
  --arg v "$build" --arg url "$primary" --arg sha "$sha" --argjson n "$size" '
  .version == $v and .channel == "plain" and .url == $url and
  .urls[0] == $url and (.urls | length >= 2) and .sha256 == $sha and
  .size == $n and .package_format == "exe" and .launch_exe == "MIDWAY.exe"'

# All four launcher paths and all four legacy feed paths serve identical copies in 1.0.8.
for name in MIDWAY-GitHub.exe DUNE_Launcher.exe SCUM_Official_Launcher.exe; do
  git diff --exit-code "$dist:MIDWAY.exe" "$dist:$name"
done
for name in launcher_update_manifest.json launcher_github_update.json launcher_github_update_manifest.json; do
  git diff --exit-code "$dist:launcher_update.json" "$dist:$name"
done
```

Compare the release candidate's `MIDWAY.exe` size and SHA-256 with `$size` and
`$sha` before uploading. Verify the updater signature with the release signing
process and its trusted public key. The feed check above only checks that a
signature is present. `MIDWAY-Setup.exe` is a separate artifact with its own digest.

## Check the tag and release asset

For a new release, point the new tag at the verified distribution commit.
Stage the launcher release and check its assets before making the feeds on
the distribution branch visible to clients.

Use the GitHub release metadata to compare the uploaded `MIDWAY.exe` with the
verified commit. This command reads public metadata and requires `curl`. Run
it once the release is available and before directing clients to the new feed.

```bash
curl -fsSL "https://api.github.com/repos/$repo/releases/tags/$tag" | jq -e \
  --arg tag "$tag" --arg url "$primary" --arg sha "sha256:$sha" --argjson n "$size" '
  .tag_name == $tag and .draft == false and .prerelease == false and
  ([.assets[] | select(.name == "MIDWAY.exe")] |
    length == 1 and (.[0] | .state == "uploaded" and
      .browser_download_url == $url and .size == $n and .digest == $sha))'
```

When the tag is available locally, verify its target as well. This last check
**fails for the historical 3018 example**, demonstrating the mismatch.

```bash
test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$dist"
```

Tags ending in 3011 through 3018 each contain the previous Rust feed. For
3018 the tag resolves to `9ca0617894a77ccab9dee4f248016aa41398a02d`, whose feed
advertises 1.0.7. The 1.0.8 distribution is `eb6496bb7cae33413986d8c5dcbff0b0a1dc0e16`.
Its `MIDWAY.exe` is 30,887,936 bytes with SHA-256
`3e9b3759d9fd16f81974eef387fed366035b0d710729b003f324ad2e21f12f49`.
Use the distribution commit to inspect or recover those bytes. Preserve existing
tags and releases. [3018 tag snapshot](https://github.com/aleksus95-design/updaterwild/tree/launcher-2026.11.22.3018) · [1.0.8 distribution](https://github.com/aleksus95-design/updaterwild/tree/eb6496bb7cae33413986d8c5dcbff0b0a1dc0e16)

## Validate a version-specific legacy fallback

The 3017 and 3018 legacy feeds both list `raw.githubusercontent.com` at
`main/MIDWAY.exe` as their second URL. If a client retains the 3017 feed and
tries this URL after `main` advances to 3018, the downloaded bytes fail the
3017 hash check. The cache and retry behavior of deployed clients is unknown.

For a future release, stage the final `MIDWAY.exe` in a reachable commit first.
A candidate fallback is `https://raw.githubusercontent.com/OWNER/REPO/FULL_COMMIT_ID/MIDWAY.exe`
using that earlier commit. The feed can then reference the exact bytes without
embedding its own commit ID. Preserve the existing feed names, primary URL
position, channel and executable format expected by legacy clients. Set the
size and SHA-256 to the values of the version-specific executable.

Before adopting the URL, test each supported legacy updater with a saved feed
in an isolated Windows installation. Make the primary URL unavailable in the
test, advance the test channel to a second build, and confirm the old feed still
retrieves the first build through the fallback and accepts its exact size and
SHA-256. Also serve different bytes and confirm the client rejects them and
preserves the working installation. Keep the current fallback until those
compatibility checks pass.

# Reconstruct historical releases and preserve evidence

## Build a historical archive

1. Gather the earliest available original bytes from authorized backups,
   retained build outputs, or an official distribution source. Preserve each
   distinct copy and its source reference. When only a tag, a screenshot, or
   release metadata survives, record that evidence and mark missing bytes
   `UNKNOWN`.
2. Record the original publication time if a source supports it. Record
   collection, hashing and optional timestamping at their actual times.
   Preserve existing tags and records. Identify who reconstructed each
   snapshot, the sources used, and the basis for connecting them to a release.
3. Separate surviving release bytes, current downloads, and new builds.
   Keep a rebuild as a separately dated reconstruction with its own manifest.
   Link a byte-identical result to a historical release only when an
   independently preserved copy or digest supports the comparison. A current
   download taken from an older release URL is evidence of what the URL
   served at collection time.
4. Hash copies in a stable payload directory and preserve exact originals,
   the generated manifest, the [provenance record](PROVENANCE.template.md),
   and the [rights record](RIGHTS.template.md). Give distinct captures separate
   snapshot IDs, including when a release tag and an asset filename match.
   Use `UNKNOWN` for unresolved fields and preserve conflicting records
   together with their sources.

## Document a possible unauthorized redistribution

1. Identify the specific original component and version. Preserve the best
   available original, attributable development or release records, and the
   actual terms or grants that may apply, including their dates and scope.
2. Collect only material you are authorized to access and preserve. Record
   the URL, observed listing or file version, time and time zone, collection
   method, and any relevant provider identifiers. Save the original capture
   and a SHA-256 digest if bytes are available. Keep notes on where each
   original is stored, who obtained it, and any transfers or verification
   checks. Work from separate copies and restrict access to evidence.
3. Compare exact files or identified package members. Matching SHA-256
   digests support byte identity. Similar names, features, or screenshots
   support only those observations. Different package digests can coexist with
   identical files inside, so record which bytes each digest covers. Record
   competing explanations such as a shared source or independent grant as
   unresolved unless you have evidence.
4. Establish authorship, rights, permission and the authority to act
   separately. Share only necessary evidence with the appropriate rights holder
   or authorized reviewer. Preserve private material in the evidence archive
   and use redacted copies for sharing when appropriate.

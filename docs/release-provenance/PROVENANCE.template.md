# Release provenance record

Record one snapshot per set of published bytes. Use `UNKNOWN` for missing
information. Use ISO 8601 timestamps with an explicit UTC offset when known.
Keep the date of the original event distinct from the later date when someone
observed, copied, hashed, or timestamped it.

| Field | Value |
| --- | --- |
| Project and version | UNKNOWN |
| Distribution channel or variant | UNKNOWN |
| Snapshot ID and previous snapshot ID, if any | UNKNOWN |
| Record type (contemporaneous or retrospective) | UNKNOWN |
| Canonical repository URL | UNKNOWN |
| Git tag and full commit ID resolved from that tag | UNKNOWN |
| Verified source revision used to build the distributed artifacts and evidence reference | UNKNOWN |
| Build inputs or source reference | UNKNOWN |
| Build procedure or CI run URL and run ID | UNKNOWN |
| Original publication time and source | UNKNOWN |
| Release URL, provider release ID, and tag | UNKNOWN |
| Retrieval time and method | UNKNOWN |
| Record author and date | UNKNOWN |
| Rights and third-party notice references | UNKNOWN |

## Published files

Copy the exact distribution bytes into the payload directory and preserve
`payload/SHA256SUMS` as the complete checksum inventory. Add one row per
published asset. Include an asset ID or other version-specific identifier
where available, since a filename or release URL may refer to different bytes
over time. Record a byte comparison separately from the build source revision.
Use `UNKNOWN` for the build source revision when the available evidence only
identifies where the tag points.

| Payload path | Original asset name | Asset URL and ID | Size (bytes) | Observed provider digest, if reported | Compared with downloaded bytes at |
| --- | --- | --- | --- | --- | --- |
| UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

## Manifest and independent timestamp

| Field | Value |
| --- | --- |
| Manifest location and SHA-256 of exact manifest bytes | UNKNOWN |
| Manifest creation time and tool version or Git revision | UNKNOWN |
| Verification time, result, and verification log reference | UNKNOWN |
| Timestamp target and digest | UNKNOWN |
| Timestamp authority, token location, and token time | UNKNOWN |
| Token verification time, result, and trust-chain reference | UNKNOWN |

An independent timestamp is optional. For an RFC 3161 timestamp, timestamp the
digest of the exact manifest bytes. Preserve the request, response or token,
and trust information needed to verify the signer and match the message imprint
to the preserved manifest. Record what you verified and when. If release
metadata or rights documents also need timestamp evidence, preserve and
timestamp their own digest record separately. A verified token establishes the
authority's attested time for the matching digest. Use independent records to
support original publication dates and rights claims.

[RFC 3161 Time-Stamp Protocol](https://www.rfc-editor.org/rfc/rfc3161)

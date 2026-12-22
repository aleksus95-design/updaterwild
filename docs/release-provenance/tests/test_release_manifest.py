import errno
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock


TOOL = Path(__file__).resolve().parents[1] / "tools" / "release_manifest.py"
MANIFEST_NAME = "SHA256SUMS"
TOOL_SPEC = importlib.util.spec_from_file_location("release_manifest", TOOL)
MANIFEST_TOOL = importlib.util.module_from_spec(TOOL_SPEC)
TOOL_SPEC.loader.exec_module(MANIFEST_TOOL)


def manifest_line(name, contents=b""):
    digest = hashlib.sha256(contents).hexdigest()
    return f"{digest} *{name}\n".encode("utf-8")


class ReleaseManifestTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.sandbox = Path(temporary.name)
        self.payload = self.sandbox / "payload with spaces"
        self.payload.mkdir()
        self.manifest = self.payload / MANIFEST_NAME

    def put(self, name, contents=b""):
        path = self.payload / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        return path

    def cli(self, operation, status, directory=None):
        result = subprocess.run(
            [sys.executable, str(TOOL), operation, str(directory or self.payload)],
            cwd=self.sandbox,
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(status, result.returncode, result.stdout + result.stderr)
        return (result.stdout + result.stderr).decode("utf-8", errors="replace")

    def symlink(self, link, target, is_directory=False):
        try:
            link.symlink_to(target, target_is_directory=is_directory)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"Symlink creation unavailable: {exc}")

    def test_create_and_verify_sorted_utf8_manifest(self):
        contents = {
            "z.dat": b"data",
            "mods/über mod.pak": b"\x00\xff\r\n",
            "mods/SHA256SUMS": b"nested file",
            "mods/cafe\u0301.pak": b"decomposed name retained",
            ".metadata": b"",
        }
        for name, data in contents.items():
            self.put(name, data)
        (self.payload / "empty").mkdir()

        self.cli("create", 0)
        expected = b"".join(manifest_line(name, contents[name]) for name in sorted(contents))
        self.assertEqual(expected, self.manifest.read_bytes())
        self.cli("verify", 0)
        for name, data in contents.items():
            self.assertEqual(data, (self.payload / name).read_bytes())

        moved = self.sandbox / "copied archive"
        moved.mkdir()
        for name in sorted(contents):
            target = moved / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents[name])
        self.cli("create", 0, moved)
        self.assertEqual(expected, (moved / MANIFEST_NAME).read_bytes())
        self.cli("verify", 0, moved)

    def test_hashes_a_multimegabyte_binary_file(self):
        block = bytes(range(256)) * 4096
        path = self.payload / "large.pak"
        with path.open("wb") as stream:
            for _ in range(9):
                stream.write(block)
            stream.write(b"\xff\x01")

        self.cli("create", 0)
        self.assertEqual(manifest_line("large.pak", block * 9 + b"\xff\x01"), self.manifest.read_bytes())
        self.cli("verify", 0)

    def test_refuses_to_replace_an_existing_manifest(self):
        self.put("mod.pak", b"original")
        self.cli("create", 0)
        original = self.manifest.read_bytes()
        self.put("mod.pak", b"changed")

        self.cli("create", 2)
        self.assertEqual(original, self.manifest.read_bytes())

    def test_write_failure_leaves_manifest_creation_retryable(self):
        self.put("mod.pak", b"original")
        failure = OSError(errno.ENOSPC, "synthetic storage failure")

        with mock.patch.object(MANIFEST_TOOL.os, "fsync", side_effect=failure):
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(2, MANIFEST_TOOL.main(["create", str(self.payload)]))

        self.assertIn("synthetic storage failure", errors.getvalue())
        self.assertEqual({"mod.pak"}, {p.name for p in self.payload.iterdir()})
        self.cli("create", 0)
        self.cli("verify", 0)

    def test_interrupted_staging_file_is_not_included_in_manifest(self):
        self.put("mod.pak")
        leftover = self.put(".SHA256SUMS-interrupted.tmp", b"incomplete manifest")
        message = self.cli("create", 2)
        self.assertIn("manifest staging path is reserved", message)
        self.assertFalse(self.manifest.exists())
        self.assertEqual(b"incomplete manifest", leftover.read_bytes())

    def test_publish_never_replaces_manifest_created_after_inventory(self):
        self.put("mod.pak", b"original")
        competing_manifest = b"manifest from another writer\n"

        def finish_other_writer(_descriptor):
            self.manifest.write_bytes(competing_manifest)

        with mock.patch.object(MANIFEST_TOOL.os, "fsync", side_effect=finish_other_writer):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(2, MANIFEST_TOOL.main(["create", str(self.payload)]))

        self.assertEqual(competing_manifest, self.manifest.read_bytes())
        self.assertEqual({"mod.pak", MANIFEST_NAME}, {p.name for p in self.payload.iterdir()})

    def test_verify_reports_missing_changed_and_extra_files(self):
        missing = self.put("missing.pak", b"original")
        self.put("changed.pak", b"original")
        self.cli("create", 0)
        missing.unlink()
        self.put("changed.pak", b"modified")
        self.put("extra.pak", b"extra")

        message = self.cli("verify", 1)
        for name in ("missing.pak", "changed.pak", "extra.pak"):
            self.assertIn(name, message)

    def test_missing_manifest_is_an_error(self):
        self.put("mod.pak")
        self.cli("verify", 2)

    def test_empty_payload_is_an_error(self):
        (self.payload / "empty").mkdir()
        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())

    def test_create_rejects_reserved_root_dash(self):
        self.put("-")
        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())

    def test_invalid_archive_root_is_an_error(self):
        for root in (self.sandbox / "missing", self.put("file.pak")):
            with self.subTest(root=root.name):
                self.cli("create", 2, root)
                self.cli("verify", 2, root)

    def test_invalid_manifest_encoding_and_record_format(self):
        valid = manifest_line("mod.pak")
        self.put("mod.pak")
        invalid_manifests = {
            "empty": b"",
            "UTF-8 BOM": b"\xef\xbb\xbf" + valid,
            "invalid UTF-8": manifest_line("name.pak").replace(b"name", b"\xff"),
            "LF missing": valid.rstrip(b"\n"),
            "CRLF": valid.replace(b"\n", b"\r\n"),
            "malformed digest": b"0" * 63 + valid[64:],
            "blank line": valid + b"\n",
            "duplicate": valid + valid,
            "case collision": valid + manifest_line("MOD.PAK"),
            "normalization collision": manifest_line("über.pak") + manifest_line("u\u0308ber.pak"),
            "directory case collision": manifest_line("MODS/a.pak") + manifest_line("mods/b.pak"),
            "file used as directory": valid + manifest_line("mod.pak/child.pak"),
            "directory used as file": manifest_line("mod.pak/child.pak") + valid,
        }
        for violation, data in invalid_manifests.items():
            with self.subTest(violation=violation):
                self.manifest.write_bytes(data)
                self.cli("verify", 2)

    def test_rejects_nonportable_and_self_referential_manifest_paths(self):
        self.put("mod.pak")
        outside = self.sandbox / "outside.pak"
        outside.write_bytes(b"fixture outside the archive")
        invalid_paths = (
            "../outside.pak",
            outside.as_posix(),
            "C:/outside.pak",
            "mods\\file.pak",
            "mods//file.pak",
            "mods/./file.pak",
            "mods/../file.pak",
            "mods/CON.pak",
            "mods/COM1.pak",
            "mods/ leading.pak",
            "mods/name.",
            "mods/name ",
            "mods/tab\tname",
            "-",
            MANIFEST_NAME,
            MANIFEST_NAME.lower(),
            f"{MANIFEST_NAME}/child.pak",
            ".SHA256SUMS-interrupted.tmp",
        )
        for name in invalid_paths:
            with self.subTest(name=name):
                self.manifest.write_bytes(manifest_line(name, outside.read_bytes()))
                self.cli("verify", 2)
        self.assertEqual(b"fixture outside the archive", outside.read_bytes())

    @unittest.skipUnless(os.name == "posix", "requires POSIX filename semantics")
    def test_create_rejects_nonportable_on_disk_names(self):
        self.put("mod.pak")
        for name in (
            "name\\with slash.pak", "aux.pak", "file?.pak", "file.pak ",
            " mod.pak",
        ):
            with self.subTest(name=name):
                unsafe = self.put(name)
                self.cli("create", 2)
                self.assertFalse(self.manifest.exists())
                unsafe.unlink()

    def test_create_rejects_colliding_directory_names(self):
        self.put("mods/one.pak")
        if (self.payload / "MODS").exists():
            self.skipTest("case-insensitive file system")
        self.put("MODS/two.pak")

        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())

    def test_create_rejects_normalized_name_collision(self):
        self.put("über.pak")
        if (self.payload / "u\u0308ber.pak").exists():
            self.skipTest("file system aliases equivalent Unicode names")
        self.put("u\u0308ber.pak")

        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())

    def test_rejects_symlink_to_file_during_create_and_verify(self):
        outside = self.sandbox / "outside.pak"
        outside.write_bytes(b"outside")
        link = self.payload / "linked.pak"
        self.symlink(link, outside)
        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())

        self.manifest.write_bytes(manifest_line(link.name, b"outside"))
        self.cli("verify", 2)
        self.assertEqual(b"outside", outside.read_bytes())

    def test_rejects_symlink_to_directory(self):
        outside = self.sandbox / "outside"
        outside.mkdir()
        self.symlink(self.payload / "linked-dir", outside, is_directory=True)

        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())

    @unittest.skipUnless(os.name == "nt", "requires Windows directory junctions")
    def test_rejects_windows_directory_junction(self):
        outside = self.sandbox / "outside"
        outside.mkdir()
        (outside / "outside.pak").write_bytes(b"outside")
        result = subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", "junction", r"..\outside"],
            cwd=self.payload, capture_output=True, check=False, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(b"outside", (self.payload / "junction" / "outside.pak").read_bytes())

        self.cli("create", 2)
        self.assertFalse(self.manifest.exists())
        self.manifest.write_bytes(manifest_line("junction/outside.pak", b"outside"))
        self.cli("verify", 2)
        self.assertEqual(b"outside", (outside / "outside.pak").read_bytes())

    def test_rejects_manifest_symlink(self):
        self.put("mod.pak")
        outside = self.sandbox / "outside-manifest"
        original = manifest_line("mod.pak")
        outside.write_bytes(original)
        self.symlink(self.manifest, outside)

        self.cli("verify", 2)
        self.cli("create", 2)
        self.assertEqual(original, outside.read_bytes())

    @unittest.skipUnless(shutil.which("sha256sum"), "sha256sum not installed")
    def test_interoperates_with_sha256sum_binary_format(self):
        self.put("mods/test mod.pak", b"\x00\x01\xff")
        self.cli("create", 0)
        subprocess.run(
            ["sha256sum", "-c", MANIFEST_NAME], cwd=self.payload,
            capture_output=True, check=True, timeout=30,
        )
        result = subprocess.run(
            ["sha256sum", "-b", "mods/test mod.pak"], cwd=self.payload,
            capture_output=True, check=True, timeout=30,
        )
        self.assertEqual(result.stdout, self.manifest.read_bytes())
        self.manifest.write_bytes(result.stdout)
        self.cli("verify", 0)


if __name__ == "__main__":
    unittest.main()

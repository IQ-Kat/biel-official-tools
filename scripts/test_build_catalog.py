#!/usr/bin/env python3
"""Unit tests for scripts/build_catalog.py (100% Python Standard Library)."""

from __future__ import annotations

import hashlib
import json
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_catalog as bc  # noqa: E402


def _make_manifest(
    tool_uid: str = "bitz_alpha01",
    tool_id: str = "alpha_tool",
    version: str = "1.0.0",
    display_name: str = "Alpha Tool",
    runtime: str = "py",
    tags: list[str] | None = None,
    risk: str = "ReadOnly",
    extra_tools: list[dict] | None = None,
) -> dict:
    tools = [
        {
            "name": "ping",
            "description": "Health ping",
            "risk": risk,
            "params_schema": {"type": "object", "properties": {}},
        }
    ]
    if extra_tools:
        tools.extend(extra_tools)
    return {
        "schema_version": 2,
        "tool_uid": tool_uid,
        "tool_id": tool_id,
        "version": version,
        "display_name": display_name,
        "summary": f"Summary for {display_name}",
        "author": "Biel Team",
        "license": "Apache-2.0",
        "tags": ["document", "pdf_tool"] if tags is None else tags,
        "runner": {
            "kind": "oneshot_stdio",
            "runtime": runtime,
            "entrypoint": "main.py",
            "timeout_ms": 8000,
            "memory_limit_mb": 256,
        },
        "health_check": {"mode": "smoke_tool", "tool_name": "ping", "sample_args": {}},
        "tools": tools,
    }


def _write_bitz(
    path: Path,
    manifest: dict | None,
    extra_entries: list[tuple[str, bytes]] | None = None,
    symlink_name: str | None = None,
) -> str:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if manifest is not None:
            info = zipfile.ZipInfo("manifest.json")
            info.date_time = (1980, 1, 1, 0, 0, 0)
            zf.writestr(info, json.dumps(manifest, indent=2).encode("utf-8"))
        for name, data in extra_entries or [("main.py", b"print('ok')\n")]:
            info = zipfile.ZipInfo("entry")
            info.filename = name
            info.date_time = (1980, 1, 1, 0, 0, 0)
            zf.writestr(info, data)
        if symlink_name is not None:
            sym = zipfile.ZipInfo(symlink_name)
            sym.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(sym, b"/etc/passwd")
    return hashlib.sha256(path.read_bytes()).hexdigest()


class BuildCatalogTests(unittest.TestCase):
    def test_local_dir_builds_biel_and_bieldev_compatible_catalog(self) -> None:
        expected_item_keys = {
            "toolUid",
            "toolId",
            "displayName",
            "summary",
            "author",
            "license",
            "version",
            "downloadUrl",
            "sha256",
            "maxRisk",
            "runtime",
            "tags",
            "archiveSizeBytes",
            "changelog",
            "releaseNotes",
            "releasedAt",
        }
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            out_path = Path(tmp) / "catalog.json"

            m_zeta = _make_manifest(
                tool_uid="bitz_zeta002",
                tool_id="zeta_tool",
                version="0.4.2",
                display_name="Zeta Tool",
                runtime="native_bin",
                tags=["security"],
                risk="ReadOnly",
                extra_tools=[
                    {
                        "name": "apply_rule",
                        "description": "Gated action",
                        "risk": "Gated",
                        "params_schema": {"type": "object", "properties": {}},
                    }
                ],
            )
            m_alpha = _make_manifest(
                tool_uid="bitz_alpha01",
                tool_id="alpha_tool",
                version="1.2.0",
                display_name="Alpha Tool",
                runtime="py",
                tags=["document", "pdf_reader"],
                risk="Ambient",
            )
            sha_z = _write_bitz(dist / "zeta_tool-0.4.2.bitz", m_zeta)
            sha_a = _write_bitz(dist / "alpha_tool-1.2.0.bitz", m_alpha)

            code = bc.main(["--local-dir", str(dist), "--output", str(out_path)])
            self.assertEqual(code, 0)

            raw_text = out_path.read_text(encoding="utf-8")
            self.assertTrue(raw_text.endswith("\n"))
            doc = json.loads(raw_text)

            self.assertEqual(set(doc.keys()), {"catalog_version", "tools"})
            self.assertEqual(doc["catalog_version"], 2)
            self.assertEqual(len(doc["tools"]), 2)

            # Sorted deterministically by toolUid ascending
            first, second = doc["tools"]
            self.assertEqual(first["toolUid"], "bitz_alpha01")
            self.assertEqual(second["toolUid"], "bitz_zeta002")

            self.assertEqual(set(first.keys()), expected_item_keys)
            self.assertEqual(set(second.keys()), expected_item_keys)
            self.assertNotIn("authorPubkey", first)
            self.assertNotIn("author_pubkey", first)

            self.assertEqual(first["version"], "1.2.0")
            self.assertEqual(first["sha256"], sha_a)
            self.assertEqual(first["maxRisk"], "Ambient")
            self.assertEqual(first["runtime"], "py")
            self.assertEqual(first["tags"], ["document", "pdf_reader"])
            self.assertTrue(first["downloadUrl"].startswith("https://"))
            self.assertEqual(first["archiveSizeBytes"], (dist / "alpha_tool-1.2.0.bitz").stat().st_size)
            self.assertEqual(first["releasedAt"], 0)

            self.assertEqual(second["version"], "0.4.2")
            self.assertEqual(second["sha256"], sha_z)
            self.assertEqual(second["maxRisk"], "Gated")
            self.assertEqual(second["tags"], ["security"])

    def test_semver_resolution_prefers_numeric_highest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            for ver in ("1.0.0", "1.10.0", "1.2.0"):
                manifest = _make_manifest(
                    tool_uid="bitz_semv001",
                    tool_id="semver_tool",
                    version=ver,
                    display_name="SemVer Tool",
                )
                _write_bitz(dist / f"semver_tool-{ver}.bitz", manifest)

            entries = bc.collect_local_entries(dist)
            doc = bc.build_catalog_doc(entries)
            self.assertEqual(len(doc["tools"]), 1)
            self.assertEqual(doc["tools"][0]["version"], "1.10.0")

    def test_output_is_byte_for_byte_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            _write_bitz(
                dist / "b-2.0.0.bitz",
                _make_manifest("bitz_bbb0002", "b_tool", "2.0.0", "Tool B", tags=["ai"]),
            )
            _write_bitz(
                dist / "a-1.0.0.bitz",
                _make_manifest("bitz_aaa0001", "a_tool", "1.0.0", "Tool A", tags=["data"]),
            )
            out1 = Path(tmp) / "cat1.json"
            out2 = Path(tmp) / "cat2.json"

            self.assertEqual(bc.main(["--local-dir", str(dist), "--output", str(out1)]), 0)
            self.assertEqual(bc.main(["--local-dir", str(dist), "--output", str(out2)]), 0)
            self.assertEqual(out1.read_bytes(), out2.read_bytes())

    def test_github_mode_filters_draft_prerelease_and_catalog_latest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pkg_v1 = tmp_dir / "demo-1.0.0.bitz"
            pkg_v2 = tmp_dir / "demo-1.2.0.bitz"
            pkg_pre = tmp_dir / "demo-2.0.0.bitz"
            _write_bitz(pkg_v1, _make_manifest("bitz_demo001", "demo", "1.0.0", "Demo"))
            sha_v2 = _write_bitz(pkg_v2, _make_manifest("bitz_demo001", "demo", "1.2.0", "Demo"))
            _write_bitz(pkg_pre, _make_manifest("bitz_demo001", "demo", "2.0.0", "Demo"))

            asset_map = {
                "https://example.com/demo-1.0.0.bitz": pkg_v1.read_bytes(),
                "https://example.com/demo-1.2.0.bitz": pkg_v2.read_bytes(),
                "https://example.com/demo-2.0.0.bitz": pkg_pre.read_bytes(),
            }
            fake_releases = [
                {"tag_name": "catalog-latest", "draft": False, "prerelease": False, "assets": []},
                {
                    "tag_name": "demo-v9.0.0",
                    "draft": True,
                    "prerelease": False,
                    "published_at": "2026-12-01T00:00:00Z",
                    "assets": [{"name": "demo-1.0.0.bitz", "browser_download_url": "https://example.com/demo-1.0.0.bitz"}],
                },
                {
                    "tag_name": "demo-v2.0.0",
                    "draft": False,
                    "prerelease": True,
                    "published_at": "2026-12-02T00:00:00Z",
                    "assets": [{"name": "demo-2.0.0.bitz", "browser_download_url": "https://example.com/demo-2.0.0.bitz"}],
                },
                {
                    "tag_name": "demo-v1.0.0",
                    "draft": False,
                    "prerelease": False,
                    "published_at": "2026-01-10T00:00:00Z",
                    "body": "Initial release",
                    "assets": [{"name": "demo-1.0.0.bitz", "browser_download_url": "https://example.com/demo-1.0.0.bitz"}],
                },
                {
                    "tag_name": "demo-v1.2.0",
                    "draft": False,
                    "prerelease": False,
                    "published_at": "2026-06-15T12:00:00Z",
                    "body": "+ Added export",
                    "assets": [
                        {"name": "README.txt", "browser_download_url": "https://example.com/readme.txt"},
                        {"name": "demo-1.2.0.bitz", "browser_download_url": "https://example.com/demo-1.2.0.bitz"},
                    ],
                },
            ]

            def fake_download(url: str, dest: Path, _token: str | None) -> None:
                dest.write_bytes(asset_map[url])

            with (
                mock.patch.object(bc, "fetch_all_releases", return_value=fake_releases),
                mock.patch.object(bc, "download_asset", side_effect=fake_download),
            ):
                doc = bc.build_catalog_doc(bc.collect_github_entries("IQ-Kat/biel-official-tools", None))

            self.assertEqual(len(doc["tools"]), 1)
            tool = doc["tools"][0]
            self.assertEqual(tool["version"], "1.2.0")
            self.assertEqual(tool["sha256"], sha_v2)
            self.assertEqual(tool["changelog"], "+ Added export")
            self.assertEqual(tool["releasedAt"], 1781524800)

    def test_rejects_corrupt_missing_manifest_and_unsafe_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            corrupt = root / "corrupt.bitz"
            corrupt.write_bytes(b"not-a-zip")
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(corrupt)

            no_manifest = root / "missing.bitz"
            _write_bitz(no_manifest, None)
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(no_manifest)

            traversal = root / "slip.bitz"
            _write_bitz(traversal, _make_manifest(), extra_entries=[("../evil.py", b"x")])
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(traversal)

            backslash = root / "bslash.bitz"
            _write_bitz(backslash, _make_manifest(), extra_entries=[(r"sub\file.py", b"x")])
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(backslash)

            absolute = root / "abs.bitz"
            _write_bitz(absolute, _make_manifest(), extra_entries=[("/etc/passwd", b"x")])
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(absolute)

            symlink = root / "sym.bitz"
            _write_bitz(symlink, _make_manifest(), symlink_name="link_out")
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(symlink)

            forbidden = root / "pycache.bitz"
            _write_bitz(forbidden, _make_manifest(), extra_entries=[("__pycache__/a.pyc", b"x")])
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(forbidden)

            duplicate = root / "dup.bitz"
            _write_bitz(
                duplicate,
                _make_manifest(),
                extra_entries=[("main.py", b"a"), ("main.py", b"b")],
            )
            with self.assertRaises(bc.CatalogError):
                bc.inspect_bitz_file(duplicate)

    def test_rejects_invalid_semver_and_taxonomy_and_cli_fails_nonzero(self) -> None:
        for bad_ver in ("v1.0.0", "01.0.0", "1.0.0-beta.1", "1.2", "publish_1.0.0"):
            with self.assertRaises(bc.CatalogError, msg=f"Should reject {bad_ver}"):
                bc.parse_semver(bad_ver)

        with self.assertRaises(bc.CatalogError):
            bc.validate_tags(["not_a_genus"])
        with self.assertRaises(bc.CatalogError):
            bc.validate_tags(["document", "document"])
        with self.assertRaises(bc.CatalogError):
            bc.validate_tags(["document", "Bad__Slug"])
        with self.assertRaises(bc.CatalogError):
            bc.validate_tags(["document", "pdf", "extra"])

        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            _write_bitz(dist / "bad.bitz", _make_manifest(version="v1.0.0"))
            out_path = Path(tmp) / "catalog.json"
            exit_code = bc.main(["--local-dir", str(dist), "--output", str(out_path)])
            self.assertNotEqual(exit_code, 0)
            self.assertFalse(out_path.exists())

    def test_conflicting_duplicate_version_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            _write_bitz(
                dist / "one.bitz",
                _make_manifest("bitz_dup0001", "dup_tool", "1.0.0", "Dup"),
                extra_entries=[("main.py", b"print(1)\n")],
            )
            _write_bitz(
                dist / "two.bitz",
                _make_manifest("bitz_dup0001", "dup_tool", "1.0.0", "Dup"),
                extra_entries=[("main.py", b"print(2)\n")],
            )
            entries = bc.collect_local_entries(dist)
            with self.assertRaises(bc.CatalogError):
                bc.build_catalog_doc(entries)


if __name__ == "__main__":
    unittest.main()

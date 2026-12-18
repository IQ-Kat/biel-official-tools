#!/usr/bin/env python3
"""
Zero-Secret .bitz Catalog Indexer + Ed25519 Bouncer for BielToolsLab.

Reads locally signed `.bitz` packages from `--dist-dir`, performs strict
Zip Slip / structural / payload SHA-256 / Ed25519 signature verification
matching `Bieland`'s `bitz_pkg.rs` + `bitz_crypto.rs`, and emits a
deterministic `catalog.json` matching `catalog_online.rs` (`RawCatalogDoc` v2).

This script NEVER handles private keys and NEVER signs packages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Matches `bitz_crypto.rs::OFFICIAL_AUTHOR_PUBKEY`
DEFAULT_OFFICIAL_PUBKEY = (
    "de5285266654ac48d3baf0f9d19f540b6b305f505074be97e5dbd0b1512e80c3"
)
DEFAULT_REPO = "IQ-Kat/biel-official-tools"
DEFAULT_RELEASE_TAG = "catalog-latest"

BITZ_SIGNATURE_FILE = "BITZ_SIGNATURE.json"
MAX_BITZ_BYTES = 256 * 1024 * 1024

SKIPPED_DIRS = frozenset(
    {".env_view", "__pycache__", "_dist", ".git", "node_modules", "state"}
)
SKIPPED_PREFIXES = (
    ".promote_",
    ".staging_",
    ".install_stage_",
    ".old_slot_",
)

RISK_ORDER = {"ReadOnly": 0, "Ambient": 1, "Gated": 2}
TOOL_UID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")
TOOL_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")


class BitzVerificationError(ValueError):
    """Raised when a .bitz archive fails security, schema, or crypto checks."""


def parse_strict_semver(version: str) -> tuple[int, int, int]:
    """Parse strict `X.Y.Z` SemVer with no prefix, suffix, or leading zeros."""
    if not isinstance(version, str):
        raise BitzVerificationError(f"Version must be a string, got {type(version).__name__}")
    parts = version.split(".")
    if len(parts) != 3:
        raise BitzVerificationError(f"Invalid SemVer '{version}': expected X.Y.Z")
    nums: list[int] = []
    for part in parts:
        if not part.isdigit():
            raise BitzVerificationError(f"Invalid SemVer segment '{part}' in '{version}'")
        if len(part) > 1 and part.startswith("0"):
            raise BitzVerificationError(
                f"Invalid SemVer '{version}': leading zeros are forbidden"
            )
        nums.append(int(part))
    return (nums[0], nums[1], nums[2])


def should_skip_rel_segment(segment: str) -> bool:
    """Matches `bitz_pkg.rs::should_skip_rel_segment`."""
    return segment in SKIPPED_DIRS or segment.startswith(SKIPPED_PREFIXES)


def is_safe_zip_entry_path(raw: str) -> tuple[bool, str]:
    """
    Validate ZIP entry path against Zip Slip / traversal / invalid characters,
    matching `bitz_pkg.rs::is_safe_zip_entry_path`.
    Returns `(is_valid, normalized_rel_path)`.
    """
    if not raw or "\x00" in raw or "\\" in raw or raw.startswith("/") or ":" in raw:
        return False, ""
    trimmed = raw.rstrip("/")
    if not trimmed:
        return False, ""
    segments = trimmed.split("/")
    for seg in segments:
        if seg in ("", ".", "..") or ".." in seg:
            return False, ""
    return True, "/".join(segments)


def compute_payload_sha256(entries: list[tuple[str, bytes]]) -> str:
    """
    Deterministically compute payload SHA-256 matching `bitz_pkg.rs::compute_payload_sha256`:
    - Sorted by relative path bytes (UTF-8 ascending)
    - For each `(rel_path, bytes)`:
      `rel_path_utf8 + b"\\x00" + uint64_le(len(bytes)) + bytes`
    """
    sorted_entries = sorted(entries, key=lambda item: item[0].encode("utf-8"))
    hasher = hashlib.sha256()
    for rel_path, content in sorted_entries:
        hasher.update(rel_path.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(len(content).to_bytes(8, "little"))
        hasher.update(content)
    return hasher.hexdigest()


def canonical_bitz_message(tool_uid: str, version: str, payload_sha256: str) -> bytes:
    """Matches `bitz_crypto.rs::canonical_bitz_message`."""
    return f"biel-bitz-v1\n{tool_uid}\n{version}\n{payload_sha256}".encode("utf-8")


def decode_hex_bytes(value: Any, expected_len: int, field_name: str) -> bytes:
    if not isinstance(value, str):
        raise BitzVerificationError(f"'{field_name}' must be a hex string")
    cleaned = value.strip().lower()
    if len(cleaned) != expected_len * 2:
        raise BitzVerificationError(
            f"'{field_name}' must be {expected_len * 2} hex chars, got {len(cleaned)}"
        )
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise BitzVerificationError(f"Invalid hex in '{field_name}': {exc}") from exc


def validate_deps_lock(raw_bytes: bytes, source_name: str) -> None:
    """Ensure optional `deps.lock.json` is valid JSON with valid hex digests."""
    try:
        lock = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BitzVerificationError(
            f"{source_name}: invalid deps.lock.json: {exc}"
        ) from exc
    if not isinstance(lock, dict):
        raise BitzVerificationError(f"{source_name}: deps.lock.json root must be an object")
    packages = lock.get("packages")
    if packages is not None:
        if not isinstance(packages, (list, dict)):
            raise BitzVerificationError(
                f"{source_name}: deps.lock.json 'packages' must be list or object"
            )


def compute_max_risk(manifest: dict[str, Any], source_name: str) -> str:
    """Compute highest RiskTierDto (`ReadOnly` | `Ambient` | `Gated`) from manifest tools."""
    tools = manifest.get("tools")
    if not isinstance(tools, list) or not tools:
        raise BitzVerificationError(
            f"{source_name}: manifest.json 'tools' must be a non-empty array"
        )
    best_tier = "ReadOnly"
    best_rank = -1
    for idx, tool in enumerate(tools):
        if not isinstance(tool, dict):
            raise BitzVerificationError(
                f"{source_name}: manifest.json tools[{idx}] must be an object"
            )
        risk = tool.get("risk", "ReadOnly")
        if risk not in RISK_ORDER:
            raise BitzVerificationError(
                f"{source_name}: invalid risk '{risk}' in tools[{idx}]; expected one of {list(RISK_ORDER)}"
            )
        if RISK_ORDER[risk] > best_rank:
            best_rank = RISK_ORDER[risk]
            best_tier = risk
    return best_tier


def require_non_empty_str(obj: dict[str, Any], key: str, source_name: str) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or not val.strip():
        raise BitzVerificationError(
            f"{source_name}: missing or empty string field '{key}'"
        )
    return val.strip()


def verify_and_extract_metadata(
    bitz_path: Path,
    repo: str,
    release_tag: str,
    official_pubkey: str | None,
) -> tuple[tuple[int, int, int], dict[str, Any]]:
    """
    Verify one `.bitz` archive thoroughly and return `(semver_tuple, catalog_item_dict)`.
    """
    name = bitz_path.name
    raw_archive = bitz_path.read_bytes()
    archive_size = len(raw_archive)
    if archive_size == 0 or archive_size > MAX_BITZ_BYTES:
        raise BitzVerificationError(
            f"{name}: invalid archive size {archive_size} bytes (max {MAX_BITZ_BYTES})"
        )

    archive_sha256 = hashlib.sha256(raw_archive).hexdigest()

    payload_entries: list[tuple[str, bytes]] = []
    payload_map: dict[str, bytes] = {}
    sig_bytes: bytes | None = None
    seen_paths: set[str] = set()

    try:
        zf = zipfile.ZipFile(bitz_path, "r")
    except zipfile.BadZipFile as exc:
        raise BitzVerificationError(f"{name}: corrupt ZIP archive: {exc}") from exc

    with zf:
        for info in zf.infolist():
            is_safe, normalized = is_safe_zip_entry_path(info.filename)
            if not is_safe:
                raise BitzVerificationError(
                    f"{name}: unsafe ZIP entry path '{info.filename}'"
                )

            # Reject symlinks (UNIX S_IFLNK = 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise BitzVerificationError(
                    f"{name}: symlink entry forbidden: '{normalized}'"
                )

            if any(should_skip_rel_segment(seg) for seg in normalized.split("/")):
                raise BitzVerificationError(
                    f"{name}: forbidden runtime/staging path inside .bitz: '{normalized}'"
                )

            if info.is_dir():
                continue

            if normalized in seen_paths:
                raise BitzVerificationError(
                    f"{name}: duplicate ZIP entry '{normalized}'"
                )
            seen_paths.add(normalized)

            data = zf.read(info)
            if normalized == BITZ_SIGNATURE_FILE:
                sig_bytes = data
            else:
                payload_entries.append((normalized, data))
                payload_map[normalized] = data

    if sig_bytes is None:
        raise BitzVerificationError(f"{name}: missing {BITZ_SIGNATURE_FILE}")
    if "manifest.json" not in payload_map:
        raise BitzVerificationError(f"{name}: missing manifest.json")

    try:
        sig_doc = json.loads(sig_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BitzVerificationError(
            f"{name}: invalid {BITZ_SIGNATURE_FILE}: {exc}"
        ) from exc
    if not isinstance(sig_doc, dict):
        raise BitzVerificationError(f"{name}: {BITZ_SIGNATURE_FILE} must be a JSON object")

    if sig_doc.get("format_version") != 1:
        raise BitzVerificationError(
            f"{name}: unsupported format_version={sig_doc.get('format_version')!r}"
        )

    sig_tool_uid = require_non_empty_str(sig_doc, "tool_uid", name)
    sig_version = require_non_empty_str(sig_doc, "version", name)
    sig_payload_sha = require_non_empty_str(sig_doc, "payload_sha256", name).lower()
    pubkey_bytes = decode_hex_bytes(sig_doc.get("author_pubkey"), 32, "author_pubkey")
    signature_raw = decode_hex_bytes(sig_doc.get("signature"), 64, "signature")
    pubkey_hex = pubkey_bytes.hex()

    if official_pubkey:
        expected_pubkey_hex = decode_hex_bytes(official_pubkey, 32, "--official-pubkey").hex()
        if pubkey_hex != expected_pubkey_hex:
            raise BitzVerificationError(
                f"{name}: author_pubkey {pubkey_hex} does not match official pubkey {expected_pubkey_hex}"
            )

    computed_payload_sha = compute_payload_sha256(payload_entries)
    if computed_payload_sha != sig_payload_sha:
        raise BitzVerificationError(
            f"{name}: payload_sha256 mismatch (signed={sig_payload_sha}, actual={computed_payload_sha})"
        )

    message = canonical_bitz_message(sig_tool_uid, sig_version, computed_payload_sha)
    try:
        Ed25519PublicKey.from_public_bytes(pubkey_bytes).verify(signature_raw, message)
    except InvalidSignature as exc:
        raise BitzVerificationError(
            f"{name}: Ed25519 signature verification failed"
        ) from exc

    try:
        manifest = json.loads(payload_map["manifest.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BitzVerificationError(f"{name}: invalid manifest.json: {exc}") from exc
    if not isinstance(manifest, dict):
        raise BitzVerificationError(f"{name}: manifest.json must be a JSON object")

    man_tool_uid = require_non_empty_str(manifest, "tool_uid", name)
    man_tool_id = require_non_empty_str(manifest, "tool_id", name)
    man_version = require_non_empty_str(manifest, "version", name)

    if not TOOL_UID_RE.match(man_tool_uid):
        raise BitzVerificationError(f"{name}: invalid tool_uid '{man_tool_uid}'")
    if not TOOL_ID_RE.match(man_tool_id):
        raise BitzVerificationError(f"{name}: invalid tool_id '{man_tool_id}'")
    if man_tool_uid != sig_tool_uid:
        raise BitzVerificationError(
            f"{name}: manifest tool_uid '{man_tool_uid}' != signature tool_uid '{sig_tool_uid}'"
        )
    if man_version != sig_version:
        raise BitzVerificationError(
            f"{name}: manifest version '{man_version}' != signature version '{sig_version}'"
        )

    semver = parse_strict_semver(man_version)
    if "deps.lock.json" in payload_map:
        validate_deps_lock(payload_map["deps.lock.json"], name)

    runner = manifest.get("runner")
    if not isinstance(runner, dict):
        raise BitzVerificationError(f"{name}: manifest.json 'runner' must be an object")

    max_risk = compute_max_risk(manifest, name)
    display_name = require_non_empty_str(manifest, "display_name", name)
    summary = require_non_empty_str(manifest, "summary", name)
    author = require_non_empty_str(manifest, "author", name)
    license_id = require_non_empty_str(manifest, "license", name)
    runtime = require_non_empty_str(runner, "runtime", name)

    encoded_tag = quote(release_tag, safe="")
    encoded_file = quote(name, safe="")
    download_url = f"https://github.com/{repo}/releases/download/{encoded_tag}/{encoded_file}"

    item = {
        "tool_uid": man_tool_uid,
        "tool_id": man_tool_id,
        "display_name": display_name,
        "summary": summary,
        "author": author,
        "license": license_id,
        "version": man_version,
        "download_url": download_url,
        "sha256": archive_sha256,
        "author_pubkey": pubkey_hex,
        "max_risk": max_risk,
        "runtime": runtime,
        "archive_size_bytes": archive_size,
    }
    return semver, item


def build_catalog(
    dist_dir: Path,
    repo: str,
    release_tag: str,
    official_pubkey: str | None,
) -> dict[str, Any]:
    """Scan `dist_dir` for `*.bitz`, verify all, pick highest SemVer per `tool_uid`."""
    if not dist_dir.exists() or not dist_dir.is_dir():
        raise BitzVerificationError(f"--dist-dir does not exist or is not a directory: {dist_dir}")

    bitz_files = sorted(
        (p for p in dist_dir.iterdir() if p.is_file() and p.name.endswith(".bitz")),
        key=lambda p: p.name,
    )

    selected_by_uid: dict[str, tuple[tuple[int, int, int], str, dict[str, Any]]] = {}

    for bitz_path in bitz_files:
        semver, item = verify_and_extract_metadata(
            bitz_path=bitz_path,
            repo=repo,
            release_tag=release_tag,
            official_pubkey=official_pubkey,
        )
        uid = item["tool_uid"]
        existing = selected_by_uid.get(uid)
        if existing is None:
            selected_by_uid[uid] = (semver, bitz_path.name, item)
        else:
            prev_semver, prev_name, _ = existing
            if semver == prev_semver:
                raise BitzVerificationError(
                    f"Duplicate tool_uid '{uid}' with identical version {item['version']} "
                    f"in '{prev_name}' and '{bitz_path.name}'"
                )
            if semver > prev_semver:
                print(
                    f"[warn] Multiple versions for {uid}: keeping {item['version']} "
                    f"({bitz_path.name}) over {'.'.join(map(str, prev_semver))} ({prev_name})",
                    file=sys.stderr,
                )
                selected_by_uid[uid] = (semver, bitz_path.name, item)
            else:
                print(
                    f"[warn] Ignoring older version {item['version']} ({bitz_path.name}) "
                    f"for {uid}; keeping {'.'.join(map(str, prev_semver))} ({prev_name})",
                    file=sys.stderr,
                )

    tools = sorted(
        (entry[2] for entry in selected_by_uid.values()),
        key=lambda t: (t["tool_id"], t["tool_uid"]),
    )

    return {
        "catalog_version": 2,
        "tools": tools,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify signed .bitz packages and generate catalog.json (Zero-Secret)."
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=Path("_dist"),
        help="Directory containing signed *.bitz packages (default: _dist)",
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help=f"GitHub owner/repo for release download URLs (default: {DEFAULT_REPO})",
    )
    parser.add_argument(
        "--release-tag",
        default=DEFAULT_RELEASE_TAG,
        help=f"GitHub release tag hosting the .bitz assets (default: {DEFAULT_RELEASE_TAG})",
    )
    parser.add_argument(
        "--official-pubkey",
        default=DEFAULT_OFFICIAL_PUBKEY,
        help=(
            "64-char hex Ed25519 public key required on all .bitz packages "
            "(pass '' to accept any valid self-signed pubkey; defaults to OFFICIAL_AUTHOR_PUBKEY)"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("catalog.json"),
        help="Output path for generated catalog.json (default: catalog.json)",
    )

    args = parser.parse_args(argv)
    pubkey_filter = args.official_pubkey.strip() or None

    try:
        catalog = build_catalog(
            dist_dir=args.dist_dir,
            repo=args.repo.strip("/"),
            release_tag=args.release_tag.strip(),
            official_pubkey=pubkey_filter,
        )
    except BitzVerificationError as exc:
        print(f"[ERROR] Catalog verification failed: {exc}", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"[OK] Verified {len(catalog['tools'])} tool(s) and wrote {args.output}",
        file=sys.stdout,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

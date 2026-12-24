#!/usr/bin/env python3
"""Build a deterministic catalog.json for Biel Official Tools (.bitz releases).

Uses 100% Python Standard Library (Python 3.11+) with zero external dependencies.
Supports two modes:
  - GitHub Releases: --repo owner/name
  - Local dry-run:   --local-dir path/to/dist
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CATALOG_VERSION = 2
CATALOG_TAG = "catalog-latest"
DEFAULT_OUTPUT = "catalog.json"
DEFAULT_PREVIEW_BASE_URL = (
    "https://github.com/IQ-Kat/biel-official-tools/releases/download/local-preview"
)
USER_AGENT = "biel-official-tools-catalog-builder/1.0"

MAX_BITZ_BYTES = 256 * 1024 * 1024
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_TIMEOUT_MS = 30_000
MAX_MEMORY_LIMIT_MB = 1024
DEFAULT_TIMEOUT_MS = 8_000
DEFAULT_MEMORY_LIMIT_MB = 256

VALID_RISK_TIERS: dict[str, int] = {
    "ReadOnly": 0,
    "Ambient": 1,
    "Gated": 2,
}

VALID_GENERA: frozenset[str] = frozenset(
    {
        "system",
        "filesystem",
        "process",
        "runtime",
        "code",
        "development",
        "database",
        "data",
        "storage",
        "network",
        "browser",
        "communication",
        "integration",
        "ui",
        "device",
        "iot",
        "ai",
        "knowledge",
        "search",
        "media",
        "document",
        "security",
        "identity",
        "compliance",
        "observability",
        "workflow",
        "scheduling",
        "location",
        "finance",
        "commercial",
    }
)

FORBIDDEN_DIRS: frozenset[str] = frozenset(
    {
        ".env_view",
        "__pycache__",
        "_dist",
        ".git",
        "node_modules",
        "state",
        "target",
    }
)

FORBIDDEN_PREFIXES: tuple[str, ...] = (
    ".promote_",
    ".staging_",
    ".install_stage_",
    ".old_slot_",
)

_TOOL_UID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")
_TOOL_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_SUBTOOL_NAME_RE = re.compile(r"^[a-z0-9_]+$")
_SPECIES_RE = re.compile(r"^[a-z][a-z0-9_]{0,26}[a-z0-9]$")
_LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
_SYMLINK_MODE = 0o120000
_FILE_TYPE_MASK = 0o170000


class CatalogError(ValueError):
    """Raised when a release asset or manifest fails validation."""


class _NoAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Drop Authorization header when redirected to a different host."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            orig_host = urllib.parse.urlsplit(req.full_url).netloc.lower()
            new_host = urllib.parse.urlsplit(newurl).netloc.lower()
            if orig_host != new_host:
                redirected.remove_header("Authorization")
        return redirected


def parse_semver(raw: Any) -> tuple[int, int, int]:
    """Parse strict pure SemVer X.Y.Z without prefixes, suffixes, or leading zeros."""
    if not isinstance(raw, str):
        raise CatalogError(f"Version must be a string, got {type(raw).__name__}.")
    trimmed = raw.strip()
    parts = trimmed.split(".")
    if len(parts) != 3:
        raise CatalogError(
            f"Version must be pure SemVer X.Y.Z without prefix/suffix (got '{trimmed}')."
        )
    parsed: list[int] = []
    for part in parts:
        if not part or not part.isascii() or not part.isdigit():
            raise CatalogError(f"Non-numeric SemVer component in '{trimmed}'.")
        if len(part) > 1 and part.startswith("0"):
            raise CatalogError(f"Leading zero is not allowed in SemVer '{trimmed}'.")
        parsed.append(int(part))
    return (parsed[0], parsed[1], parsed[2])


def format_semver(ver: tuple[int, int, int]) -> str:
    return f"{ver[0]}.{ver[1]}.{ver[2]}"


def validate_tool_uid(raw: Any) -> str:
    if not isinstance(raw, str):
        raise CatalogError("tool_uid must be a string.")
    trimmed = raw.strip()
    if not _TOOL_UID_RE.fullmatch(trimmed):
        raise CatalogError(
            f"Invalid tool_uid '{trimmed}': must be 4-64 ASCII chars [A-Za-z0-9_-], starting alphanumeric."
        )
    return trimmed


def validate_tool_id(raw: Any) -> str:
    if not isinstance(raw, str):
        raise CatalogError("tool_id must be a string.")
    trimmed = raw.strip()
    if not _TOOL_ID_RE.fullmatch(trimmed):
        raise CatalogError(
            f"Invalid tool_id '{trimmed}': must be 1-64 chars [a-z0-9_-], starting lowercase letter."
        )
    return trimmed


def validate_species_slug(raw: str) -> None:
    if not raw.isascii():
        raise CatalogError(f"Species tag '{raw}' must be pure ASCII.")
    if not _SPECIES_RE.fullmatch(raw):
        raise CatalogError(
            f"Invalid species tag '{raw}': length 2-28, [a-z][a-z0-9_]*[a-z0-9]."
        )
    if "__" in raw:
        raise CatalogError(f"Species tag '{raw}' must not contain consecutive '__'.")


def validate_tags(tags: Any) -> list[str]:
    if tags is None:
        return []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise CatalogError("manifest.tags must be a list of strings.")
    if len(tags) > 2:
        raise CatalogError(
            f"manifest.tags allows at most 2 items ([genus] or [genus, species]), got {len(tags)}."
        )
    if not tags:
        return []
    genus = tags[0]
    if not genus.isascii() or genus not in VALID_GENERA:
        raise CatalogError(
            f"Invalid genus tag '{genus}': must match one of the 30 official lowercase ASCII genera."
        )
    if len(tags) == 2:
        species = tags[1]
        validate_species_slug(species)
        if species == genus:
            raise CatalogError(
                f"Species tag '{species}' must not duplicate genus tag '{genus}'."
            )
    return list(tags)


def validate_zip_entry_name(raw_name: str) -> str:
    """Validate an archive entry path against zip-slip and forbidden segments."""
    if not raw_name or "\x00" in raw_name or "\\" in raw_name:
        raise CatalogError(f"Unsafe archive entry path: '{raw_name}'.")
    if raw_name.startswith("/") or ":" in raw_name:
        raise CatalogError(f"Absolute or drive-prefixed archive entry rejected: '{raw_name}'.")
    trimmed = raw_name.rstrip("/")
    if not trimmed:
        raise CatalogError(f"Empty archive entry path: '{raw_name}'.")
    segments = trimmed.split("/")
    for seg in segments:
        if not seg or seg in (".", "..") or ".." in seg:
            raise CatalogError(f"Path traversal detected in archive entry: '{raw_name}'.")
        if seg in FORBIDDEN_DIRS or seg.startswith(FORBIDDEN_PREFIXES):
            raise CatalogError(f"Forbidden internal directory/entry in archive: '{raw_name}'.")
    return trimmed


def is_symlink_info(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & _FILE_TYPE_MASK
    return mode == _SYMLINK_MODE


def _validate_subtools(tools: Any) -> None:
    if not isinstance(tools, list) or not tools:
        raise CatalogError("manifest.tools must be a non-empty list.")
    seen: set[str] = set()
    for tool in tools:
        if not isinstance(tool, dict):
            raise CatalogError("Each entry in manifest.tools must be a JSON object.")
        name = tool.get("name")
        if not isinstance(name, str) or not _SUBTOOL_NAME_RE.fullmatch(name):
            raise CatalogError(f"Invalid sub-tool name '{name}': must be lowercase snake_case.")
        if name in seen:
            raise CatalogError(f"Duplicate sub-tool name '{name}' in manifest.json.")
        seen.add(name)
        risk = tool.get("risk", "ReadOnly")
        if risk not in VALID_RISK_TIERS:
            raise CatalogError(f"Invalid risk tier '{risk}' on sub-tool '{name}'.")
        schema = tool.get("params_schema")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise CatalogError(
                f"Sub-tool '{name}' params_schema must be a JSON object with type='object'."
            )


def validate_manifest(manifest: Any) -> dict[str, Any]:
    """Validate manifest.json fields against the Biel catalog contract."""
    if not isinstance(manifest, dict):
        raise CatalogError("manifest.json root must be a JSON object.")
    schema_version = manifest.get("schema_version")
    if schema_version not in (1, 2):
        raise CatalogError(f"manifest.schema_version must be 1 or 2 (got {schema_version!r}).")
    validate_tool_uid(manifest.get("tool_uid"))
    validate_tool_id(manifest.get("tool_id"))
    parse_semver(manifest.get("version"))
    validate_tags(manifest.get("tags", []))

    display_name = manifest.get("display_name")
    if not isinstance(display_name, str) or not display_name.strip():
        raise CatalogError("manifest.display_name is required and must be non-empty.")

    runner = manifest.get("runner")
    if not isinstance(runner, dict):
        raise CatalogError("manifest.runner must be a JSON object.")
    entrypoint = runner.get("entrypoint")
    if not isinstance(entrypoint, str) or not entrypoint.strip():
        raise CatalogError("manifest.runner.entrypoint is required.")
    timeout_ms = runner.get("timeout_ms", DEFAULT_TIMEOUT_MS)
    if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or not (1 <= timeout_ms <= MAX_TIMEOUT_MS):
        raise CatalogError(f"manifest.runner.timeout_ms must be 1..={MAX_TIMEOUT_MS}.")
    memory_mb = runner.get("memory_limit_mb", DEFAULT_MEMORY_LIMIT_MB)
    if not isinstance(memory_mb, int) or isinstance(memory_mb, bool) or not (1 <= memory_mb <= MAX_MEMORY_LIMIT_MB):
        raise CatalogError(f"manifest.runner.memory_limit_mb must be 1..={MAX_MEMORY_LIMIT_MB}.")

    deps = manifest.get("dependencies", [])
    if not isinstance(deps, list):
        raise CatalogError("manifest.dependencies must be a list.")
    for dep in deps:
        if not isinstance(dep, dict) or not str(dep.get("name", "")).strip() or not str(dep.get("version", "")).strip():
            raise CatalogError("Each dependency must contain non-empty 'name' and 'version'.")

    _validate_subtools(manifest.get("tools"))

    hc = manifest.get("health_check")
    if hc is not None:
        if not isinstance(hc, dict):
            raise CatalogError("manifest.health_check must be a JSON object.")
        hc_name = hc.get("tool_name")
        registered = {t["name"] for t in manifest["tools"]}
        if not isinstance(hc_name, str) or hc_name not in registered:
            raise CatalogError(f"health_check.tool_name '{hc_name}' is not listed in tools[].")
    return manifest


def compute_max_risk(manifest: dict[str, Any]) -> str:
    best = "ReadOnly"
    for tool in manifest["tools"]:
        risk = tool.get("risk", "ReadOnly")
        if VALID_RISK_TIERS[risk] > VALID_RISK_TIERS[best]:
            best = risk
    return best


def compute_file_sha256_and_size(path: Path) -> tuple[str, int]:
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while chunk := fh.read(65_536):
            total += len(chunk)
            if total > MAX_BITZ_BYTES:
                raise CatalogError(f"Archive '{path.name}' exceeds maximum size of 256 MiB.")
            hasher.update(chunk)
    return hasher.hexdigest(), total


def inspect_bitz_file(path: Path) -> tuple[dict[str, Any], str, int]:
    """Validate a .bitz archive in memory without extracting files to disk."""
    sha256_hex, size_bytes = compute_file_sha256_and_size(path)
    try:
        zf_ctx = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise CatalogError(f"Invalid .bitz archive '{path.name}': {exc}") from exc

    with zf_ctx as zf:
        seen_paths: set[str] = set()
        manifest_info: zipfile.ZipInfo | None = None
        for info in zf.infolist():
            if is_symlink_info(info):
                raise CatalogError(
                    f"Symlink entry rejected in '{path.name}': '{info.orig_filename}'."
                )
            normalized = validate_zip_entry_name(info.orig_filename)
            if info.is_dir():
                continue
            if normalized in seen_paths:
                raise CatalogError(
                    f"Duplicate archive entry in '{path.name}': '{normalized}'."
                )
            seen_paths.add(normalized)
            if normalized == "manifest.json":
                manifest_info = info

        if manifest_info is None:
            raise CatalogError(f"Missing manifest.json in '{path.name}'.")
        if manifest_info.file_size > MAX_MANIFEST_BYTES:
            raise CatalogError(f"manifest.json in '{path.name}' exceeds 1 MiB limit.")
        raw_manifest = zf.read(manifest_info)

    try:
        manifest_doc = json.loads(raw_manifest.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"Invalid JSON in manifest.json of '{path.name}': {exc}") from exc

    return validate_manifest(manifest_doc), sha256_hex, size_bytes


def parse_iso_to_unix(raw: str | None) -> int:
    if not raw or not raw.strip():
        return 0
    dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def build_tool_entry(
    manifest: dict[str, Any],
    download_url: str,
    sha256_hex: str,
    size_bytes: int,
    changelog: str = "",
    released_at: int = 0,
) -> dict[str, Any]:
    """Build a single catalog entry compatible with both Biel and BielDev parsers."""
    ver = format_semver(parse_semver(manifest["version"]))
    runtime = manifest["runner"].get("runtime", "")
    return {
        "toolUid": manifest["tool_uid"].strip(),
        "toolId": manifest["tool_id"].strip(),
        "displayName": manifest["display_name"].strip(),
        "summary": str(manifest.get("summary", "") or "").strip(),
        "author": str(manifest.get("author", "") or "").strip(),
        "license": str(manifest.get("license", "") or "").strip(),
        "version": ver,
        "downloadUrl": download_url,
        "sha256": sha256_hex.lower(),
        "maxRisk": compute_max_risk(manifest),
        "runtime": str(runtime).strip(),
        "tags": validate_tags(manifest.get("tags", [])),
        "archiveSizeBytes": size_bytes,
        "changelog": changelog.replace("\r\n", "\n").strip(),
        "releaseNotes": [],
        "releasedAt": int(released_at),
    }


def resolve_latest_stable(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the highest pure-SemVer entry per toolUid and sort deterministically."""
    winners: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}
    for entry in entries:
        uid = entry["toolUid"]
        semver = parse_semver(entry["version"])
        prev = winners.get(uid)
        if prev is None or semver > prev[0]:
            winners[uid] = (semver, entry)
        elif semver == prev[0] and entry["sha256"] != prev[1]["sha256"]:
            raise CatalogError(
                f"Conflicting duplicate version '{entry['version']}' for toolUid '{uid}'."
            )
    return [winners[uid][1] for uid in sorted(winners.keys())]


def build_catalog_doc(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "catalog_version": CATALOG_VERSION,
        "tools": resolve_latest_stable(entries),
    }


def serialize_catalog(doc: dict[str, Any]) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoAuthRedirectHandler())


def _github_headers(token: str | None, accept: str) -> dict[str, str]:
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github_request_json(url: str, token: str | None) -> tuple[Any, str | None]:
    req = urllib.request.Request(
        url, headers=_github_headers(token, "application/vnd.github+json")
    )
    opener = _build_opener()
    try:
        with opener.open(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            link_header = resp.headers.get("Link", "")
    except urllib.error.HTTPError as exc:
        raise CatalogError(f"GitHub API HTTP {exc.code} for {url}: {exc.reason}") from exc
    except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CatalogError(f"GitHub API request failed for {url}: {exc}") from exc

    match = _LINK_NEXT_RE.search(link_header)
    return payload, match.group(1) if match else None


def fetch_all_releases(repo: str, token: str | None) -> list[dict[str, Any]]:
    if "/" not in repo or repo.count("/") != 1:
        raise CatalogError(f"Invalid repository format '{repo}'; expected 'owner/name'.")
    owner, name = repo.split("/", 1)
    url: str | None = (
        f"https://api.github.com/repos/{urllib.parse.quote(owner)}/"
        f"{urllib.parse.quote(name)}/releases?per_page=100"
    )
    releases: list[dict[str, Any]] = []
    while url is not None:
        page, next_url = github_request_json(url, token)
        if not isinstance(page, list):
            raise CatalogError("Unexpected GitHub releases API response (expected list).")
        releases.extend(item for item in page if isinstance(item, dict))
        url = next_url
    return releases


def download_asset(url: str, dest: Path, token: str | None) -> None:
    if not url.startswith("https://"):
        raise CatalogError(f"Refusing non-HTTPS asset URL: '{url}'.")
    req = urllib.request.Request(
        url, headers=_github_headers(token, "application/octet-stream")
    )
    opener = _build_opener()
    total = 0
    try:
        with opener.open(req, timeout=60) as resp, dest.open("wb") as out:
            while chunk := resp.read(65_536):
                total += len(chunk)
                if total > MAX_BITZ_BYTES:
                    raise CatalogError(f"Downloaded asset exceeds 256 MiB: '{dest.name}'.")
                out.write(chunk)
    except urllib.error.HTTPError as exc:
        raise CatalogError(f"Asset download HTTP {exc.code} for {url}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise CatalogError(f"Asset download failed for {url}: {exc}") from exc


def filter_stable_releases(releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop drafts, prereleases, and the catalog-latest feed release."""
    selected: list[dict[str, Any]] = []
    for rel in releases:
        if rel.get("draft") is True or rel.get("prerelease") is True:
            continue
        if rel.get("tag_name") == CATALOG_TAG:
            continue
        selected.append(rel)
    return selected


def collect_github_entries(repo: str, token: str | None) -> list[dict[str, Any]]:
    releases = filter_stable_releases(fetch_all_releases(repo, token))
    entries: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="biel_catalog_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for rel in releases:
            released_at = parse_iso_to_unix(rel.get("published_at") or rel.get("created_at"))
            changelog = str(rel.get("body") or "")
            for asset in rel.get("assets", []):
                if not isinstance(asset, dict):
                    continue
                asset_name = str(asset.get("name") or "")
                if not asset_name.lower().endswith(".bitz"):
                    continue
                dl_url = str(asset.get("browser_download_url") or "")
                if not dl_url.startswith("https://"):
                    raise CatalogError(
                        f"Release asset '{asset_name}' is missing a valid HTTPS download URL."
                    )
                local_path = tmp_root / f"{len(entries)}_{Path(asset_name).name}"
                download_asset(dl_url, local_path, token)
                manifest, sha256_hex, size_bytes = inspect_bitz_file(local_path)
                entries.append(
                    build_tool_entry(manifest, dl_url, sha256_hex, size_bytes, changelog, released_at)
                )
                local_path.unlink(missing_ok=True)
    return entries


def collect_local_entries(local_dir: Path) -> list[dict[str, Any]]:
    if not local_dir.is_dir():
        raise CatalogError(f"Local directory not found: '{local_dir}'.")
    bitz_files = sorted(
        (p for p in local_dir.iterdir() if p.is_file() and p.name.lower().endswith(".bitz")),
        key=lambda p: p.name.lower(),
    )
    entries: list[dict[str, Any]] = []
    for path in bitz_files:
        manifest, sha256_hex, size_bytes = inspect_bitz_file(path)
        preview_url = f"{DEFAULT_PREVIEW_BASE_URL}/{urllib.parse.quote(path.name)}"
        entries.append(build_tool_entry(manifest, preview_url, sha256_hex, size_bytes))
    return entries


def write_atomic(output_path: Path, text: str) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f".{output_path.name}.tmp")
    tmp_path.write_text(text, encoding="utf-8", newline="\n")
    tmp_path.replace(output_path)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build deterministic catalog.json from Biel .bitz releases."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", help="GitHub repository in 'owner/name' format.")
    source.add_argument("--local-dir", type=Path, help="Local directory containing *.bitz files.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(DEFAULT_OUTPUT),
        help=f"Output catalog path (default: {DEFAULT_OUTPUT}).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.repo:
            token = os.environ.get("GITHUB_TOKEN") or None
            entries = collect_github_entries(args.repo, token)
        else:
            entries = collect_local_entries(args.local_dir)
        catalog = build_catalog_doc(entries)
        write_atomic(args.output, serialize_catalog(catalog))
    except CatalogError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Built {args.output} with {len(catalog['tools'])} tool(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

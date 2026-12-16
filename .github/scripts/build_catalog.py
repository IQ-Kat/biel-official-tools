import hashlib
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST_DIR = ROOT / "_dist"
CATALOG_PATH = ROOT / "catalog.json"

TOOL_ID_RE = re.compile(r"^[a-z0-9_]{2,40}$")
PUBLISH_RE = re.compile(r"^publish_(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SKIP_NAMES = {".env_view", "__pycache__", ".DS_Store", "Thumbs.db"}
RISK_RANK = {"ReadOnly": 1, "LocalWrite": 2, "Gated": 3}


def fail(msg: str) -> None:
    print(f"[ERROR] {msg}", file=sys.stderr)
    sys.exit(1)


def parse_semver(folder_name: str) -> tuple[int, int, int] | None:
    m = PUBLISH_RE.match(folder_name)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def build_deterministic_zip(src_dir: Path, zip_path: Path) -> tuple[int, str]:
    files: list[Path] = []
    for path in sorted(src_dir.rglob("*")):
        rel_parts = path.relative_to(src_dir).parts
        if any(part in SKIP_NAMES or part.endswith(".pyc") for part in rel_parts):
            continue
        if path.is_file():
            files.append(path)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in files:
            arcname = f.relative_to(src_dir).as_posix()
            info = zipfile.ZipInfo(arcname, date_time=(2025, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, f.read_bytes())

    raw = zip_path.read_bytes()
    return len(raw), hashlib.sha256(raw).hexdigest()


def validate_lockfile(slot_dir: Path, manifest: dict) -> tuple[bool, int]:
    runner = manifest.get("runner", {})
    runtime = runner.get("runtime", "none")
    deps = manifest.get("dependencies", [])
    requires_runtime = runtime != "none"

    lock_path = slot_dir / "deps.lock.json"
    if not requires_runtime and not deps:
        return False, 0

    if not lock_path.is_file():
        fail(f"{slot_dir.relative_to(ROOT)}: runtime='{runtime}' / dependencies aktif, tapi deps.lock.json tidak ditemukan.")

    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    est_bytes = 0

    rt = lock.get("runtime")
    if requires_runtime:
        if not isinstance(rt, dict) or not SHA256_RE.match(str(rt.get("sha256", "")).lower()):
            fail(f"{lock_path.relative_to(ROOT)}: hash SHA-256 runtime tidak valid.")
        est_bytes += int(rt.get("archive_size_bytes", 0))

    for pkg in lock.get("packages", []):
        if not SHA256_RE.match(str(pkg.get("sha256", "")).lower()):
            fail(f"{lock_path.relative_to(ROOT)}: hash SHA-256 paket '{pkg.get('name')}' tidak valid.")
        est_bytes += int(pkg.get("archive_size_bytes", 0))

    return requires_runtime, est_bytes


def main() -> None:
    repo = os.environ.get("GITHUB_REPOSITORY", "<owner>/<repo>")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    DIST_DIR.mkdir(exist_ok=True)

    for old_zip in DIST_DIR.glob("*.zip"):
        old_zip.unlink()

    catalog_tools = []

    for tool_dir in sorted(ROOT.iterdir()):
        if not tool_dir.is_dir() or tool_dir.name.startswith((".", "_")):
            continue

        tool_id = tool_dir.name
        if not TOOL_ID_RE.match(tool_id):
            print(f"[SKIP] Folder '{tool_id}' diabaikan (bukan format tool_id valid).")
            continue

        publish_candidates = []
        for sub in tool_dir.iterdir():
            if sub.is_dir():
                ver = parse_semver(sub.name)
                if ver is not None:
                    publish_candidates.append((ver, sub))

        if not publish_candidates:
            print(f"[INFO] '{tool_id}' belum punya slot publish_* (hanya beta) -> disembunyikan dari Mode Online.")
            continue

        publish_candidates.sort(key=lambda item: item[0], reverse=True)
        _, latest_slot = publish_candidates[0]
        publish_version = latest_slot.name

        manifest_path = latest_slot / "manifest.json"
        if not manifest_path.is_file():
            fail(f"{latest_slot.relative_to(ROOT)} tidak memiliki manifest.json.")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("tool_id") != tool_id:
            fail(f"{manifest_path}: tool_id '{manifest.get('tool_id')}' tidak cocok dengan nama folder '{tool_id}'.")
        if manifest.get("version") != publish_version:
            fail(f"{manifest_path}: version '{manifest.get('version')}' tidak cocok dengan folder '{publish_version}'.")

        runner = manifest.get("runner", {})
        if runner.get("kind") != "local_bridge":
            ep = runner.get("entrypoint", "")
            if not ep or not (latest_slot / ep).is_file():
                fail(f"{manifest_path}: entrypoint '{ep}' tidak ditemukan.")

        sub_tools = manifest.get("tools", [])
        if not isinstance(sub_tools, list) or not sub_tools:
            fail(f"{manifest_path}: daftar 'tools' tidak boleh kosong.")

        max_risk = max(
            (str(t.get("risk", "ReadOnly")) for t in sub_tools),
            key=lambda r: RISK_RANK.get(r, 1),
        )
        requires_runtime, estimated_deps_bytes = validate_lockfile(latest_slot, manifest)

        zip_name = f"{tool_id}-{publish_version}.zip"
        archive_size, sha256 = build_deterministic_zip(latest_slot, DIST_DIR / zip_name)

        catalog_tools.append({
            "tool_id": tool_id,
            "display_name": manifest.get("display_name", tool_id),
            "summary": manifest.get("summary", ""),
            "publish_version": publish_version,
            "runner_kind": runner.get("kind", "oneshot_stdio"),
            "runtime": runner.get("runtime", "none"),
            "requires_runtime": requires_runtime,
            "estimated_deps_bytes": estimated_deps_bytes,
            "sub_tools_count": len(sub_tools),
            "max_risk": max_risk,
            "archive_size_bytes": archive_size,
            "download_url": f"https://github.com/{repo}/releases/download/catalog-latest/{zip_name}",
            "sha256": sha256,
            "source_folder_url": f"https://github.com/{repo}/tree/{branch}/{tool_id}/{publish_version}",
        })
        print(f"[OK] Terbit: {tool_id} ({publish_version}) | zip={archive_size} B | sha256={sha256[:12]}...")

    generated_at = int(time.time())
    if CATALOG_PATH.is_file():
        try:
            old_catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
            if old_catalog.get("tools") == catalog_tools and old_catalog.get("repo_url") == f"https://github.com/{repo}":
                generated_at = old_catalog.get("generated_at_unix", generated_at)
        except Exception:
            pass

    catalog = {
        "catalog_version": 1,
        "repo_url": f"https://github.com/{repo}",
        "generated_at_unix": generated_at,
        "tools": catalog_tools,
    }
    CATALOG_PATH.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[DONE] catalog.json diperbarui ({len(catalog_tools)} tool publish).")


if __name__ == "__main__":
    main()
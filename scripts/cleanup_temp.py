"""Purge transient temp files and orphaned media artifacts while preserving DB-referenced assets."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

DEFAULT_DATA_ROOT = Path(r"C:\Higgs_clone_data")
MEDIA_SUBDIRS = ("characters", "locations", "keyframes", "clips", "exports")
ACTIVE_JOB_STATUSES = ("queued", "running")


@dataclass
class CleanupReport:
    """Summary of cleanup_data_root actions."""

    data_root: str
    db_found: bool
    dry_run: bool
    deleted_temp_items: int = 0
    deleted_orphan_media: int = 0
    deleted_comfy_items: int = 0
    skipped_active_temp: int = 0
    preserved_db_assets: int = 0
    bytes_freed: int = 0
    deleted_paths: list[str] = field(default_factory=list)


def _read_env_data_root(repo_root: Path) -> Path | None:
    env_file = repo_root / ".env"
    if not env_file.is_file():
        return None
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "DATA_ROOT":
            cleaned = value.strip().strip('"').strip("'")
            if cleaned:
                return Path(cleaned)
    return None


def resolve_data_root(explicit: str | Path | None = None) -> Path:
    """Resolve DATA_ROOT from CLI arg, env var, repo .env, or default."""
    if explicit is not None:
        return Path(explicit)
    env_val = os.environ.get("DATA_ROOT")
    if env_val:
        return Path(env_val)
    repo_root = Path(__file__).resolve().parent.parent
    from_dotenv = _read_env_data_root(repo_root)
    if from_dotenv is not None:
        return from_dotenv
    return DEFAULT_DATA_ROOT


def _path_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    if path.is_dir():
        total = 0
        for child in path.rglob("*"):
            if child.is_file():
                try:
                    total += child.stat().st_size
                except OSError:
                    pass
        return total
    return 0


def _delete_entry(path: Path, *, dry_run: bool) -> int:
    size = _path_size(path)
    if not dry_run:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=False)
        else:
            path.unlink(missing_ok=True)
    return size


def _norm_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _load_db_state(
    db_path: Path,
    media_dir: Path,
) -> tuple[set[str], set[str], bool]:
    """Return (referenced_media_keys, active_job_ids, has_active_export_job)."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        referenced_rel: list[str] = []

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

        if "characters" in tables:
            for row in conn.execute(
                "SELECT reference_paths_json FROM characters"
            ).fetchall():
                raw = row["reference_paths_json"]
                if not raw:
                    continue
                try:
                    paths = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(paths, list):
                    referenced_rel.extend(str(p) for p in paths if p)

        if "locations" in tables:
            for row in conn.execute(
                "SELECT anchor_image_path FROM locations"
            ).fetchall():
                if row["anchor_image_path"]:
                    referenced_rel.append(str(row["anchor_image_path"]))

        if "shots" in tables:
            for row in conn.execute(
                "SELECT start_frame_path, end_frame_path, base_clip_path FROM shots"
            ).fetchall():
                for col in ("start_frame_path", "end_frame_path", "base_clip_path"):
                    if row[col]:
                        referenced_rel.append(str(row[col]))

        if "exports" in tables:
            for row in conn.execute("SELECT output_path FROM exports").fetchall():
                if row["output_path"]:
                    referenced_rel.append(str(row["output_path"]))

        active_job_ids: set[str] = set()
        has_active_export = False
        if "jobs" in tables:
            placeholders = ",".join("?" for _ in ACTIVE_JOB_STATUSES)
            for row in conn.execute(
                f"SELECT id, stage FROM jobs WHERE status IN ({placeholders})",
                ACTIVE_JOB_STATUSES,
            ).fetchall():
                active_job_ids.add(str(row["id"]))
                if row["stage"] == "stage3_export":
                    has_active_export = True

        referenced_keys = {
            _norm_key(media_dir / rel.lstrip("/\\")) for rel in referenced_rel
        }
        return referenced_keys, active_job_ids, has_active_export
    finally:
        conn.close()


def _is_active_temp_entry(
    entry: Path,
    active_job_ids: Iterable[str],
    has_active_export: bool,
) -> bool:
    name = entry.name
    if has_active_export and name.startswith("export_"):
        return True
    for job_id in active_job_ids:
        if name == job_id or name.startswith(f"{job_id}_") or name == f"export_{job_id}":
            return True
    return False


def cleanup_data_root(
    data_root: str | Path,
    db_path: str | Path | None = None,
    *,
    dry_run: bool = False,
    include_comfy_scratch: bool = False,
) -> CleanupReport:
    """Clean temp/ and orphaned media/ artifacts under data_root."""
    root = Path(data_root)
    resolved_db = Path(db_path) if db_path is not None else root / "db" / "higgs_clone.db"
    media_dir = root / "media"
    temp_dir = root / "temp"

    db_found = resolved_db.is_file()
    report = CleanupReport(
        data_root=str(root),
        db_found=db_found,
        dry_run=dry_run,
    )

    referenced_keys: set[str] = set()
    active_job_ids: set[str] = set()
    has_active_export = False
    if db_found:
        referenced_keys, active_job_ids, has_active_export = _load_db_state(
            resolved_db, media_dir
        )
        report.preserved_db_assets = len(referenced_keys)

    # 1. Sweep DATA_ROOT/temp/
    if temp_dir.is_dir():
        for entry in sorted(temp_dir.iterdir()):
            if _is_active_temp_entry(entry, active_job_ids, has_active_export):
                report.skipped_active_temp += 1
                continue
            freed = _delete_entry(entry, dry_run=dry_run)
            report.deleted_temp_items += 1
            report.bytes_freed += freed
            report.deleted_paths.append(str(entry))

    # 2. Sweep orphaned files in DATA_ROOT/media/{characters,locations,keyframes,clips,exports}
    if db_found and media_dir.is_dir():
        for subdir_name in MEDIA_SUBDIRS:
            subdir = media_dir / subdir_name
            if not subdir.is_dir():
                continue
            for file_path in sorted(subdir.rglob("*")):
                if not file_path.is_file():
                    continue
                if _norm_key(file_path) in referenced_keys:
                    continue
                freed = _delete_entry(file_path, dry_run=dry_run)
                report.deleted_orphan_media += 1
                report.bytes_freed += freed
                report.deleted_paths.append(str(file_path))

            if not dry_run:
                # Remove empty nested directories inside media subdir (keep top-level subdir)
                nested_dirs = sorted(
                    (p for p in subdir.rglob("*") if p.is_dir()),
                    key=lambda p: len(p.parts),
                    reverse=True,
                )
                for nested in nested_dirs:
                    try:
                        if not any(nested.iterdir()):
                            nested.rmdir()
                    except OSError:
                        pass

    # 3. Optional ComfyUI scratch sweep (when no jobs are active)
    if include_comfy_scratch and not active_job_ids:
        comfy_dir = root / "comfyui"
        comfy_targets: list[Path] = []
        for rel_dir in (
            comfy_dir / "temp",
            comfy_dir / "input" / "higgs_stage1",
            comfy_dir / "input" / "higgs_stage2",
        ):
            if rel_dir.is_dir():
                comfy_targets.extend(sorted(rel_dir.iterdir()))

        comfy_output = comfy_dir / "output"
        if comfy_output.is_dir():
            for entry in sorted(comfy_output.iterdir()):
                if entry.is_file() and (
                    entry.name.startswith("stage1_")
                    or entry.name.startswith("stage2_")
                ):
                    comfy_targets.append(entry)

        for target in comfy_targets:
            freed = _delete_entry(target, dry_run=dry_run)
            report.deleted_comfy_items += 1
            report.bytes_freed += freed
            report.deleted_paths.append(str(target))

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Clean orphaned temp and unreferenced media artifacts in DATA_ROOT."
    )
    parser.add_argument(
        "--data-root",
        default=None,
        help="Path to DATA_ROOT (defaults to DATA_ROOT env, .env, or C:\\Higgs_clone_data).",
    )
    parser.add_argument(
        "--db-path",
        default=None,
        help="Optional explicit SQLite DB path.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be deleted without removing files.",
    )
    parser.add_argument(
        "--include-comfy",
        action="store_true",
        help="Also purge ComfyUI temp/ and stage1_*/stage2_* scratch outputs.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit cleanup summary as JSON.",
    )
    args = parser.parse_args(argv)

    data_root = resolve_data_root(args.data_root)
    report = cleanup_data_root(
        data_root,
        db_path=args.db_path,
        dry_run=args.dry_run,
        include_comfy_scratch=args.include_comfy,
    )

    if args.json:
        print(json.dumps(report.__dict__, indent=2))
    else:
        mode = "DRY-RUN" if report.dry_run else "CLEANUP"
        freed_mb = report.bytes_freed / (1024 * 1024)
        print(
            f"[{mode}] DATA_ROOT={report.data_root} | db_found={report.db_found} | "
            f"temp_deleted={report.deleted_temp_items} | "
            f"orphan_media_deleted={report.deleted_orphan_media} | "
            f"comfy_deleted={report.deleted_comfy_items} | "
            f"active_skipped={report.skipped_active_temp} | "
            f"preserved_db_assets={report.preserved_db_assets} | "
            f"freed={freed_mb:.2f} MB"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

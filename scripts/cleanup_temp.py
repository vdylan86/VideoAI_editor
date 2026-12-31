"""Purge transient temp files and orphaned media artifacts while preserving DB-referenced assets."""

from __future__ import annotations

import argparse, json, os, shutil, sqlite3, sys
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

def resolve_data_root(explicit: str | Path | None = None) -> Path:
    """Resolve DATA_ROOT from CLI arg, env var, repo .env, or default."""
    if explicit is not None:
        return Path(explicit)
    if env_val := os.environ.get("DATA_ROOT"):
        return Path(env_val)
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if env_file.is_file():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if k.strip() == "DATA_ROOT" and (cleaned := v.strip().strip('"').strip("'")):
                    return Path(cleaned)
    return DEFAULT_DATA_ROOT

def _path_size(path: Path) -> int:
    files = [path] if path.is_file() else (p for p in path.rglob("*") if p.is_file()) if path.is_dir() else ()
    total = 0
    for f in files:
        try: total += f.stat().st_size
        except OSError: pass
    return total

def _delete_entry(path: Path, *, dry_run: bool) -> int:
    size = _path_size(path)
    if not dry_run:
        shutil.rmtree(path, ignore_errors=False) if path.is_dir() else path.unlink(missing_ok=True)
    return size

def _norm_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))

def _load_db_state(db_path: Path, media_dir: Path) -> tuple[set[str], set[str], bool]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        referenced_rel: list[str] = []
        if "characters" in tables:
            for r in conn.execute("SELECT reference_paths_json FROM characters").fetchall():
                try:
                    if isinstance(paths := json.loads(r["reference_paths_json"] or "[]"), list):
                        referenced_rel.extend(str(p) for p in paths if p)
                except json.JSONDecodeError: pass
        for table, cols in (("locations", ("anchor_image_path",)), ("shots", ("start_frame_path", "end_frame_path", "base_clip_path")), ("exports", ("output_path",))):
            if table in tables:
                for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall():
                    referenced_rel.extend(str(r[c]) for c in cols if r[c])
        active_job_ids, has_active_export = set(), False
        if "jobs" in tables:
            ph = ",".join("?" for _ in ACTIVE_JOB_STATUSES)
            for r in conn.execute(f"SELECT id, stage FROM jobs WHERE status IN ({ph})", ACTIVE_JOB_STATUSES).fetchall():
                active_job_ids.add(str(r["id"]))
                has_active_export = has_active_export or r["stage"] == "stage3_export"
        return {_norm_key(media_dir / rel.lstrip("/\\")) for rel in referenced_rel}, active_job_ids, has_active_export
    finally:
        conn.close()

def _is_active_temp_entry(entry: Path, active_job_ids: Iterable[str], has_active_export: bool) -> bool:
    name = entry.name
    return (has_active_export and name.startswith("export_")) or any(
        name == jid or name.startswith(f"{jid}_") or name == f"export_{jid}" for jid in active_job_ids
    )

def cleanup_data_root(
    data_root: str | Path, db_path: str | Path | None = None, *, dry_run: bool = False, include_comfy_scratch: bool = False
) -> CleanupReport:
    """Clean temp/ and orphaned media/ artifacts under data_root."""
    root = Path(data_root)
    resolved_db = Path(db_path) if db_path is not None else root / "db" / "higgs_clone.db"
    media_dir, temp_dir, db_found = root / "media", root / "temp", resolved_db.is_file()
    report = CleanupReport(data_root=str(root), db_found=db_found, dry_run=dry_run)
    referenced_keys, active_job_ids, has_active_export = _load_db_state(resolved_db, media_dir) if db_found else (set(), set(), False)
    report.preserved_db_assets = len(referenced_keys)

    def _record_delete(target: Path, attr: str) -> None:
        report.bytes_freed += _delete_entry(target, dry_run=dry_run)
        setattr(report, attr, getattr(report, attr) + 1)
        report.deleted_paths.append(str(target))

    if temp_dir.is_dir():
        for entry in sorted(temp_dir.iterdir()):
            if _is_active_temp_entry(entry, active_job_ids, has_active_export):
                report.skipped_active_temp += 1
            else:
                _record_delete(entry, "deleted_temp_items")
    if db_found and media_dir.is_dir():
        for subdir in (media_dir / s for s in MEDIA_SUBDIRS if (media_dir / s).is_dir()):
            for fp in sorted(subdir.rglob("*")):
                if fp.is_file() and _norm_key(fp) not in referenced_keys:
                    _record_delete(fp, "deleted_orphan_media")
            if not dry_run:
                for nested in sorted((p for p in subdir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                    try:
                        if not any(nested.iterdir()): nested.rmdir()
                    except OSError: pass
    if include_comfy_scratch and not active_job_ids:
        comfy_dir = root / "comfyui"
        targets = [p for d in (comfy_dir / "temp", comfy_dir / "input" / "higgs_stage1", comfy_dir / "input" / "higgs_stage2") if d.is_dir() for p in sorted(d.iterdir())]
        if (comfy_out := comfy_dir / "output").is_dir():
            targets.extend(p for p in sorted(comfy_out.iterdir()) if p.is_file() and p.name.startswith(("stage1_", "stage2_")))
        for t in targets:
            _record_delete(t, "deleted_comfy_items")
    return report

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Clean orphaned temp and unreferenced media artifacts in DATA_ROOT.")
    p.add_argument("--data-root", default=None, help="Path to DATA_ROOT (defaults to DATA_ROOT env, .env, or C:\\Higgs_clone_data).")
    p.add_argument("--db-path", default=None, help="Optional explicit SQLite DB path.")
    p.add_argument("--dry-run", action="store_true", help="Report what would be deleted without removing files.")
    p.add_argument("--include-comfy", action="store_true", help="Also purge ComfyUI temp/ and stage1_*/stage2_* scratch outputs.")
    p.add_argument("--json", action="store_true", help="Emit cleanup summary as JSON.")
    args = p.parse_args(argv)
    report = cleanup_data_root(resolve_data_root(args.data_root), db_path=args.db_path, dry_run=args.dry_run, include_comfy_scratch=args.include_comfy)
    if args.json:
        print(json.dumps(report.__dict__, indent=2))
    else:
        mode = "DRY-RUN" if report.dry_run else "CLEANUP"
        print(f"[{mode}] DATA_ROOT={report.data_root} | db_found={report.db_found} | temp_deleted={report.deleted_temp_items} | orphan_media_deleted={report.deleted_orphan_media} | comfy_deleted={report.deleted_comfy_items} | active_skipped={report.skipped_active_temp} | preserved_db_assets={report.preserved_db_assets} | freed={report.bytes_freed / (1024 * 1024):.2f} MB")
    return 0

if __name__ == "__main__":
    sys.exit(main())

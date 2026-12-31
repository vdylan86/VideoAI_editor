from __future__ import annotations

import json
import sys
from pathlib import Path

from app.config import Settings
from app.db import connection_ctx, init_db

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import cleanup_temp  # noqa: E402


def _seed_db_with_assets(settings: Settings) -> dict[str, Path]:
    settings.ensure_data_dirs()
    init_db(settings.db_path)
    rels = {
        "char": "characters/char-1_0.png", "loc": "locations/loc-1_anchor.png",
        "kf_start": "keyframes/shot-1_start.png", "kf_end": "keyframes/shot-1_end.png",
        "clip": "clips/shot-1.mp4", "export": "exports/exp-1.mp4",
    }
    referenced: dict[str, Path] = {}
    for k, rel in rels.items():
        p = settings.media_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f"valid-{k}".encode())
        referenced[k] = p
    with connection_ctx(settings.db_path) as conn:
        conn.execute("INSERT INTO projects (id, name, description) VALUES ('proj-1', 'Test Film', 'Continuity test')")
        conn.execute("INSERT INTO characters (id, name, prompt_tokens, face_weight, reference_paths_json) VALUES ('char-1', 'Maya', 'woman in red jacket', 0.85, ?)", (json.dumps([rels["char"]]),))
        conn.execute("INSERT INTO locations (id, name, prompt_tokens, scene_weight, anchor_image_path) VALUES ('loc-1', 'Diner', 'retro diner', 0.65, ?)", (rels["loc"],))
        conn.execute("INSERT INTO shots (id, project_id, order_index, prompt, character_id, location_id, status, start_frame_path, end_frame_path, base_clip_path) VALUES ('shot-1', 'proj-1', 0, 'Maya in diner', 'char-1', 'loc-1', 'animated', ?, ?, ?)", (rels["kf_start"], rels["kf_end"], rels["clip"]))
        conn.execute("INSERT INTO exports (id, project_id, output_path, shot_ids_json, resolution, fps) VALUES ('exp-1', 'proj-1', ?, ?, '1920x1080', 24)", (rels["export"], json.dumps(["shot-1"])))
    return referenced


def test_cleanup_removes_orphans_and_temp_while_preserving_db_assets(test_settings: Settings) -> None:
    referenced = _seed_db_with_assets(test_settings)
    orphan_temp = test_settings.temp_dir / "t04_shot1.png"; orphan_temp.write_bytes(b"old-temp-png")
    orphan_dir = test_settings.temp_dir / "export_stale-123"; orphan_dir.mkdir(parents=True, exist_ok=True)
    (orphan_dir / "000001.png").write_bytes(b"frame")
    orphans = [
        test_settings.characters_dir / "deleted-char_0.png", test_settings.locations_dir / "deleted-loc_anchor.png",
        test_settings.keyframes_dir / "deleted-shot_start.png", test_settings.clips_dir / "deleted-shot.mp4",
        test_settings.exports_dir / "failed-export.mp4",
    ]
    for p in orphans: p.write_bytes(b"orphan")

    report = cleanup_temp.cleanup_data_root(test_settings.DATA_ROOT)
    for k, path in referenced.items(): assert path.is_file(), f"DB-referenced {k} asset deleted"
    assert not orphan_temp.exists() and not orphan_dir.exists()
    for p in orphans: assert not p.exists()
    assert list(test_settings.temp_dir.iterdir()) == []
    assert report.deleted_temp_items == 2 and report.deleted_orphan_media == 5 and report.bytes_freed > 0


def test_cleanup_preserves_active_job_temp_artifacts(test_settings: Settings) -> None:
    referenced = _seed_db_with_assets(test_settings)
    with connection_ctx(test_settings.db_path) as conn:
        conn.execute("INSERT INTO jobs (id, shot_id, project_id, stage, status) VALUES ('job-active-1', 'shot-1', 'proj-1', 'stage2_animate', 'running')")
        conn.execute("INSERT INTO jobs (id, shot_id, project_id, stage, status) VALUES ('exp-active-1', NULL, 'proj-1', 'stage3_export', 'queued')")

    active_temp = test_settings.temp_dir / "job-active-1_shot-1.mp4"; active_temp.write_bytes(b"in-flight-video")
    active_dir = test_settings.temp_dir / "export_exp-active-1"; active_dir.mkdir(parents=True, exist_ok=True)
    (active_dir / "000001.png").write_bytes(b"in-flight-frame")
    stale = test_settings.temp_dir / "stale_artifact.tmp"; stale.write_bytes(b"stale")

    report = cleanup_temp.cleanup_data_root(test_settings.DATA_ROOT)
    assert active_temp.is_file() and active_dir.is_dir() and not stale.exists()
    assert report.skipped_active_temp >= 2
    for path in referenced.values(): assert path.is_file()


def test_cleanup_dry_run_does_not_delete_files(test_settings: Settings) -> None:
    referenced = _seed_db_with_assets(test_settings)
    orphan_temp = test_settings.temp_dir / "dryrun.png"; orphan_temp.write_bytes(b"temp")
    orphan_clip = test_settings.clips_dir / "orphan.mp4"; orphan_clip.write_bytes(b"clip")

    report = cleanup_temp.cleanup_data_root(test_settings.DATA_ROOT, dry_run=True)
    assert orphan_temp.is_file() and orphan_clip.is_file()
    for path in referenced.values(): assert path.is_file()
    assert report.dry_run is True and report.deleted_temp_items == 1 and report.deleted_orphan_media == 1


def test_cleanup_cli_skips_media_sweep_when_db_missing(tmp_path: Path) -> None:
    data_root = tmp_path / "no_db_root"
    (data_root / "temp").mkdir(parents=True)
    (data_root / "media" / "clips").mkdir(parents=True)
    temp_file = data_root / "temp" / "old.png"; temp_file.write_bytes(b"temp")
    untracked = data_root / "media" / "clips" / "manual.mp4"; untracked.write_bytes(b"manual")
    assert cleanup_temp.main(["--data-root", str(data_root)]) == 0
    assert not temp_file.exists() and untracked.is_file()

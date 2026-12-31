from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.config import Settings
from app.db import connection_ctx, init_db

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import cleanup_temp  # noqa: E402


def _seed_db_with_assets(settings: Settings) -> dict[str, Path]:
    """Create a populated SQLite DB and corresponding referenced media files."""
    settings.ensure_data_dirs()
    init_db(settings.db_path)

    char_rel = "characters/char-1_0.png"
    loc_rel = "locations/loc-1_anchor.png"
    kf_start_rel = "keyframes/shot-1_start.png"
    kf_end_rel = "keyframes/shot-1_end.png"
    clip_rel = "clips/shot-1.mp4"
    export_rel = "exports/exp-1.mp4"

    referenced: dict[str, Path] = {}
    for key, rel in (
        ("char", char_rel),
        ("loc", loc_rel),
        ("kf_start", kf_start_rel),
        ("kf_end", kf_end_rel),
        ("clip", clip_rel),
        ("export", export_rel),
    ):
        target = settings.media_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"valid-{key}".encode("utf-8"))
        referenced[key] = target

    with connection_ctx(settings.db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description) VALUES (?, ?, ?)",
            ("proj-1", "Test Film", "Continuity test"),
        )
        conn.execute(
            """
            INSERT INTO characters (id, name, prompt_tokens, face_weight, reference_paths_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("char-1", "Maya", "woman in red jacket", 0.85, json.dumps([char_rel])),
        )
        conn.execute(
            """
            INSERT INTO locations (id, name, prompt_tokens, scene_weight, anchor_image_path)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("loc-1", "Diner", "retro diner", 0.65, loc_rel),
        )
        conn.execute(
            """
            INSERT INTO shots (
                id, project_id, order_index, prompt, character_id, location_id,
                status, start_frame_path, end_frame_path, base_clip_path
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "shot-1",
                "proj-1",
                0,
                "Maya in diner",
                "char-1",
                "loc-1",
                "animated",
                kf_start_rel,
                kf_end_rel,
                clip_rel,
            ),
        )
        conn.execute(
            """
            INSERT INTO exports (id, project_id, output_path, shot_ids_json, resolution, fps)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("exp-1", "proj-1", export_rel, json.dumps(["shot-1"]), "1920x1080", 24),
        )

    return referenced


def test_cleanup_removes_orphans_and_temp_while_preserving_db_assets(
    test_settings: Settings,
) -> None:
    referenced = _seed_db_with_assets(test_settings)

    # Create orphaned files across temp/ and media/
    orphan_temp_file = test_settings.temp_dir / "t04_shot1.png"
    orphan_temp_file.write_bytes(b"old-temp-png")
    orphan_temp_dir = test_settings.temp_dir / "export_stale-123"
    orphan_temp_dir.mkdir(parents=True, exist_ok=True)
    (orphan_temp_dir / "000001.png").write_bytes(b"frame")

    orphan_char = test_settings.characters_dir / "deleted-char_0.png"
    orphan_char.write_bytes(b"orphan-char")
    orphan_loc = test_settings.locations_dir / "deleted-loc_anchor.png"
    orphan_loc.write_bytes(b"orphan-loc")
    orphan_kf = test_settings.keyframes_dir / "deleted-shot_start.png"
    orphan_kf.write_bytes(b"orphan-kf")
    orphan_clip = test_settings.clips_dir / "deleted-shot.mp4"
    orphan_clip.write_bytes(b"orphan-clip")
    orphan_export = test_settings.exports_dir / "failed-export.mp4"
    orphan_export.write_bytes(b"orphan-export")

    report = cleanup_temp.cleanup_data_root(test_settings.DATA_ROOT)

    # All DB-referenced assets must remain intact
    for key, path in referenced.items():
        assert path.is_file(), f"DB-referenced {key} asset was deleted: {path}"

    # All temp items and orphaned media files must be deleted
    assert not orphan_temp_file.exists()
    assert not orphan_temp_dir.exists()
    assert not orphan_char.exists()
    assert not orphan_loc.exists()
    assert not orphan_kf.exists()
    assert not orphan_clip.exists()
    assert not orphan_export.exists()
    assert list(test_settings.temp_dir.iterdir()) == []

    assert report.deleted_temp_items == 2
    assert report.deleted_orphan_media == 5
    assert report.bytes_freed > 0


def test_cleanup_preserves_active_job_temp_artifacts(
    test_settings: Settings,
) -> None:
    referenced = _seed_db_with_assets(test_settings)

    active_job_id = "job-active-1"
    active_export_id = "exp-active-1"
    with connection_ctx(test_settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO jobs (id, shot_id, project_id, stage, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (active_job_id, "shot-1", "proj-1", "stage2_animate", "running"),
        )
        conn.execute(
            """
            INSERT INTO jobs (id, shot_id, project_id, stage, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (active_export_id, None, "proj-1", "stage3_export", "queued"),
        )

    active_temp = test_settings.temp_dir / f"{active_job_id}_shot-1.mp4"
    active_temp.write_bytes(b"in-flight-video")
    active_export_dir = test_settings.temp_dir / f"export_{active_export_id}"
    active_export_dir.mkdir(parents=True, exist_ok=True)
    (active_export_dir / "000001.png").write_bytes(b"in-flight-frame")

    stale_temp = test_settings.temp_dir / "stale_artifact.tmp"
    stale_temp.write_bytes(b"stale")

    report = cleanup_temp.cleanup_data_root(test_settings.DATA_ROOT)

    assert active_temp.is_file()
    assert active_export_dir.is_dir()
    assert not stale_temp.exists()
    assert report.skipped_active_temp >= 2
    for path in referenced.values():
        assert path.is_file()


def test_cleanup_dry_run_does_not_delete_files(test_settings: Settings) -> None:
    referenced = _seed_db_with_assets(test_settings)
    orphan_temp = test_settings.temp_dir / "dryrun.png"
    orphan_temp.write_bytes(b"temp")
    orphan_clip = test_settings.clips_dir / "orphan.mp4"
    orphan_clip.write_bytes(b"clip")

    report = cleanup_temp.cleanup_data_root(test_settings.DATA_ROOT, dry_run=True)

    assert orphan_temp.is_file()
    assert orphan_clip.is_file()
    for path in referenced.values():
        assert path.is_file()
    assert report.dry_run is True
    assert report.deleted_temp_items == 1
    assert report.deleted_orphan_media == 1


def test_cleanup_cli_skips_media_sweep_when_db_missing(tmp_path: Path) -> None:
    data_root = tmp_path / "no_db_root"
    (data_root / "temp").mkdir(parents=True)
    (data_root / "media" / "clips").mkdir(parents=True)

    temp_file = data_root / "temp" / "old.png"
    temp_file.write_bytes(b"temp")
    untracked_clip = data_root / "media" / "clips" / "manual.mp4"
    untracked_clip.write_bytes(b"manual")

    exit_code = cleanup_temp.main(["--data-root", str(data_root)])
    assert exit_code == 0
    assert not temp_file.exists()
    # Without a DB, media files must not be deleted as orphans
    assert untracked_clip.is_file()

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db import get_connection, init_db


EXPECTED_TABLES: dict[str, set[str]] = {
    "projects": {"id", "name", "description", "created_at", "updated_at"},
    "characters": {
        "id",
        "name",
        "prompt_tokens",
        "face_weight",
        "reference_paths_json",
        "created_at",
    },
    "locations": {
        "id",
        "name",
        "prompt_tokens",
        "scene_weight",
        "anchor_image_path",
        "created_at",
    },
    "shots": {
        "id",
        "project_id",
        "order_index",
        "prompt",
        "negative_prompt",
        "character_id",
        "location_id",
        "camera_preset",
        "duration_sec",
        "seed",
        "status",
        "start_frame_path",
        "end_frame_path",
        "base_clip_path",
        "created_at",
        "updated_at",
    },
    "jobs": {
        "id",
        "shot_id",
        "project_id",
        "stage",
        "status",
        "progress",
        "comfy_prompt_id",
        "error_message",
        "started_at",
        "completed_at",
        "created_at",
    },
    "exports": {
        "id",
        "project_id",
        "output_path",
        "shot_ids_json",
        "resolution",
        "fps",
        "created_at",
    },
}


def test_init_db_creates_all_tables_and_columns(temp_db_path: Path) -> None:
    init_db(temp_db_path)

    conn = get_connection(temp_db_path)
    try:
        fk_enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert fk_enabled == 1

        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        table_names = {row["name"] for row in rows}
        assert table_names == set(EXPECTED_TABLES.keys())

        for table_name, expected_cols in EXPECTED_TABLES.items():
            col_rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
            actual_cols = {col["name"] for col in col_rows}
            assert actual_cols == expected_cols, (
                f"Column mismatch in {table_name}: {actual_cols} != {expected_cols}"
            )
    finally:
        conn.close()


def test_foreign_keys_cascade_and_set_null(temp_db_path: Path) -> None:
    init_db(temp_db_path)

    conn = get_connection(temp_db_path)
    try:
        assert isinstance(conn, sqlite3.Connection)
        with conn:
            conn.execute(
                "INSERT INTO projects (id, name, description) VALUES (?, ?, ?)",
                ("proj-1", "Neon Diner", "Test project"),
            )
            conn.execute(
                "INSERT INTO characters (id, name, prompt_tokens, reference_paths_json) VALUES (?, ?, ?, ?)",
                ("char-1", "Maya", "woman in red jacket", '["characters/maya.png"]'),
            )
            conn.execute(
                "INSERT INTO locations (id, name, prompt_tokens, anchor_image_path) VALUES (?, ?, ?, ?)",
                ("loc-1", "Diner", "cyberpunk diner", "locations/diner.png"),
            )
            conn.execute(
                """
                INSERT INTO shots (id, project_id, order_index, prompt, character_id, location_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ("shot-1", "proj-1", 0, "Maya enters diner", "char-1", "loc-1"),
            )
            conn.execute(
                """
                INSERT INTO jobs (id, shot_id, project_id, stage, status)
                VALUES (?, ?, ?, ?, ?)
                """,
                ("job-1", "shot-1", "proj-1", "stage1_keyframe", "queued"),
            )
            conn.execute(
                """
                INSERT INTO exports (id, project_id, output_path, shot_ids_json)
                VALUES (?, ?, ?, ?)
                """,
                ("exp-1", "proj-1", "exports/final.mp4", '["shot-1"]'),
            )

            # Deleting character/location should SET NULL on shots
            conn.execute("DELETE FROM characters WHERE id = ?", ("char-1",))
            conn.execute("DELETE FROM locations WHERE id = ?", ("loc-1",))

        shot = conn.execute(
            "SELECT character_id, location_id FROM shots WHERE id = ?", ("shot-1",)
        ).fetchone()
        assert shot is not None
        assert shot["character_id"] is None
        assert shot["location_id"] is None

        # Deleting project should CASCADE delete shots, jobs, and exports
        with conn:
            conn.execute("DELETE FROM projects WHERE id = ?", ("proj-1",))

        assert conn.execute("SELECT COUNT(*) FROM shots").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM exports").fetchone()[0] == 0
    finally:
        conn.close()


def test_deleting_shot_cascades_to_jobs(temp_db_path: Path) -> None:
    init_db(temp_db_path)

    conn = get_connection(temp_db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO projects (id, name) VALUES (?, ?)",
                ("proj-2", "Cascade Shot Test"),
            )
            conn.execute(
                "INSERT INTO shots (id, project_id, order_index, prompt) VALUES (?, ?, ?, ?)",
                ("shot-2", "proj-2", 0, "Close up"),
            )
            conn.execute(
                "INSERT INTO jobs (id, shot_id, project_id, stage, status) VALUES (?, ?, ?, ?, ?)",
                ("job-2", "shot-2", "proj-2", "stage2_animate", "running"),
            )
            conn.execute("DELETE FROM shots WHERE id = ?", ("shot-2",))

        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE id = 'job-2'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM projects WHERE id = 'proj-2'").fetchone()[0] == 1
    finally:
        conn.close()

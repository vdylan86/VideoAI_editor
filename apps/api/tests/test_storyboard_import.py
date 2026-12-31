from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_connection
from app.main import create_app


def _write_img(path: Path, content: bytes = b"\x89PNG\r\n\x1a\nfake_png") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _db_counts(db_path: Path) -> dict[str, int]:
    conn = get_connection(db_path)
    try:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("projects", "characters", "locations", "shots")}
    finally:
        conn.close()


def test_import_storyboard_success_with_inline_and_existing_assets(client: TestClient, test_settings: Settings, tmp_path: Path) -> None:
    ex_char = client.post("/api/characters", data={"name": "Existing Detective", "prompt_tokens": "detective in trenchcoat"}, files=[("files", ("detective.png", b"png-detective", "image/png"))]).json()
    ex_loc = client.post("/api/locations", data={"name": "Existing Alley", "prompt_tokens": "rainy neon alley"}, files=[("file", ("alley.jpg", b"jpg-alley", "image/jpeg"))]).json()

    maya_1, maya_2 = _write_img(tmp_path / "inputs" / "maya_front.png", b"maya-png-1"), _write_img(tmp_path / "inputs" / "maya_side.jpg", b"maya-jpg-2")
    guard_ref, diner_anc = _write_img(tmp_path / "inputs" / "guard.webp", b"guard-webp"), _write_img(tmp_path / "inputs" / "diner.webp", b"diner-webp")

    res = client.post("/api/projects/import-storyboard", json={
        "name": "Midnight Diner", "description": "3-shot noir sequence",
        "characters": [
            {"key": "maya", "name": "Maya Lin", "prompt_tokens": "woman in red jacket, short black hair", "face_weight": 0.9, "reference_paths": [str(maya_1), str(maya_2)]},
            {"name": "Diner Guard", "prompt_tokens": "tall security guard in dark uniform", "face_weight": 0.75, "reference_paths": [str(guard_ref)]},
        ],
        "locations": [{"key": "diner", "name": "Cyberpunk Diner", "prompt_tokens": "dimly lit retro diner, neon rain outside", "scene_weight": 0.7, "anchor_image_path": str(diner_anc)}],
        "shots": [
            {"order_index": 2, "prompt": "Maya turns toward the door", "negative_prompt": "blurry, distorted", "character_key": "maya", "location_key": "diner", "camera_preset": "pan_left", "duration_sec": 5, "seed": 42},
            {"order_index": 0, "prompt": "Detective enters the rainy alley", "character_id": ex_char["id"], "location_id": ex_loc["id"], "camera_preset": "dolly_in", "duration_sec": 3, "seed": 11},
            {"order_index": 1, "prompt": "Guard watches from the counter", "character_key": "Diner Guard", "location_key": "diner"},
        ],
    })
    assert res.status_code == 201, res.text
    data = res.json()
    project = data["project"]
    assert project["name"] == "Midnight Diner" and project["description"] == "3-shot noir sequence"

    assert len(data["characters"]) == 2
    maya, guard = data["characters"]
    assert maya["name"] == "Maya Lin" and maya["face_weight"] == pytest.approx(0.9) and len(maya["reference_paths"]) == 2
    assert maya["reference_paths"][0].startswith(f"characters/{maya['id']}/")
    assert (test_settings.media_dir / maya["reference_paths"][0]).read_bytes() == b"maya-png-1"
    assert (test_settings.media_dir / maya["reference_paths"][1]).read_bytes() == b"maya-jpg-2"
    assert client.get(f"/media/{maya['reference_paths'][0]}").status_code == 200
    assert guard["name"] == "Diner Guard" and len(guard["reference_paths"]) == 1
    assert (test_settings.media_dir / guard["reference_paths"][0]).read_bytes() == b"guard-webp"

    assert len(data["locations"]) == 1
    diner = data["locations"][0]
    assert diner["name"] == "Cyberpunk Diner" and diner["scene_weight"] == pytest.approx(0.7)
    assert diner["anchor_image_path"].startswith(f"locations/{diner['id']}/")
    assert (test_settings.media_dir / diner["anchor_image_path"]).read_bytes() == b"diner-webp"
    assert client.get(f"/media/{diner['anchor_image_path']}").status_code == 200

    shots = data["shots"]
    assert [s["order_index"] for s in shots] == [0, 1, 2]
    assert shots[0]["character_id"] == ex_char["id"] and shots[0]["location_id"] == ex_loc["id"] and shots[0]["camera_preset"] == "dolly_in" and shots[0]["duration_sec"] == 3 and shots[0]["status"] == "draft"
    assert shots[1]["character_id"] == guard["id"] and shots[1]["location_id"] == diner["id"] and shots[1]["camera_preset"] == "static" and shots[1]["duration_sec"] == 3
    assert shots[2]["character_id"] == maya["id"] and shots[2]["location_id"] == diner["id"] and shots[2]["negative_prompt"] == "blurry, distorted" and shots[2]["camera_preset"] == "pan_left" and shots[2]["duration_sec"] == 5 and shots[2]["seed"] == 42

    detail = client.get(f"/api/projects/{project['id']}")
    assert detail.status_code == 200 and [s["id"] for s in detail.json()["shots"]] == [s["id"] for s in shots]


def test_import_storyboard_auto_assigns_order_index_when_omitted(client: TestClient) -> None:
    res = client.post("/api/projects/import-storyboard", json={"name": "Auto Order Film", "shots": [{"prompt": "First establishing shot"}, {"prompt": "Second medium shot"}, {"prompt": "Third close-up shot"}]})
    assert res.status_code == 201, res.text
    shots = res.json()["shots"]
    assert [s["order_index"] for s in shots] == [0, 1, 2]
    assert [s["prompt"] for s in shots] == ["First establishing shot", "Second medium shot", "Third close-up shot"]


@pytest.mark.parametrize("bad_payload", [
    {"shots": [{"prompt": "Test"}]},
    {"name": "   ", "shots": [{"prompt": "Test"}]},
    {"name": "No Shots", "shots": []},
    {"name": "Bad Cam", "shots": [{"prompt": "Test", "camera_preset": "fpv_dive"}]},
    {"name": "Bad Dur", "shots": [{"prompt": "Test", "duration_sec": 7}]},
    {"name": "Bad Weight", "characters": [{"name": "Hero", "prompt_tokens": "hero", "face_weight": 2.5, "reference_paths": ["a.png"]}], "shots": [{"prompt": "Test"}]},
    {"name": "Too Many Refs", "characters": [{"name": "Hero", "prompt_tokens": "hero", "reference_paths": [f"img_{i}.png" for i in range(6)]}], "shots": [{"prompt": "Test"}]},
    {"name": "Conflict Char", "characters": [{"key": "hero", "name": "Hero", "prompt_tokens": "hero", "reference_paths": ["a.png"]}], "shots": [{"prompt": "Test", "character_id": "some-id", "character_key": "hero"}]},
    {"name": "Conflict Loc", "locations": [{"key": "room", "name": "Room", "prompt_tokens": "room", "anchor_image_path": "room.png"}], "shots": [{"prompt": "Test", "location_id": "some-id", "location_key": "room"}]},
    {"name": "Dup Char", "characters": [{"key": "hero", "name": "Hero 1", "prompt_tokens": "hero", "reference_paths": ["a.png"]}, {"key": "hero", "name": "Hero 2", "prompt_tokens": "hero", "reference_paths": ["b.png"]}], "shots": [{"prompt": "Test"}]},
    {"name": "Dup Loc", "locations": [{"name": "Diner", "prompt_tokens": "diner 1", "anchor_image_path": "a.png"}, {"name": "Diner", "prompt_tokens": "diner 2", "anchor_image_path": "b.png"}], "shots": [{"prompt": "Test"}]},
    {"name": "Unknown Char Key", "shots": [{"prompt": "Test", "character_key": "missing_char"}]},
    {"name": "Unknown Loc Key", "shots": [{"prompt": "Test", "location_key": "missing_loc"}]},
])
def test_import_storyboard_validation_errors_return_422(client: TestClient, test_settings: Settings, bad_payload: dict[str, object]) -> None:
    assert client.post("/api/projects/import-storyboard", json=bad_payload).status_code == 422
    assert _db_counts(test_settings.db_path) == {"projects": 0, "characters": 0, "locations": 0, "shots": 0}


def test_import_storyboard_missing_existing_character_id_rolls_back(client: TestClient, test_settings: Settings, tmp_path: Path) -> None:
    vc, vl = _write_img(tmp_path / "valid_char.png", b"valid-char"), _write_img(tmp_path / "valid_loc.png", b"valid-loc")
    res = client.post("/api/projects/import-storyboard", json={
        "name": "Rollback Missing Char",
        "characters": [{"key": "maya", "name": "Maya", "prompt_tokens": "maya", "reference_paths": [str(vc)]}],
        "locations": [{"key": "cafe", "name": "Cafe", "prompt_tokens": "cafe", "anchor_image_path": str(vl)}],
        "shots": [{"prompt": "Valid shot", "character_key": "maya", "location_key": "cafe"}, {"prompt": "Broken shot", "character_id": "nonexistent-char-id"}],
    })
    assert res.status_code == 404
    assert _db_counts(test_settings.db_path) == {"projects": 0, "characters": 0, "locations": 0, "shots": 0}
    assert list(test_settings.characters_dir.iterdir()) == [] and list(test_settings.locations_dir.iterdir()) == []


def test_import_storyboard_missing_existing_location_id_rolls_back(client: TestClient, test_settings: Settings, tmp_path: Path) -> None:
    vc = _write_img(tmp_path / "valid_char.png", b"valid-char")
    res = client.post("/api/projects/import-storyboard", json={
        "name": "Rollback Missing Loc",
        "characters": [{"key": "maya", "name": "Maya", "prompt_tokens": "maya", "reference_paths": [str(vc)]}],
        "shots": [{"prompt": "Broken shot", "character_key": "maya", "location_id": "nonexistent-loc-id"}],
    })
    assert res.status_code == 404
    assert _db_counts(test_settings.db_path) == {"projects": 0, "characters": 0, "locations": 0, "shots": 0}
    assert list(test_settings.characters_dir.iterdir()) == []


def test_import_storyboard_invalid_or_missing_local_images_rolls_back(client: TestClient, test_settings: Settings, tmp_path: Path) -> None:
    good = _write_img(tmp_path / "good.png", b"good-bytes")
    bad_ext = _write_img(tmp_path / "notes.txt", b"not-an-image")
    empty = _write_img(tmp_path / "empty.png", b"")
    missing = tmp_path / "does_not_exist.png"

    for payload in [
        {"name": "Missing Char Image", "characters": [{"key": "c1", "name": "Good", "prompt_tokens": "good", "reference_paths": [str(good)]}, {"key": "c2", "name": "Miss", "prompt_tokens": "missing", "reference_paths": [str(missing)]}], "shots": [{"prompt": "Shot 1", "character_key": "c1"}]},
        {"name": "Bad Ext Anchor", "characters": [{"key": "c1", "name": "Good", "prompt_tokens": "good", "reference_paths": [str(good)]}], "locations": [{"key": "l1", "name": "Bad", "prompt_tokens": "room", "anchor_image_path": str(bad_ext)}], "shots": [{"prompt": "Shot 1", "character_key": "c1", "location_key": "l1"}]},
        {"name": "Empty Char Img", "characters": [{"key": "c1", "name": "Empty", "prompt_tokens": "empty", "reference_paths": [str(empty)]}], "shots": [{"prompt": "Shot 1", "character_key": "c1"}]},
    ]:
        assert client.post("/api/projects/import-storyboard", json=payload).status_code == 400
        assert _db_counts(test_settings.db_path) == {"projects": 0, "characters": 0, "locations": 0, "shots": 0}
        assert list(test_settings.characters_dir.iterdir()) == [] and list(test_settings.locations_dir.iterdir()) == []


def test_import_storyboard_db_error_rolls_back_rows_and_media_files(test_settings: Settings, tmp_path: Path) -> None:
    char_img, loc_img = _write_img(tmp_path / "char.png", b"char-bytes"), _write_img(tmp_path / "loc.jpg", b"loc-bytes")
    with TestClient(create_app(test_settings), raise_server_exceptions=False) as tc:
        conn = get_connection(test_settings.db_path)
        try:
            with conn:
                conn.execute("CREATE TRIGGER abort_shot_insert BEFORE INSERT ON shots BEGIN SELECT RAISE(ABORT, 'simulated DB failure'); END;")
        finally:
            conn.close()
        res = tc.post("/api/projects/import-storyboard", json={
            "name": "Atomic DB Failure",
            "characters": [{"key": "maya", "name": "Maya", "prompt_tokens": "maya", "reference_paths": [str(char_img)]}],
            "locations": [{"key": "diner", "name": "Diner", "prompt_tokens": "diner", "anchor_image_path": str(loc_img)}],
            "shots": [{"prompt": "Maya sits at counter", "character_key": "maya", "location_key": "diner"}],
        })
        assert res.status_code == 500
    assert _db_counts(test_settings.db_path) == {"projects": 0, "characters": 0, "locations": 0, "shots": 0}
    assert list(test_settings.characters_dir.iterdir()) == [] and list(test_settings.locations_dir.iterdir()) == []

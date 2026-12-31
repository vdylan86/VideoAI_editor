from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers import characters, locations, media, projects, shots


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    """Create an isolated FastAPI test app with T1.4 routers mounted."""
    app = create_app(test_settings)
    app.include_router(projects.router)
    app.include_router(characters.router)
    app.include_router(locations.router)
    app.include_router(shots.router)
    app.include_router(media.router)

    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Projects CRUD
# ---------------------------------------------------------------------------


def test_projects_crud_and_shots_ordering(client: TestClient) -> None:
    # Initially empty
    res = client.get("/api/projects")
    assert res.status_code == 200
    assert res.json() == []

    # Create
    res = client.post(
        "/api/projects",
        json={"name": "Neon Noir", "description": "Cyberpunk short film"},
    )
    assert res.status_code == 201
    proj = res.json()
    assert proj["name"] == "Neon Noir"
    assert proj["description"] == "Cyberpunk short film"
    assert proj["id"]
    proj_id = proj["id"]

    # List includes created project
    res = client.get("/api/projects")
    assert res.status_code == 200
    assert len(res.json()) == 1
    assert res.json()[0]["id"] == proj_id

    # Add shots out of order to verify GET /api/projects/{id} orders by order_index
    s2 = client.post(
        f"/api/projects/{proj_id}/shots",
        json={"order_index": 2, "prompt": "Third shot"},
    )
    assert s2.status_code == 201
    s0 = client.post(
        f"/api/projects/{proj_id}/shots",
        json={"order_index": 0, "prompt": "First shot"},
    )
    assert s0.status_code == 201
    s1 = client.post(
        f"/api/projects/{proj_id}/shots",
        json={"order_index": 1, "prompt": "Second shot"},
    )
    assert s1.status_code == 201

    # Read project detail includes shots ordered by order_index
    res = client.get(f"/api/projects/{proj_id}")
    assert res.status_code == 200
    detail = res.json()
    assert detail["id"] == proj_id
    assert [s["order_index"] for s in detail["shots"]] == [0, 1, 2]
    assert [s["prompt"] for s in detail["shots"]] == [
        "First shot",
        "Second shot",
        "Third shot",
    ]

    # Update project
    res = client.patch(
        f"/api/projects/{proj_id}",
        json={"name": "Neon Noir Director's Cut"},
    )
    assert res.status_code == 200
    assert res.json()["name"] == "Neon Noir Director's Cut"
    assert res.json()["description"] == "Cyberpunk short film"

    # Delete project cascades to shots
    res = client.delete(f"/api/projects/{proj_id}")
    assert res.status_code == 204
    assert client.get(f"/api/projects/{proj_id}").status_code == 404
    assert client.get("/api/projects").json() == []


def test_project_not_found_returns_404(client: TestClient) -> None:
    assert client.get("/api/projects/missing-id").status_code == 404
    assert (
        client.patch("/api/projects/missing-id", json={"name": "Updated"}).status_code
        == 404
    )
    assert client.delete("/api/projects/missing-id").status_code == 404


# ---------------------------------------------------------------------------
# Characters CRUD + Multipart Upload Validation
# ---------------------------------------------------------------------------


def test_characters_crud_and_file_cleanup(
    client: TestClient, test_settings: Settings
) -> None:
    res = client.post(
        "/api/characters",
        data={
            "name": "Maya",
            "prompt_tokens": "woman in red leather jacket, short black hair",
            "face_weight": "0.9",
        },
        files=[
            ("files", ("front.png", b"\x89PNG\r\n\x1a\nfake_png_1", "image/png")),
            ("files", ("side.jpg", b"\xff\xd8\xff\xe0fake_jpg_2", "image/jpeg")),
        ],
    )
    assert res.status_code == 201
    char = res.json()
    char_id = char["id"]
    assert char["name"] == "Maya"
    assert char["face_weight"] == pytest.approx(0.9)
    assert len(char["reference_paths"]) == 2
    for rel_path in char["reference_paths"]:
        assert rel_path.startswith(f"characters/{char_id}/")
        disk_file = test_settings.media_dir / rel_path
        assert disk_file.is_file()
        # Verify retrievable via /media/
        media_res = client.get(f"/media/{rel_path}")
        assert media_res.status_code == 200

    # List characters
    list_res = client.get("/api/characters")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert list_res.json()[0]["id"] == char_id

    # Delete character cleans up DB row and files
    del_res = client.delete(f"/api/characters/{char_id}")
    assert del_res.status_code == 204
    assert client.get("/api/characters").json() == []
    assert not (test_settings.characters_dir / char_id).exists()
    assert client.delete(f"/api/characters/{char_id}").status_code == 404


def test_characters_validation_rejects_bad_count_type_and_empty_files(
    client: TestClient,
) -> None:
    # 0 files -> 400 or 422
    res_zero = client.post(
        "/api/characters",
        data={"name": "Zero", "prompt_tokens": "person"},
    )
    assert res_zero.status_code in (400, 422)

    # 6 files (>5 max) -> 400 or 422
    six_files = [
        ("files", (f"img_{i}.png", b"pngdata", "image/png")) for i in range(6)
    ]
    res_six = client.post(
        "/api/characters",
        data={"name": "TooMany", "prompt_tokens": "person"},
        files=six_files,
    )
    assert res_six.status_code in (400, 422)

    # Invalid extension -> 400 or 422
    res_ext = client.post(
        "/api/characters",
        data={"name": "BadExt", "prompt_tokens": "person"},
        files=[("files", ("malware.exe", b"MZ...", "application/octet-stream"))],
    )
    assert res_ext.status_code in (400, 422)

    # Empty file -> 400 or 422
    res_empty = client.post(
        "/api/characters",
        data={"name": "Empty", "prompt_tokens": "person"},
        files=[("files", ("blank.png", b"", "image/png"))],
    )
    assert res_empty.status_code in (400, 422)


# ---------------------------------------------------------------------------
# Locations CRUD + Anchor Upload Validation
# ---------------------------------------------------------------------------


def test_locations_crud_and_validation(
    client: TestClient, test_settings: Settings
) -> None:
    # Invalid extension rejected
    bad_res = client.post(
        "/api/locations",
        data={"name": "BadLoc", "prompt_tokens": "room"},
        files=[("file", ("notes.txt", b"not an image", "text/plain"))],
    )
    assert bad_res.status_code in (400, 422)

    # Empty anchor rejected
    empty_res = client.post(
        "/api/locations",
        data={"name": "EmptyLoc", "prompt_tokens": "room"},
        files=[("file", ("room.webp", b"", "image/webp"))],
    )
    assert empty_res.status_code in (400, 422)

    # Valid create
    res = client.post(
        "/api/locations",
        data={
            "name": "Cyberpunk Diner",
            "prompt_tokens": "dimly lit neon diner, rain outside",
            "scene_weight": "0.7",
        },
        files=[("file", ("diner.webp", b"RIFFxxxxWEBPdata", "image/webp"))],
    )
    assert res.status_code == 201
    loc = res.json()
    loc_id = loc["id"]
    assert loc["name"] == "Cyberpunk Diner"
    assert loc["scene_weight"] == pytest.approx(0.7)
    assert loc["anchor_image_path"].startswith(f"locations/{loc_id}/")
    anchor_disk = test_settings.media_dir / loc["anchor_image_path"]
    assert anchor_disk.is_file()

    # List
    list_res = client.get("/api/locations")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1

    # Delete cleans up DB + files
    del_res = client.delete(f"/api/locations/{loc_id}")
    assert del_res.status_code == 204
    assert client.get("/api/locations").json() == []
    assert not (test_settings.locations_dir / loc_id).exists()
    assert client.delete(f"/api/locations/{loc_id}").status_code == 404


# ---------------------------------------------------------------------------
# Shots CRUD + Foreign Key 404 Checks
# ---------------------------------------------------------------------------


def test_shots_crud_and_reference_validation(client: TestClient) -> None:
    proj = client.post("/api/projects", json={"name": "Shot Test"}).json()
    proj_id = proj["id"]

    char = client.post(
        "/api/characters",
        data={"name": "Hero", "prompt_tokens": "hero"},
        files=[("files", ("hero.png", b"pngbytes", "image/png"))],
    ).json()
    loc = client.post(
        "/api/locations",
        data={"name": "Alley", "prompt_tokens": "dark alley"},
        files=[("file", ("alley.jpg", b"jpgbytes", "image/jpeg"))],
    ).json()

    # Missing project -> 404
    assert (
        client.post(
            "/api/projects/nonexistent/shots",
            json={"order_index": 0, "prompt": "Test"},
        ).status_code
        == 404
    )

    # Missing character -> 404
    assert (
        client.post(
            f"/api/projects/{proj_id}/shots",
            json={
                "order_index": 0,
                "prompt": "Test",
                "character_id": "missing-char",
            },
        ).status_code
        == 404
    )

    # Missing location -> 404
    assert (
        client.post(
            f"/api/projects/{proj_id}/shots",
            json={
                "order_index": 0,
                "prompt": "Test",
                "location_id": "missing-loc",
            },
        ).status_code
        == 404
    )

    # Valid shot creation
    res = client.post(
        f"/api/projects/{proj_id}/shots",
        json={
            "order_index": 0,
            "prompt": "Hero walks down alley",
            "negative_prompt": "blurry",
            "character_id": char["id"],
            "location_id": loc["id"],
            "camera_preset": "dolly_in",
            "duration_sec": 5,
            "seed": 42,
        },
    )
    assert res.status_code == 201
    shot = res.json()
    shot_id = shot["id"]
    assert shot["project_id"] == proj_id
    assert shot["character_id"] == char["id"]
    assert shot["location_id"] == loc["id"]
    assert shot["camera_preset"] == "dolly_in"
    assert shot["duration_sec"] == 5
    assert shot["seed"] == 42
    assert shot["status"] == "draft"

    # PATCH with nonexistent character -> 404
    assert (
        client.patch(
            f"/api/shots/{shot_id}",
            json={"character_id": "nope"},
        ).status_code
        == 404
    )

    # PATCH with nonexistent location -> 404
    assert (
        client.patch(
            f"/api/shots/{shot_id}",
            json={"location_id": "nope"},
        ).status_code
        == 404
    )

    # Valid PATCH including clearing character_id to null
    patch_res = client.patch(
        f"/api/shots/{shot_id}",
        json={
            "prompt": "Hero runs",
            "camera_preset": "pan_left",
            "character_id": None,
            "order_index": 3,
        },
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["prompt"] == "Hero runs"
    assert updated["camera_preset"] == "pan_left"
    assert updated["character_id"] is None
    assert updated["location_id"] == loc["id"]
    assert updated["order_index"] == 3

    # Missing shot -> 404
    assert client.patch("/api/shots/missing-shot", json={"prompt": "x"}).status_code == 404
    assert client.delete("/api/shots/missing-shot").status_code == 404

    # Delete shot
    assert client.delete(f"/api/shots/{shot_id}").status_code == 204
    detail = client.get(f"/api/projects/{proj_id}").json()
    assert detail["shots"] == []


# ---------------------------------------------------------------------------
# /media/ Serving, Path-Traversal Security, and HTTP Range Requests
# ---------------------------------------------------------------------------


def test_media_path_traversal_rejection(
    client: TestClient, test_settings: Settings
) -> None:
    # Create a secret file outside media_dir (in DATA_ROOT/db)
    secret_file = test_settings.db_dir / "secret.txt"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    secret_file.write_text("TOP_SECRET", encoding="utf-8")

    # Traversal attempts must be rejected (400/403/404), never 200
    traversal_paths = [
        "/media/%2e%2e/db/secret.txt",
        "/media/%2e%2e%2fdb%2fsecret.txt",
        "/media/clips/..%2f..%2fdb/secret.txt",
        "/media/..%5cdb%5csecret.txt",
        "/media/C:/Windows/win.ini",
        "/media//etc/passwd",
    ]
    for path in traversal_paths:
        res = client.get(path)
        assert res.status_code in (400, 403, 404), f"Unexpected {res.status_code} for {path}"
        assert "TOP_SECRET" not in res.text

    # Missing file inside media_dir -> 404
    assert client.get("/media/clips/does_not_exist.mp4").status_code == 404


def test_media_full_and_range_requests(
    client: TestClient, test_settings: Settings
) -> None:
    clip_path = test_settings.clips_dir / "sample.mp4"
    clip_path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"  # 36 bytes
    clip_path.write_bytes(payload)

    # Full response (200)
    full_res = client.get("/media/clips/sample.mp4")
    assert full_res.status_code == 200
    assert full_res.headers["accept-ranges"] == "bytes"
    assert full_res.headers["content-length"] == "36"
    assert full_res.headers["content-type"].startswith("video/mp4")
    assert full_res.content == payload

    # Closed byte range (206): bytes=0-9
    r1 = client.get("/media/clips/sample.mp4", headers={"Range": "bytes=0-9"})
    assert r1.status_code == 206
    assert r1.headers["accept-ranges"] == "bytes"
    assert r1.headers["content-range"] == "bytes 0-9/36"
    assert r1.headers["content-length"] == "10"
    assert r1.headers["content-type"].startswith("video/mp4")
    assert r1.content == b"0123456789"

    # Open-ended range (206): bytes=26-
    r2 = client.get("/media/clips/sample.mp4", headers={"Range": "bytes=26-"})
    assert r2.status_code == 206
    assert r2.headers["content-range"] == "bytes 26-35/36"
    assert r2.headers["content-length"] == "10"
    assert r2.content == b"QRSTUVWXYZ"

    # Suffix range (206): bytes=-6
    r3 = client.get("/media/clips/sample.mp4", headers={"Range": "bytes=-6"})
    assert r3.status_code == 206
    assert r3.headers["content-range"] == "bytes 30-35/36"
    assert r3.headers["content-length"] == "6"
    assert r3.content == b"UVWXYZ"

    # Clamped end range (206): bytes=30-999
    r4 = client.get("/media/clips/sample.mp4", headers={"Range": "bytes=30-999"})
    assert r4.status_code == 206
    assert r4.headers["content-range"] == "bytes 30-35/36"
    assert r4.headers["content-length"] == "6"
    assert r4.content == b"UVWXYZ"

    # Invalid / out-of-bounds ranges -> 416
    for bad_range in [
        "bytes=100-200",
        "bytes=20-10",
        "bytes=-0",
        "bytes=-",
        "bytes=abc-def",
        "items=0-5",
    ]:
        bad_res = client.get(
            "/media/clips/sample.mp4", headers={"Range": bad_range}
        )
        assert bad_res.status_code == 416, f"Expected 416 for {bad_range}, got {bad_res.status_code}"
        assert bad_res.headers["content-range"] == "bytes */36"

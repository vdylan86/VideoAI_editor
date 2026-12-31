from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings


def test_projects_crud_and_shots_ordering(client: TestClient) -> None:
    assert client.get("/api/projects").json() == []
    res = client.post("/api/projects", json={"name": "Neon Noir", "description": "Cyberpunk short film"})
    assert res.status_code == 201
    proj = res.json()
    proj_id = proj["id"]
    assert proj["name"] == "Neon Noir" and proj["description"] == "Cyberpunk short film" and proj_id
    assert len(client.get("/api/projects").json()) == 1 and client.get("/api/projects").json()[0]["id"] == proj_id

    for idx, prompt in ((2, "Third shot"), (0, "First shot"), (1, "Second shot")):
        assert client.post(f"/api/projects/{proj_id}/shots", json={"order_index": idx, "prompt": prompt}).status_code == 201

    detail = client.get(f"/api/projects/{proj_id}").json()
    assert detail["id"] == proj_id
    assert [s["order_index"] for s in detail["shots"]] == [0, 1, 2]
    assert [s["prompt"] for s in detail["shots"]] == ["First shot", "Second shot", "Third shot"]

    upd = client.patch(f"/api/projects/{proj_id}", json={"name": "Neon Noir Director's Cut"})
    assert upd.status_code == 200 and upd.json()["name"] == "Neon Noir Director's Cut"
    assert upd.json()["description"] == "Cyberpunk short film"

    assert client.delete(f"/api/projects/{proj_id}").status_code == 204
    assert client.get(f"/api/projects/{proj_id}").status_code == 404 and client.get("/api/projects").json() == []


def test_project_not_found_returns_404(client: TestClient) -> None:
    assert client.get("/api/projects/missing-id").status_code == 404
    assert client.patch("/api/projects/missing-id", json={"name": "Updated"}).status_code == 404
    assert client.delete("/api/projects/missing-id").status_code == 404


def test_characters_crud_and_file_cleanup(client: TestClient, test_settings: Settings) -> None:
    res = client.post(
        "/api/characters",
        data={"name": "Maya", "prompt_tokens": "woman in red leather jacket, short black hair", "face_weight": "0.9"},
        files=[("files", ("front.png", b"\x89PNG\r\n\x1a\nfake_png_1", "image/png")), ("files", ("side.jpg", b"\xff\xd8\xff\xe0fake_jpg_2", "image/jpeg"))],
    )
    assert res.status_code == 201
    char = res.json()
    char_id = char["id"]
    assert char["name"] == "Maya" and char["face_weight"] == pytest.approx(0.9) and len(char["reference_paths"]) == 2
    for rel_path in char["reference_paths"]:
        assert rel_path.startswith(f"characters/{char_id}/") and (test_settings.media_dir / rel_path).is_file()
        assert client.get(f"/media/{rel_path}").status_code == 200

    listed = client.get("/api/characters").json()
    assert len(listed) == 1 and listed[0]["id"] == char_id
    assert client.delete(f"/api/characters/{char_id}").status_code == 204
    assert client.get("/api/characters").json() == [] and not (test_settings.characters_dir / char_id).exists()
    assert client.delete(f"/api/characters/{char_id}").status_code == 404


def test_characters_validation_rejects_bad_count_type_and_empty_files(client: TestClient) -> None:
    assert client.post("/api/characters", data={"name": "Zero", "prompt_tokens": "person"}).status_code in (400, 422)
    six = [("files", (f"img_{i}.png", b"pngdata", "image/png")) for i in range(6)]
    assert client.post("/api/characters", data={"name": "TooMany", "prompt_tokens": "person"}, files=six).status_code in (400, 422)
    assert client.post("/api/characters", data={"name": "BadExt", "prompt_tokens": "person"}, files=[("files", ("malware.exe", b"MZ...", "application/octet-stream"))]).status_code in (400, 422)
    assert client.post("/api/characters", data={"name": "Empty", "prompt_tokens": "person"}, files=[("files", ("blank.png", b"", "image/png"))]).status_code in (400, 422)


def test_locations_crud_and_validation(client: TestClient, test_settings: Settings) -> None:
    assert client.post("/api/locations", data={"name": "BadLoc", "prompt_tokens": "room"}, files=[("file", ("notes.txt", b"not an image", "text/plain"))]).status_code in (400, 422)
    assert client.post("/api/locations", data={"name": "EmptyLoc", "prompt_tokens": "room"}, files=[("file", ("room.webp", b"", "image/webp"))]).status_code in (400, 422)

    res = client.post("/api/locations", data={"name": "Cyberpunk Diner", "prompt_tokens": "dimly lit neon diner, rain outside", "scene_weight": "0.7"}, files=[("file", ("diner.webp", b"RIFFxxxxWEBPdata", "image/webp"))])
    assert res.status_code == 201
    loc = res.json()
    loc_id = loc["id"]
    assert loc["name"] == "Cyberpunk Diner" and loc["scene_weight"] == pytest.approx(0.7)
    assert loc["anchor_image_path"].startswith(f"locations/{loc_id}/") and (test_settings.media_dir / loc["anchor_image_path"]).is_file()
    assert len(client.get("/api/locations").json()) == 1
    assert client.delete(f"/api/locations/{loc_id}").status_code == 204
    assert client.get("/api/locations").json() == [] and not (test_settings.locations_dir / loc_id).exists()
    assert client.delete(f"/api/locations/{loc_id}").status_code == 404


def test_shots_crud_and_reference_validation(client: TestClient) -> None:
    proj_id = client.post("/api/projects", json={"name": "Shot Test"}).json()["id"]
    char = client.post("/api/characters", data={"name": "Hero", "prompt_tokens": "hero"}, files=[("files", ("hero.png", b"pngbytes", "image/png"))]).json()
    loc = client.post("/api/locations", data={"name": "Alley", "prompt_tokens": "dark alley"}, files=[("file", ("alley.jpg", b"jpgbytes", "image/jpeg"))]).json()

    assert client.post("/api/projects/nonexistent/shots", json={"order_index": 0, "prompt": "Test"}).status_code == 404
    assert client.post(f"/api/projects/{proj_id}/shots", json={"order_index": 0, "prompt": "Test", "character_id": "missing-char"}).status_code == 404
    assert client.post(f"/api/projects/{proj_id}/shots", json={"order_index": 0, "prompt": "Test", "location_id": "missing-loc"}).status_code == 404

    res = client.post(f"/api/projects/{proj_id}/shots", json={"order_index": 0, "prompt": "Hero walks down alley", "negative_prompt": "blurry", "character_id": char["id"], "location_id": loc["id"], "camera_preset": "dolly_in", "duration_sec": 5, "seed": 42})
    assert res.status_code == 201
    shot = res.json()
    shot_id = shot["id"]
    assert shot["project_id"] == proj_id and shot["character_id"] == char["id"] and shot["location_id"] == loc["id"]
    assert shot["camera_preset"] == "dolly_in" and shot["duration_sec"] == 5 and shot["seed"] == 42 and shot["status"] == "draft"

    assert client.patch(f"/api/shots/{shot_id}", json={"character_id": "nope"}).status_code == 404
    assert client.patch(f"/api/shots/{shot_id}", json={"location_id": "nope"}).status_code == 404

    upd = client.patch(f"/api/shots/{shot_id}", json={"prompt": "Hero runs", "camera_preset": "pan_left", "character_id": None, "order_index": 3})
    assert upd.status_code == 200
    u = upd.json()
    assert u["prompt"] == "Hero runs" and u["camera_preset"] == "pan_left" and u["character_id"] is None and u["location_id"] == loc["id"] and u["order_index"] == 3

    assert client.patch("/api/shots/missing-shot", json={"prompt": "x"}).status_code == 404
    assert client.delete("/api/shots/missing-shot").status_code == 404
    assert client.delete(f"/api/shots/{shot_id}").status_code == 204
    assert client.get(f"/api/projects/{proj_id}").json()["shots"] == []


def test_media_path_traversal_rejection(client: TestClient, test_settings: Settings) -> None:
    secret = test_settings.db_dir / "secret.txt"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("TOP_SECRET", encoding="utf-8")
    for path in ("/media/%2e%2e/db/secret.txt", "/media/%2e%2e%2fdb%2fsecret.txt", "/media/clips/..%2f..%2fdb/secret.txt", "/media/..%5cdb%5csecret.txt", "/media/C:/Windows/win.ini", "/media//etc/passwd"):
        res = client.get(path)
        assert res.status_code in (400, 403, 404) and "TOP_SECRET" not in res.text
    assert client.get("/media/clips/does_not_exist.mp4").status_code == 404


def test_media_full_and_range_requests(client: TestClient, test_settings: Settings) -> None:
    clip = test_settings.clips_dir / "sample.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    clip.write_bytes(payload)

    full = client.get("/media/clips/sample.mp4")
    assert full.status_code == 200 and full.headers["accept-ranges"] == "bytes" and full.headers["content-length"] == "36"
    assert full.headers["content-type"].startswith("video/mp4") and full.content == payload

    for hdr, cr, cl, body in (
        ("bytes=0-9", "bytes 0-9/36", "10", b"0123456789"),
        ("bytes=26-", "bytes 26-35/36", "10", b"QRSTUVWXYZ"),
        ("bytes=-6", "bytes 30-35/36", "6", b"UVWXYZ"),
        ("bytes=30-999", "bytes 30-35/36", "6", b"UVWXYZ"),
    ):
        r = client.get("/media/clips/sample.mp4", headers={"Range": hdr})
        assert r.status_code == 206 and r.headers["accept-ranges"] == "bytes"
        assert r.headers["content-range"] == cr and r.headers["content-length"] == cl and r.content == body

    for bad in ("bytes=100-200", "bytes=20-10", "bytes=-0", "bytes=-", "bytes=abc-def", "items=0-5"):
        r = client.get("/media/clips/sample.mp4", headers={"Range": bad})
        assert r.status_code == 416 and r.headers["content-range"] == "bytes */36"

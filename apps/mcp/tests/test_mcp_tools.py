from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

MCP_DIR = Path(__file__).resolve().parents[1]
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

import server  # noqa: E402


REQUIRED_TOOLS = {
    "create_project",
    "create_character",
    "create_location",
    "add_shot",
    "import_storyboard",
    "generate_keyframe",
    "approve_keyframe",
    "animate_shot",
    "get_job_status",
    "export_film",
}

HELPER_TOOLS = {
    "get_health",
    "list_projects",
    "get_project",
    "list_characters",
    "list_locations",
    "list_exports",
}


def _parse_multipart(request: httpx.Request) -> tuple[dict[str, str], list[tuple[str, str, bytes]]]:
    """Parse multipart/form-data body into text fields and (field_name, filename, bytes) tuples."""
    content_type = request.headers.get("content-type", "")
    boundary_marker = "boundary="
    assert boundary_marker in content_type, f"Expected multipart boundary in {content_type!r}"
    boundary = content_type.split(boundary_marker, 1)[1].strip().strip('"').encode("ascii")
    raw_parts = request.content.split(b"--" + boundary)

    fields: dict[str, str] = {}
    files: list[tuple[str, str, bytes]] = []
    for part in raw_parts:
        if not part or part in (b"--", b"--\r\n", b"\r\n"):
            continue
        trimmed = part.lstrip(b"\r\n")
        if trimmed.startswith(b"--"):
            continue
        header_blob, _, body = trimmed.partition(b"\r\n\r\n")
        if body.endswith(b"\r\n"):
            body = body[:-2]
        headers_text = header_blob.decode("utf-8", errors="replace")
        name = ""
        filename: str | None = None
        for line in headers_text.split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                for token in line.split(";"):
                    token = token.strip()
                    if token.startswith("name="):
                        name = token.split("=", 1)[1].strip('"')
                    elif token.startswith("filename="):
                        filename = token.split("=", 1)[1].strip('"')
        if filename is not None:
            files.append((name, filename, body))
        elif name:
            fields[name] = body.decode("utf-8")
    return fields, files


def _install_mock_transport(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
    *,
    base_url: str = "http://127.0.0.1:8000",
) -> list[httpx.Request]:
    """Patch server.create_http_client with an httpx.MockTransport and record requests."""
    recorded: list[httpx.Request] = []

    def _wrapped(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        return handler(request)

    transport = httpx.MockTransport(_wrapped)
    monkeypatch.setenv("HIGGS_API_URL", base_url)
    monkeypatch.setattr(
        server,
        "create_http_client",
        lambda: httpx.AsyncClient(
            base_url=server.get_api_base_url(),
            transport=transport,
            timeout=30.0,
        ),
    )
    return recorded


def _make_image_file(tmp_path: Path, filename: str, payload: bytes = b"\x89PNG\r\n\x1a\nfake") -> Path:
    path = tmp_path / filename
    path.write_bytes(payload)
    return path


class TestMcpSchemaAndConfig:
    async def test_lists_all_required_tools_with_valid_schemas(self) -> None:
        tools = await server.mcp.list_tools()
        by_name = {tool.name: tool for tool in tools}

        assert REQUIRED_TOOLS.issubset(by_name.keys())
        assert HELPER_TOOLS.issubset(by_name.keys())

        for name in REQUIRED_TOOLS | HELPER_TOOLS:
            tool = by_name[name]
            assert tool.description and tool.description.strip()
            schema = tool.input_schema
            assert schema["type"] == "object"
            assert isinstance(schema.get("properties"), dict)

        char_props = by_name["create_character"].input_schema["properties"]
        assert {"name", "prompt_tokens", "image_paths", "face_weight"}.issubset(char_props.keys())

        loc_props = by_name["create_location"].input_schema["properties"]
        assert {"name", "prompt_tokens", "anchor_image_path", "scene_weight"}.issubset(loc_props.keys())

        import_props = by_name["import_storyboard"].input_schema["properties"]
        assert {"name", "description", "characters", "locations", "shots"}.issubset(import_props.keys())

    def test_api_url_env_var_default_and_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("HIGGS_API_URL", raising=False)
        assert server.get_api_base_url() == "http://127.0.0.1:8000"

        monkeypatch.setenv("HIGGS_API_URL", "http://127.0.0.1:9001/")
        assert server.get_api_base_url() == "http://127.0.0.1:9001"


class TestMcpToolsHappyPath:
    async def test_create_project(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expected = {
            "id": "proj-1",
            "name": "Cyber Noir",
            "description": "Rainy neon short",
            "created_at": "2026-12-30 10:00:00",
            "updated_at": "2026-12-30 10:00:00",
        }
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(201, json=expected),
        )

        result = await server.create_project(name="Cyber Noir", description="Rainy neon short")
        assert result == expected
        assert len(reqs) == 1
        assert reqs[0].method == "POST"
        assert reqs[0].url.path == "/api/projects"
        assert json.loads(reqs[0].content) == {
            "name": "Cyber Noir",
            "description": "Rainy neon short",
        }

    async def test_create_character_multipart(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        img1 = _make_image_file(tmp_path, "maya_front.png", b"png-bytes-1")
        img2 = _make_image_file(tmp_path, "maya_side.jpg", b"jpg-bytes-2")
        expected = {
            "id": "char-1",
            "name": "Maya",
            "prompt_tokens": "woman in red jacket",
            "face_weight": 0.9,
            "reference_paths": ["characters/char-1/ref_0.png", "characters/char-1/ref_1.jpg"],
            "created_at": "2026-12-30 10:00:00",
        }
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(201, json=expected),
        )

        result = await server.create_character(
            name="Maya",
            prompt_tokens="woman in red jacket",
            image_paths=[str(img1), str(img2)],
            face_weight=0.9,
        )
        assert result == expected
        assert reqs[0].method == "POST"
        assert reqs[0].url.path == "/api/characters"
        fields, files = _parse_multipart(reqs[0])
        assert fields == {
            "name": "Maya",
            "prompt_tokens": "woman in red jacket",
            "face_weight": "0.9",
        }
        assert files == [
            ("files", "maya_front.png", b"png-bytes-1"),
            ("files", "maya_side.jpg", b"jpg-bytes-2"),
        ]

    async def test_create_location_multipart(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        anchor = _make_image_file(tmp_path, "diner.webp", b"webp-bytes")
        expected = {
            "id": "loc-1",
            "name": "Retro Diner",
            "prompt_tokens": "neon diner at night",
            "scene_weight": 0.7,
            "anchor_image_path": "locations/loc-1/anchor.webp",
            "created_at": "2026-12-30 10:00:00",
        }
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(201, json=expected),
        )

        result = await server.create_location(
            name="Retro Diner",
            prompt_tokens="neon diner at night",
            anchor_image_path=str(anchor),
            scene_weight=0.7,
        )
        assert result == expected
        assert reqs[0].method == "POST"
        assert reqs[0].url.path == "/api/locations"
        fields, files = _parse_multipart(reqs[0])
        assert fields == {
            "name": "Retro Diner",
            "prompt_tokens": "neon diner at night",
            "scene_weight": "0.7",
        }
        assert files == [("file", "diner.webp", b"webp-bytes")]

    async def test_add_shot(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expected = {
            "id": "shot-1",
            "project_id": "proj-1",
            "order_index": 0,
            "prompt": "Maya looks out the rain-streaked window",
            "negative_prompt": "blurry",
            "character_id": "char-1",
            "location_id": "loc-1",
            "camera_preset": "dolly_in",
            "duration_sec": 3,
            "seed": 42,
            "status": "draft",
            "start_frame_path": None,
            "end_frame_path": None,
            "base_clip_path": None,
            "created_at": "2026-12-30 10:00:00",
            "updated_at": "2026-12-30 10:00:00",
        }
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(201, json=expected),
        )

        result = await server.add_shot(
            project_id="proj-1",
            order_index=0,
            prompt="Maya looks out the rain-streaked window",
            negative_prompt="blurry",
            character_id="char-1",
            location_id="loc-1",
            camera_preset="dolly_in",
            duration_sec=3,
            seed=42,
        )
        assert result == expected
        assert reqs[0].method == "POST"
        assert reqs[0].url.path == "/api/projects/proj-1/shots"
        assert json.loads(reqs[0].content) == {
            "order_index": 0,
            "prompt": "Maya looks out the rain-streaked window",
            "negative_prompt": "blurry",
            "character_id": "char-1",
            "location_id": "loc-1",
            "camera_preset": "dolly_in",
            "duration_sec": 3,
            "seed": 42,
        }

    async def test_import_storyboard(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expected = {
            "project": {
                "id": "proj-sb",
                "name": "Diner Scene",
                "description": "Two-shot sequence",
                "created_at": "2026-12-30 10:00:00",
                "updated_at": "2026-12-30 10:00:00",
            },
            "characters": [{"id": "char-inline"}],
            "locations": [{"id": "loc-inline"}],
            "shots": [{"id": "shot-0"}, {"id": "shot-1"}],
        }
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(201, json=expected),
        )

        result = await server.import_storyboard(
            name="Diner Scene",
            description="Two-shot sequence",
            characters=[
                {
                    "key": "maya",
                    "name": "Maya",
                    "prompt_tokens": "woman in red jacket",
                    "face_weight": 0.85,
                    "reference_paths": ["C:/tmp/maya.png"],
                }
            ],
            locations=[
                {
                    "key": "diner",
                    "name": "Diner",
                    "prompt_tokens": "retro neon diner",
                    "scene_weight": 0.65,
                    "anchor_image_path": "C:/tmp/diner.png",
                }
            ],
            shots=[
                {
                    "order_index": 0,
                    "prompt": "Maya enters the diner",
                    "character_key": "maya",
                    "location_key": "diner",
                    "camera_preset": "pan_left",
                    "duration_sec": 3,
                    "seed": 1001,
                },
                {
                    "prompt": "Close up on coffee cup",
                    "character_id": "existing-char-uuid",
                    "location_key": "diner",
                },
            ],
        )
        assert result == expected
        assert reqs[0].method == "POST"
        assert reqs[0].url.path == "/api/projects/import-storyboard"
        body = json.loads(reqs[0].content)
        assert body["name"] == "Diner Scene"
        assert body["characters"][0]["key"] == "maya"
        assert body["locations"][0]["key"] == "diner"
        assert body["shots"][0]["character_key"] == "maya"
        assert body["shots"][1]["character_id"] == "existing-char-uuid"

    async def test_generate_approve_and_animate_shot(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        job_s1 = {
            "id": "job-s1",
            "shot_id": "shot-1",
            "project_id": "proj-1",
            "stage": "stage1_keyframe",
            "status": "queued",
            "progress": 0.0,
            "comfy_prompt_id": None,
            "error_message": None,
            "started_at": None,
            "completed_at": None,
            "created_at": "2026-12-30 10:00:00",
        }
        shot_approved = {
            "id": "shot-1",
            "project_id": "proj-1",
            "order_index": 0,
            "prompt": "test",
            "negative_prompt": "",
            "character_id": None,
            "location_id": None,
            "camera_preset": "static",
            "duration_sec": 3,
            "seed": None,
            "status": "keyframe_approved",
            "start_frame_path": "keyframes/shot-1_start.png",
            "end_frame_path": None,
            "base_clip_path": None,
            "created_at": "2026-12-30 10:00:00",
            "updated_at": "2026-12-30 10:01:00",
        }
        job_s2 = {
            "id": "job-s2",
            "shot_id": "shot-1",
            "project_id": "proj-1",
            "stage": "stage2_animate",
            "status": "queued",
            "progress": 0.0,
            "comfy_prompt_id": None,
            "error_message": None,
            "started_at": None,
            "completed_at": None,
            "created_at": "2026-12-30 10:02:00",
        }

        def _handler(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/api/shots/shot-1/generate-keyframe":
                return httpx.Response(202, json=job_s1)
            if req.url.path == "/api/shots/shot-1/approve-keyframe":
                return httpx.Response(200, json=shot_approved)
            if req.url.path == "/api/shots/shot-1/animate":
                return httpx.Response(202, json=job_s2)
            return httpx.Response(404, json={"detail": "unexpected"})

        reqs = _install_mock_transport(monkeypatch, _handler)

        res1 = await server.generate_keyframe(
            shot_id="shot-1",
            include_end_frame=True,
            end_frame_prompt="wide angle",
            end_frame_seed=99,
        )
        assert res1 == job_s1
        assert json.loads(reqs[0].content) == {
            "include_end_frame": True,
            "end_frame_prompt": "wide angle",
            "end_frame_seed": 99,
        }

        res2 = await server.approve_keyframe(shot_id="shot-1")
        assert res2 == shot_approved
        assert reqs[1].method == "POST"

        res3 = await server.animate_shot(
            shot_id="shot-1",
            width=832,
            height=480,
            steps=6,
            cfg=1.5,
            shift=5.0,
            seed=777,
            camera_preset="orbit_subtle",
            duration_sec=5,
        )
        assert res3 == job_s2
        assert json.loads(reqs[2].content) == {
            "width": 832,
            "height": 480,
            "steps": 6,
            "cfg": 1.5,
            "shift": 5.0,
            "seed": 777,
            "camera_preset": "orbit_subtle",
            "duration_sec": 5,
        }

    async def test_get_job_status_single_and_list(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        jobs_payload = [
            {
                "id": "job-2",
                "shot_id": "shot-2",
                "project_id": "proj-1",
                "stage": "stage2_animate",
                "status": "running",
                "progress": 0.5,
                "comfy_prompt_id": "cid-2",
                "error_message": None,
                "started_at": "2026-12-30 10:02:00",
                "completed_at": None,
                "created_at": "2026-12-30 10:01:00",
            },
            {
                "id": "job-1",
                "shot_id": "shot-1",
                "project_id": "proj-1",
                "stage": "stage1_keyframe",
                "status": "failed",
                "progress": 0.25,
                "comfy_prompt_id": "cid-1",
                "error_message": "OOM",
                "started_at": "2026-12-30 10:00:00",
                "completed_at": "2026-12-30 10:00:10",
                "created_at": "2026-12-30 09:59:00",
            },
        ]
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(200, json=jobs_payload),
        )

        single = await server.get_job_status(job_id="job-1")
        assert single["id"] == "job-1"
        assert single["status"] == "failed"
        assert single["progress"] == 0.25
        assert single["shot_id"] == "shot-1"
        assert single["error_message"] == "OOM"
        assert reqs[0].url.path == "/api/jobs"
        assert reqs[0].url.params["limit"] == "200"

        listed = await server.get_job_status(project_id="proj-1", status="running", limit=10)
        assert listed == {"jobs": jobs_payload, "count": 2}
        assert reqs[1].url.params["project_id"] == "proj-1"
        assert reqs[1].url.params["status"] == "running"
        assert reqs[1].url.params["limit"] == "10"

    async def test_export_film(self, monkeypatch: pytest.MonkeyPatch) -> None:
        expected = {
            "id": "job-exp",
            "shot_id": None,
            "project_id": "proj-1",
            "stage": "stage3_export",
            "status": "queued",
            "progress": 0.0,
            "comfy_prompt_id": None,
            "error_message": None,
            "started_at": None,
            "completed_at": None,
            "created_at": "2026-12-30 10:05:00",
        }
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(202, json=expected),
        )

        result = await server.export_film(
            project_id="proj-1",
            shot_ids=["shot-1", "shot-2"],
            resolution="1920x1080",
            fps=30,
        )
        assert result == expected
        assert reqs[0].method == "POST"
        assert reqs[0].url.path == "/api/projects/proj-1/export"
        assert json.loads(reqs[0].content) == {
            "shot_ids": ["shot-1", "shot-2"],
            "resolution": "1920x1080",
            "fps": 30,
        }

    async def test_read_helpers(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def _handler(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/health":
                return httpx.Response(200, json={"status": "ok", "sqlite": True, "comfyui": True, "ffmpeg": True})
            if req.url.path == "/api/projects":
                return httpx.Response(200, json=[{"id": "p1"}])
            if req.url.path == "/api/projects/p1":
                return httpx.Response(200, json={"id": "p1", "shots": []})
            if req.url.path == "/api/characters":
                return httpx.Response(200, json=[{"id": "c1"}])
            if req.url.path == "/api/locations":
                return httpx.Response(200, json=[{"id": "l1"}])
            if req.url.path == "/api/projects/p1/exports":
                return httpx.Response(200, json=[{"id": "e1"}])
            return httpx.Response(404)

        _install_mock_transport(monkeypatch, _handler)

        assert (await server.get_health())["status"] == "ok"
        assert await server.list_projects() == {"projects": [{"id": "p1"}], "count": 1}
        assert (await server.get_project("p1"))["id"] == "p1"
        assert await server.list_characters() == {"characters": [{"id": "c1"}], "count": 1}
        assert await server.list_locations() == {"locations": [{"id": "l1"}], "count": 1}
        assert await server.list_exports("p1") == {"exports": [{"id": "e1"}], "count": 1}


class TestMcpValidationAndErrorPropagation:
    async def test_argument_validation_errors_raise_tool_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        reqs = _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(200, json={}),
        )
        bad_ext = _make_image_file(tmp_path, "notes.txt", b"not-an-image")
        empty_img = _make_image_file(tmp_path, "empty.png", b"")
        valid_img = _make_image_file(tmp_path, "ok.png", b"valid-png")

        with pytest.raises(ToolError):
            await server.create_project(name="   ")

        with pytest.raises(ToolError):
            await server.create_character(name="Maya", prompt_tokens="woman", image_paths=[])

        with pytest.raises(ToolError):
            await server.create_character(
                name="Maya",
                prompt_tokens="woman",
                image_paths=[str(valid_img)] * 6,
            )

        with pytest.raises(ToolError):
            await server.create_character(
                name="Maya",
                prompt_tokens="woman",
                image_paths=[str(tmp_path / "missing.png")],
            )

        with pytest.raises(ToolError):
            await server.create_character(
                name="Maya",
                prompt_tokens="woman",
                image_paths=[str(bad_ext)],
            )

        with pytest.raises(ToolError):
            await server.create_character(
                name="Maya",
                prompt_tokens="woman",
                image_paths=[str(empty_img)],
            )

        with pytest.raises(ToolError):
            await server.create_character(
                name="Maya",
                prompt_tokens="woman",
                image_paths=[str(valid_img)],
                face_weight=2.5,
            )

        with pytest.raises(ToolError):
            await server.create_location(
                name="Diner",
                prompt_tokens="neon",
                anchor_image_path=str(bad_ext),
            )

        with pytest.raises(ToolError):
            await server.create_location(
                name="Diner",
                prompt_tokens="neon",
                anchor_image_path=str(valid_img),
                scene_weight=-0.1,
            )

        with pytest.raises(ToolError):
            await server.add_shot(
                project_id="p1",
                order_index=-1,
                prompt="hello",
            )

        with pytest.raises(ToolError):
            await server.add_shot(
                project_id="p1",
                order_index=0,
                prompt="hello",
                camera_preset="fpv_dive",  # type: ignore[arg-type]
            )

        with pytest.raises(ToolError):
            await server.add_shot(
                project_id="p1",
                order_index=0,
                prompt="hello",
                duration_sec=4,  # type: ignore[arg-type]
            )

        with pytest.raises(ToolError):
            await server.import_storyboard(name="Proj", shots=[])

        with pytest.raises(ToolError):
            await server.import_storyboard(
                name="Proj",
                characters=[
                    {
                        "key": "maya",
                        "name": "Maya",
                        "prompt_tokens": "woman",
                        "reference_paths": ["a.png"],
                    }
                ],
                shots=[
                    {
                        "prompt": "shot 1",
                        "character_id": "uuid-1",
                        "character_key": "maya",
                    }
                ],
            )

        with pytest.raises(ToolError):
            await server.import_storyboard(
                name="Proj",
                shots=[{"prompt": "shot 1", "character_key": "missing-key"}],
            )

        with pytest.raises(ToolError):
            await server.import_storyboard(
                name="Proj",
                locations=[
                    {
                        "key": "diner",
                        "name": "Diner",
                        "prompt_tokens": "retro diner",
                        "anchor_image_path": "diner.png",
                    }
                ],
                shots=[
                    {
                        "prompt": "shot 1",
                        "location_id": "uuid-loc",
                        "location_key": "diner",
                    }
                ],
            )

        with pytest.raises(ToolError):
            await server.import_storyboard(
                name="Proj",
                shots=[{"prompt": "shot 1", "location_key": "missing-loc"}],
            )

        with pytest.raises(ToolError):
            await server.import_storyboard(
                name="Proj",
                characters=[
                    {
                        "name": "Maya",
                        "prompt_tokens": "woman",
                        "reference_paths": ["a.png"],
                    },
                    {
                        "key": "Maya",
                        "name": "Maya 2",
                        "prompt_tokens": "woman 2",
                        "reference_paths": ["b.png"],
                    },
                ],
                shots=[{"prompt": "shot 1"}],
            )

        with pytest.raises(ToolError):
            await server.animate_shot(shot_id="s1", steps=1)

        with pytest.raises(ToolError):
            await server.animate_shot(shot_id="s1", width=32)

        with pytest.raises(ToolError):
            await server.export_film(project_id="p1", shot_ids=[])

        with pytest.raises(ToolError):
            await server.export_film(project_id="p1", resolution="bad")

        with pytest.raises(ToolError):
            await server.export_film(project_id="p1", fps=60)  # type: ignore[arg-type]

        with pytest.raises(ToolError):
            await server.get_job_status(limit=0)

        assert reqs == []

    async def test_get_job_status_missing_job_raises_tool_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(200, json=[]),
        )
        with pytest.raises(ToolError, match="not-found-id"):
            await server.get_job_status(job_id="not-found-id")

    async def test_http_error_propagates_status_and_detail(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _install_mock_transport(
            monkeypatch,
            lambda req: httpx.Response(
                400,
                json={"detail": "Cannot animate shot 's1' in status 'draft'; keyframe must be approved first."},
            ),
        )
        with pytest.raises(ToolError) as exc_info:
            await server.animate_shot(shot_id="s1")

        msg = str(exc_info.value)
        assert "400" in msg
        assert "keyframe must be approved first" in msg

    async def test_connection_error_propagates_cleanly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _fail(req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection refused", request=req)

        _install_mock_transport(
            monkeypatch,
            _fail,
            base_url="http://127.0.0.1:8765",
        )
        with pytest.raises(ToolError) as exc_info:
            await server.get_health()

        msg = str(exc_info.value)
        assert "http://127.0.0.1:8765" in msg
        assert "Connection refused" in msg


class TestMcpStdioTransport:
    async def test_stdio_initialize_and_list_tools(self) -> None:
        server_script = MCP_DIR / "server.py"
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(server_script)],
            env={"HIGGS_API_URL": "http://127.0.0.1:8000"},
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                init_result = await session.initialize()
                assert init_result.server_info.name == "higgs_clone"
                assert init_result.server_info.version == "0.1.0"
                tools_result = await session.list_tools()
                names = {tool.name for tool in tools_result.tools}
                assert REQUIRED_TOOLS.issubset(names)
                assert HELPER_TOOLS.issubset(names)

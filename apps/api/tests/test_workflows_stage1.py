from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.comfy_client import ComfyClient, ComfyClientError
from app.workflows import (
    DEFAULT_STAGE1_NEGATIVE_PROMPT,
    CharacterRef,
    LocationRef,
    build_stage1_workflow,
    compose_stage1_prompt,
    load_workflow_template,
)


def _assert_valid_comfy_graph(workflow: dict[str, Any]) -> None:
    """Assert every node link [node_id, slot] targets an existing node and no LoadImage is empty."""
    assert workflow, "Workflow must not be empty"
    for node_id, node in workflow.items():
        assert isinstance(node, dict), f"Node {node_id} must be a dict"
        assert "class_type" in node, f"Node {node_id} missing class_type"
        inputs = node.get("inputs", {})
        assert isinstance(inputs, dict), f"Node {node_id} inputs must be a dict"

        if node["class_type"] == "LoadImage":
            img = inputs.get("image")
            assert isinstance(img, str) and img.strip(), (
                f"LoadImage node {node_id} has empty image path"
            )

        for key, value in inputs.items():
            if (
                isinstance(value, list)
                and len(value) == 2
                and isinstance(value[0], str)
                and isinstance(value[1], int)
            ):
                target_id = value[0]
                assert target_id in workflow, (
                    f"Node {node_id}.{key} references missing node '{target_id}'"
                )


def test_load_stage1_template_exists_and_returns_fresh_copy() -> None:
    tpl1 = load_workflow_template("stage1_keyframe.json")
    tpl2 = load_workflow_template("stage1_keyframe.json")
    assert "1" in tpl1 and "11" in tpl1 and "13" in tpl1
    tpl1["8"]["inputs"]["text"] = "mutated"
    assert tpl2["8"]["inputs"]["text"] != "mutated"


def test_build_stage1_single_character_and_location_injects_exact_values() -> None:
    wf = build_stage1_workflow(
        prompt="cinematic medium shot in neon diner",
        negative_prompt="watermark, text, blurry",
        seed=98765,
        characters=[CharacterRef(image="higgs/char_a.png", weight=0.92)],
        location=LocationRef(image="higgs/loc_diner.png", weight=0.71),
        width=1024,
        height=576,
        filename_prefix="shot_abc_start",
    )

    _assert_valid_comfy_graph(wf)
    assert wf["2"]["class_type"] == "LoadImage"
    assert wf["2"]["inputs"]["image"] == "higgs/char_a.png"
    assert wf["5"]["class_type"] == "IPAdapterFaceID"
    assert wf["5"]["inputs"]["weight"] == pytest.approx(0.92)
    assert wf["5"]["inputs"]["image"] == ["2", 0]

    assert wf["3"]["class_type"] == "LoadImage"
    assert wf["3"]["inputs"]["image"] == "higgs/loc_diner.png"
    assert wf["7"]["class_type"] == "IPAdapterAdvanced"
    assert wf["7"]["inputs"]["weight"] == pytest.approx(0.71)
    assert wf["7"]["inputs"]["image"] == ["3", 0]

    assert wf["6"]["inputs"]["model"] == ["5", 0]
    assert wf["8"]["inputs"]["text"] == "cinematic medium shot in neon diner"
    assert wf["9"]["inputs"]["text"] == "watermark, text, blurry"
    assert wf["10"]["inputs"]["width"] == 1024
    assert wf["10"]["inputs"]["height"] == 576
    assert wf["11"]["inputs"]["model"] == ["7", 0]
    assert wf["11"]["inputs"]["seed"] == 98765
    assert wf["13"]["inputs"]["filename_prefix"] == "shot_abc_start"


def test_build_stage1_zero_characters_with_location_bypasses_faceid_cleanly() -> None:
    wf = build_stage1_workflow(
        prompt="empty retro diner at night, neon reflections",
        seed=111,
        characters=[],
        location=LocationRef(image="loc_diner.png", weight=0.65),
    )

    _assert_valid_comfy_graph(wf)
    for bypassed in ("2", "4", "5"):
        assert bypassed not in wf

    assert wf["6"]["inputs"]["model"] == ["1", 0]
    assert "ipadapter" not in wf["6"]["inputs"]
    assert wf["7"]["inputs"]["model"] == ["6", 0]
    assert wf["7"]["inputs"]["ipadapter"] == ["6", 1]
    assert wf["7"]["inputs"]["image"] == ["3", 0]
    assert wf["11"]["inputs"]["model"] == ["7", 0]
    assert wf["9"]["inputs"]["text"] == DEFAULT_STAGE1_NEGATIVE_PROMPT


def test_build_stage1_two_characters_with_location_chains_faceid_nodes() -> None:
    wf = build_stage1_workflow(
        prompt="two friends talking in a diner booth",
        seed=222,
        characters=[
            CharacterRef(image="char1.png", weight=0.80),
            {"image": "char2.png", "weight": 0.75},
        ],
        location={"image": "diner.png", "weight": 0.60},
    )

    _assert_valid_comfy_graph(wf)
    assert wf["2"]["inputs"]["image"] == "char1.png"
    assert wf["5"]["inputs"]["weight"] == pytest.approx(0.80)
    assert wf["5"]["inputs"]["model"] == ["4", 0]
    assert wf["5"]["inputs"]["image"] == ["2", 0]

    # Second character LoadImage + sequential IPAdapterFaceID reusing node 4 ipadapter
    faceid_nodes = [
        (nid, node) for nid, node in wf.items() if node["class_type"] == "IPAdapterFaceID"
    ]
    assert len(faceid_nodes) == 2
    second_id, second_node = faceid_nodes[1]
    assert second_id != "5"
    assert second_node["inputs"]["model"] == ["5", 0]
    assert second_node["inputs"]["ipadapter"] == ["4", 1]
    assert second_node["inputs"]["weight"] == pytest.approx(0.75)

    second_img_id = second_node["inputs"]["image"][0]
    assert wf[second_img_id]["class_type"] == "LoadImage"
    assert wf[second_img_id]["inputs"]["image"] == "char2.png"

    assert wf["6"]["inputs"]["model"] == [second_id, 0]
    assert wf["11"]["inputs"]["model"] == ["7", 0]


@pytest.mark.parametrize("char_count", [0, 1, 2])
def test_build_stage1_zero_location_bypasses_location_ipadapter(char_count: int) -> None:
    chars = [
        CharacterRef(image=f"char_{idx}.png", weight=0.8 + 0.05 * idx)
        for idx in range(char_count)
    ]
    wf = build_stage1_workflow(
        prompt="dramatic studio portrait",
        seed=333 + char_count,
        characters=chars,
        location=None,
    )

    _assert_valid_comfy_graph(wf)
    for bypassed in ("3", "6", "7"):
        assert bypassed not in wf

    if char_count == 0:
        assert wf["11"]["inputs"]["model"] == ["1", 0]
    elif char_count == 1:
        assert wf["11"]["inputs"]["model"] == ["5", 0]
    else:
        faceid_ids = [
            nid for nid, node in wf.items() if node["class_type"] == "IPAdapterFaceID"
        ]
        assert len(faceid_ids) == 2
        assert wf["11"]["inputs"]["model"] == [faceid_ids[-1], 0]


def test_build_stage1_end_frame_prompt_and_seed_overrides() -> None:
    wf = build_stage1_workflow(
        prompt="camera starts on wide shot",
        negative_prompt="blurry",
        seed=100,
        end_frame_prompt="camera ends on close-up profile",
        end_frame_seed=101,
        filename_prefix="shot_end",
    )

    _assert_valid_comfy_graph(wf)
    assert wf["8"]["inputs"]["text"] == "camera ends on close-up profile"
    assert wf["11"]["inputs"]["seed"] == 101
    assert wf["9"]["inputs"]["text"] == "blurry"
    assert wf["13"]["inputs"]["filename_prefix"] == "shot_end"


def test_build_stage1_validation_errors() -> None:
    with pytest.raises(ValueError, match="prompt"):
        build_stage1_workflow(prompt="   ")

    with pytest.raises(ValueError, match="end_frame_prompt"):
        build_stage1_workflow(prompt="valid", end_frame_prompt="")

    with pytest.raises(ValueError, match="at most 2 characters"):
        build_stage1_workflow(
            prompt="crowd",
            characters=[
                CharacterRef("a.png"),
                CharacterRef("b.png"),
                CharacterRef("c.png"),
            ],
        )

    with pytest.raises(ValueError, match="image"):
        build_stage1_workflow(prompt="valid", characters=[CharacterRef(image="  ")])

    with pytest.raises(ValueError, match="image"):
        build_stage1_workflow(prompt="valid", location=LocationRef(image=""))


def test_compose_stage1_prompt_joins_tokens_cleanly() -> None:
    assert compose_stage1_prompt("sitting in booth") == "sitting in booth"
    assert (
        compose_stage1_prompt(
            "sitting in booth",
            character_tokens=["woman in red jacket"],
            location_tokens="neon diner at night",
        )
        == "woman in red jacket, sitting in booth, neon diner at night"
    )


@pytest.mark.asyncio
async def test_comfy_client_upload_image_success_and_error() -> None:
    captured: list[tuple[str, str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, request.url.path, request.content))
        if request.url.path == "/upload/image":
            body_text = request.content.decode("latin-1")
            if "sub_folder" in body_text:
                return httpx.Response(
                    200,
                    json={"name": "ref_0.png", "subfolder": "sub_folder", "type": "input"},
                )
            return httpx.Response(
                200,
                json={"name": "ref_root.png", "subfolder": "", "type": "input"},
            )
        return httpx.Response(500, text="error")

    client = ComfyClient(
        base_url="http://127.0.0.1:8188",
        http_transport=httpx.MockTransport(handler),
    )

    ref_with_sub = await client.upload_image(
        b"\x89PNG\r\n\x1a\nfake",
        "ref_0.png",
        subfolder="sub_folder",
    )
    ref_root = await client.upload_image(b"\x89PNG\r\n\x1a\nfake", "ref_root.png")

    assert ref_with_sub == "sub_folder/ref_0.png"
    assert ref_root == "ref_root.png"
    assert len(captured) == 2
    assert captured[0][:2] == ("POST", "/upload/image")

    bad_client = ComfyClient(
        base_url="http://127.0.0.1:8188",
        http_transport=httpx.MockTransport(lambda req: httpx.Response(500, text="boom")),
    )
    with pytest.raises(ComfyClientError, match="500"):
        await bad_client.upload_image(b"123", "x.png")

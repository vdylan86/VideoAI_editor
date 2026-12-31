from __future__ import annotations

from typing import Any

import pytest

from app.workflows import (
    CAMERA_PRESET_PROMPTS,
    DEFAULT_STAGE2_NEGATIVE_PROMPT,
    STAGE2_DURATION_FRAMES,
    build_stage2_workflow,
    compose_stage2_prompt,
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


def test_stage2_templates_exist_and_return_fresh_copies() -> None:
    i2v_1 = load_workflow_template("stage2_wan22_i2v.json")
    i2v_2 = load_workflow_template("stage2_wan22_i2v.json")
    assert i2v_1["11"]["class_type"] == "WanImageToVideo"
    i2v_1["8"]["inputs"]["text"] = "mutated"
    assert i2v_2["8"]["inputs"]["text"] != "mutated"

    flf_1 = load_workflow_template("stage2_wan22_flf2v.json")
    flf_2 = load_workflow_template("stage2_wan22_flf2v.json")
    assert flf_1["11"]["class_type"] == "WanFirstLastFrameToVideo"
    assert flf_1["17"]["class_type"] == "LoadImage"
    assert flf_1["11"]["inputs"]["start_image"] == ["10", 0]
    assert flf_1["11"]["inputs"]["end_image"] == ["17", 0]
    flf_1["8"]["inputs"]["text"] = "mutated"
    assert flf_2["8"]["inputs"]["text"] != "mutated"
    _assert_valid_comfy_graph(flf_2)


def test_camera_preset_prompts_cover_all_eight_presets() -> None:
    expected = {
        "static",
        "pan_left",
        "pan_right",
        "tilt_up",
        "tilt_down",
        "dolly_in",
        "dolly_out",
        "orbit_subtle",
    }
    assert set(CAMERA_PRESET_PROMPTS.keys()) == expected
    for preset, phrase in CAMERA_PRESET_PROMPTS.items():
        assert isinstance(phrase, str) and phrase.strip(), f"Empty phrase for {preset}"


@pytest.mark.parametrize("preset", sorted(CAMERA_PRESET_PROMPTS.keys()))
def test_build_stage2_single_frame_routes_to_i2v_with_camera_preset(preset: str) -> None:
    wf = build_stage2_workflow(
        prompt="the woman turns toward the neon sign",
        start_image="higgs_stage2/shot_1_start.png",
        camera_preset=preset,
        seed=5555,
    )

    _assert_valid_comfy_graph(wf)
    assert wf["11"]["class_type"] == "WanImageToVideo"
    assert "17" not in wf
    assert "end_image" not in wf["11"]["inputs"]
    assert wf["10"]["inputs"]["image"] == "higgs_stage2/shot_1_start.png"
    assert wf["11"]["inputs"]["start_image"] == ["10", 0]
    assert wf["11"]["inputs"]["width"] == 640
    assert wf["11"]["inputs"]["height"] == 360
    assert wf["11"]["inputs"]["length"] == 49
    assert wf["12"]["inputs"]["noise_seed"] == 5555
    assert wf["13"]["inputs"]["noise_seed"] == 5555
    assert wf["9"]["inputs"]["text"] == DEFAULT_STAGE2_NEGATIVE_PROMPT
    assert CAMERA_PRESET_PROMPTS[preset] in wf["8"]["inputs"]["text"]
    assert "the woman turns toward the neon sign" in wf["8"]["inputs"]["text"]


def test_build_stage2_first_last_frame_routes_to_flf2v() -> None:
    wf = build_stage2_workflow(
        prompt="camera glides smoothly across the diner",
        start_image="higgs_stage2/start.png",
        end_image="higgs_stage2/end.png",
        camera_preset="pan_right",
        negative_prompt="blurry, jitter",
        duration_sec=5,
        width=832,
        height=480,
        seed=8888,
        steps=6,
        cfg=1.5,
        shift=6.5,
        filename_prefix="shot_flf_01",
    )

    _assert_valid_comfy_graph(wf)
    assert wf["11"]["class_type"] == "WanFirstLastFrameToVideo"
    assert wf["10"]["inputs"]["image"] == "higgs_stage2/start.png"
    assert wf["17"]["class_type"] == "LoadImage"
    assert wf["17"]["inputs"]["image"] == "higgs_stage2/end.png"
    assert wf["11"]["inputs"]["start_image"] == ["10", 0]
    assert wf["11"]["inputs"]["end_image"] == ["17", 0]
    assert wf["11"]["inputs"]["width"] == 832
    assert wf["11"]["inputs"]["height"] == 480
    assert wf["11"]["inputs"]["length"] == STAGE2_DURATION_FRAMES[5] == 81
    assert wf["15"]["inputs"]["frame_rate"] == 16
    assert wf["15"]["inputs"]["filename_prefix"] == "shot_flf_01"
    assert wf["9"]["inputs"]["text"] == "blurry, jitter"
    assert wf["5"]["inputs"]["shift"] == pytest.approx(6.5)
    assert wf["6"]["inputs"]["shift"] == pytest.approx(6.5)
    assert wf["12"]["inputs"]["steps"] == 6
    assert wf["12"]["inputs"]["start_at_step"] == 0
    assert wf["12"]["inputs"]["end_at_step"] == 3
    assert wf["12"]["inputs"]["cfg"] == pytest.approx(1.5)
    assert wf["12"]["inputs"]["noise_seed"] == 8888
    assert wf["13"]["inputs"]["steps"] == 6
    assert wf["13"]["inputs"]["start_at_step"] == 3
    assert wf["13"]["inputs"]["end_at_step"] == 6
    assert wf["13"]["inputs"]["cfg"] == pytest.approx(1.5)
    assert wf["13"]["inputs"]["noise_seed"] == 8888


def test_compose_stage2_prompt_and_validation_errors() -> None:
    composed = compose_stage2_prompt("subtle breathing", camera_preset="dolly_in")
    assert "subtle breathing" in composed
    assert CAMERA_PRESET_PROMPTS["dolly_in"] in composed

    with pytest.raises(ValueError, match="prompt"):
        build_stage2_workflow(prompt="   ", start_image="start.png")

    with pytest.raises(ValueError, match="start_image"):
        build_stage2_workflow(prompt="valid motion", start_image="  ")

    with pytest.raises(ValueError, match="end_image"):
        build_stage2_workflow(prompt="valid motion", start_image="start.png", end_image=" ")

    with pytest.raises(ValueError, match="camera_preset"):
        build_stage2_workflow(
            prompt="valid motion",
            start_image="start.png",
            camera_preset="barrel_roll",
        )

    with pytest.raises(ValueError, match="duration_sec"):
        build_stage2_workflow(
            prompt="valid motion",
            start_image="start.png",
            duration_sec=10,
        )

    with pytest.raises(ValueError, match="steps"):
        build_stage2_workflow(
            prompt="valid motion",
            start_image="start.png",
            steps=1,
        )

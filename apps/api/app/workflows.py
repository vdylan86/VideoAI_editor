"""ComfyUI workflow builders for Higgs_clone.

Image path contract:
    ComfyUI's ``LoadImage`` node resolves filenames relative to ComfyUI's
    ``input/`` directory (e.g. ``"char_0.png"`` or ``"higgs_stage1/char_0.png"``).
    Before submitting a Stage 1 workflow built by :func:`build_stage1_workflow`,
    callers should upload local media bytes via :meth:`ComfyClient.upload_image`
    and pass the returned ComfyUI image reference string into
    :class:`CharacterRef` / :class:`LocationRef`.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_WORKFLOWS_DIR = Path(__file__).resolve().parents[3] / "workflows"
DEFAULT_STAGE1_NEGATIVE_PROMPT = (
    "blurry, deformed, extra limbs, watermark, text, low quality, "
    "cartoon, anime, oversaturated"
)
DEFAULT_STAGE2_NEGATIVE_PROMPT = (
    "static freeze frame, blurry, distorted face, extra limbs, morphing, "
    "flickering, watermark, text, oversaturated, fast jitter"
)
STAGE2_FPS = 16
STAGE2_DURATION_FRAMES: dict[int, int] = {
    3: 49,
    5: 81,
}
CAMERA_PRESET_PROMPTS: dict[str, str] = {
    "static": "static locked-off tripod shot, steady framing, subtle natural motion",
    "pan_left": "slow smooth cinematic camera pan left",
    "pan_right": "slow smooth cinematic camera pan right",
    "tilt_up": "slow smooth cinematic camera tilt up",
    "tilt_down": "slow smooth cinematic camera tilt down",
    "dolly_in": "slow smooth cinematic dolly push in toward subject",
    "dolly_out": "slow smooth cinematic dolly pull out revealing scene",
    "orbit_subtle": "subtle slow cinematic camera arc orbit around subject",
}

_MAX_STAGE1_CHARACTERS = 2


@dataclass(frozen=True)
class CharacterRef:
    """Character IP-Adapter FaceID input for Stage 1 keyframe generation."""

    image: str
    weight: float = 0.85


@dataclass(frozen=True)
class LocationRef:
    """Location scene-anchor IP-Adapter input for Stage 1 keyframe generation."""

    image: str
    weight: float = 0.65


def load_workflow_template(
    template_name: str,
    workflows_dir: Path | None = None,
) -> dict[str, Any]:
    """Load a ComfyUI API workflow JSON template and return a fresh dictionary."""
    base_dir = workflows_dir or DEFAULT_WORKFLOWS_DIR
    template_path = base_dir / template_name
    if not template_path.is_file():
        raise FileNotFoundError(f"Workflow template not found: {template_path}")
    return json.loads(template_path.read_text(encoding="utf-8"))


def compose_stage1_prompt(
    shot_prompt: str,
    *,
    character_tokens: Sequence[str] = (),
    location_tokens: str | None = None,
) -> str:
    """Combine character tokens, shot action prompt, and location tokens cleanly."""
    parts = [tok.strip() for tok in character_tokens if tok and tok.strip()]
    if shot_prompt and shot_prompt.strip():
        parts.append(shot_prompt.strip())
    if location_tokens and location_tokens.strip():
        parts.append(location_tokens.strip())
    return ", ".join(parts)


def _coerce_ref(
    raw: CharacterRef | LocationRef | Mapping[str, Any],
    *,
    default_weight: float,
    label: str,
) -> tuple[str, float]:
    """Normalize a CharacterRef/LocationRef or mapping into (image_name, weight)."""
    if isinstance(raw, (CharacterRef, LocationRef)):
        image = raw.image
        weight = raw.weight
    elif isinstance(raw, Mapping):
        image = raw.get("image") or raw.get("image_path") or ""
        weight = raw.get("weight", default_weight)
    else:
        raise TypeError(f"{label} must be a Ref dataclass or mapping, got {type(raw).__name__}")

    if not isinstance(image, str) or not image.strip():
        raise ValueError(f"{label} image must be a non-empty ComfyUI image path/name.")

    weight_val = float(weight)
    if not (0.0 <= weight_val <= 2.0):
        raise ValueError(f"{label} weight must be between 0.0 and 2.0, got {weight_val}.")

    return image.strip(), weight_val


def _next_node_id(workflow: dict[str, Any]) -> str:
    """Return the next unused numeric string node ID in a workflow graph."""
    numeric_ids = [int(k) for k in workflow if k.isdigit()]
    next_id = max(numeric_ids, default=0) + 1
    return str(next_id)


def _apply_stage1_characters(
    wf: dict[str, Any],
    characters: list[tuple[str, float]],
) -> tuple[list[Any], list[Any] | None]:
    """Wire 0, 1, or 2 character FaceID branches and return (model_ref, faceid_adapter_ref)."""
    if not characters:
        for node_id in ("2", "4", "5"):
            wf.pop(node_id, None)
        return ["1", 0], None

    char1_image, char1_weight = characters[0]
    wf["2"]["inputs"]["image"] = char1_image
    wf["4"]["inputs"]["model"] = ["1", 0]
    wf["5"]["inputs"]["model"] = ["4", 0]
    wf["5"]["inputs"]["ipadapter"] = ["4", 1]
    wf["5"]["inputs"]["image"] = ["2", 0]
    wf["5"]["inputs"]["weight"] = char1_weight

    current_model: list[Any] = ["5", 0]
    if len(characters) == 2:
        char2_image, char2_weight = characters[1]
        char2_load_id = _next_node_id(wf)
        char2_load = copy.deepcopy(wf["2"])
        char2_load["inputs"]["image"] = char2_image
        wf[char2_load_id] = char2_load

        char2_faceid_id = _next_node_id(wf)
        char2_faceid = copy.deepcopy(wf["5"])
        char2_faceid["inputs"]["model"] = current_model
        char2_faceid["inputs"]["ipadapter"] = ["4", 1]
        char2_faceid["inputs"]["image"] = [char2_load_id, 0]
        char2_faceid["inputs"]["weight"] = char2_weight
        wf[char2_faceid_id] = char2_faceid

        current_model = [char2_faceid_id, 0]

    return current_model, ["4", 1]


def _apply_stage1_location(
    wf: dict[str, Any],
    location: tuple[str, float] | None,
    *,
    model_ref: list[Any],
    faceid_adapter_ref: list[Any] | None,
) -> list[Any]:
    """Wire 0 or 1 location IPAdapterAdvanced branch and return the final model_ref."""
    if location is None:
        for node_id in ("3", "6", "7"):
            wf.pop(node_id, None)
        return model_ref

    loc_image, loc_weight = location
    wf["3"]["inputs"]["image"] = loc_image
    wf["6"]["inputs"]["model"] = model_ref
    if faceid_adapter_ref is not None:
        wf["6"]["inputs"]["ipadapter"] = faceid_adapter_ref
    else:
        # Remove dangling reference to node 4 when FaceID was bypassed.
        wf["6"]["inputs"].pop("ipadapter", None)

    wf["7"]["inputs"]["model"] = ["6", 0]
    wf["7"]["inputs"]["ipadapter"] = ["6", 1]
    wf["7"]["inputs"]["image"] = ["3", 0]
    wf["7"]["inputs"]["weight"] = loc_weight
    return ["7", 0]


def build_stage1_workflow(
    *,
    prompt: str,
    negative_prompt: str | None = None,
    seed: int | None = None,
    characters: Sequence[CharacterRef | Mapping[str, Any]] = (),
    location: LocationRef | Mapping[str, Any] | None = None,
    end_frame_prompt: str | None = None,
    end_frame_seed: int | None = None,
    width: int = 1024,
    height: int = 576,
    steps: int | None = None,
    cfg: float | None = None,
    filename_prefix: str = "stage1_keyframe",
    template: dict[str, Any] | None = None,
    workflows_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a parameterized Stage 1 ComfyUI workflow from ``stage1_keyframe.json``.

    Handles 0, 1, or 2 characters and optional location anchor cleanly by
    bypassing unused ``LoadImage`` / ``IPAdapter`` nodes so ComfyUI ``/prompt``
    receives a fully connected graph with no dangling inputs.
    """
    if end_frame_prompt is not None:
        if not end_frame_prompt.strip():
            raise ValueError("end_frame_prompt must not be empty when provided.")
        effective_prompt = end_frame_prompt
    else:
        if not prompt or not prompt.strip():
            raise ValueError("Stage 1 prompt must not be empty.")
        effective_prompt = prompt

    if len(characters) > _MAX_STAGE1_CHARACTERS:
        raise ValueError(
            f"Stage 1 supports at most {_MAX_STAGE1_CHARACTERS} characters, got {len(characters)}."
        )

    norm_chars = [
        _coerce_ref(c, default_weight=0.85, label=f"character[{idx}]")
        for idx, c in enumerate(characters)
    ]
    norm_loc = (
        _coerce_ref(location, default_weight=0.65, label="location")
        if location is not None
        else None
    )

    wf = (
        copy.deepcopy(template)
        if template is not None
        else load_workflow_template("stage1_keyframe.json", workflows_dir=workflows_dir)
    )

    model_ref, faceid_adapter_ref = _apply_stage1_characters(wf, norm_chars)
    final_model_ref = _apply_stage1_location(
        wf,
        norm_loc,
        model_ref=model_ref,
        faceid_adapter_ref=faceid_adapter_ref,
    )

    wf["8"]["inputs"]["text"] = effective_prompt
    if negative_prompt is not None:
        wf["9"]["inputs"]["text"] = negative_prompt

    wf["10"]["inputs"]["width"] = int(width)
    wf["10"]["inputs"]["height"] = int(height)

    wf["11"]["inputs"]["model"] = final_model_ref
    effective_seed = end_frame_seed if end_frame_seed is not None else seed
    if effective_seed is not None:
        wf["11"]["inputs"]["seed"] = int(effective_seed)
    if steps is not None:
        wf["11"]["inputs"]["steps"] = int(steps)
    if cfg is not None:
        wf["11"]["inputs"]["cfg"] = float(cfg)

    wf["13"]["inputs"]["filename_prefix"] = filename_prefix
    return wf


def compose_stage2_prompt(
    prompt: str,
    *,
    camera_preset: str = "static",
) -> str:
    """Combine shot motion prompt with the camera preset motion phrase."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Stage 2 prompt must not be empty.")
    if camera_preset not in CAMERA_PRESET_PROMPTS:
        valid = ", ".join(sorted(CAMERA_PRESET_PROMPTS))
        raise ValueError(
            f"Invalid camera_preset '{camera_preset}'; expected one of: {valid}."
        )
    camera_phrase = CAMERA_PRESET_PROMPTS[camera_preset]
    return f"{prompt.strip()}, {camera_phrase}, smooth natural animation"


def build_stage2_workflow(
    *,
    prompt: str,
    start_image: str,
    end_image: str | None = None,
    camera_preset: str = "static",
    negative_prompt: str | None = None,
    duration_sec: int = 3,
    width: int = 640,
    height: int = 360,
    seed: int | None = None,
    steps: int = 4,
    cfg: float = 1.0,
    shift: float = 5.0,
    filename_prefix: str = "stage2_wan22",
    template: dict[str, Any] | None = None,
    workflows_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a parameterized Stage 2 Wan 2.2 I2V or FLF2V ComfyUI workflow.

    Routes single-frame inputs (``end_image is None``) to ``stage2_wan22_i2v.json``
    and first+last-frame inputs (``end_image`` provided) to
    ``stage2_wan22_flf2v.json``.
    """
    if not isinstance(start_image, str) or not start_image.strip():
        raise ValueError("Stage 2 start_image must be a non-empty ComfyUI image path.")
    if end_image is not None and (not isinstance(end_image, str) or not end_image.strip()):
        raise ValueError("Stage 2 end_image must not be empty when provided.")
    if duration_sec not in STAGE2_DURATION_FRAMES:
        valid_durs = ", ".join(str(d) for d in sorted(STAGE2_DURATION_FRAMES))
        raise ValueError(
            f"Invalid duration_sec '{duration_sec}'; expected one of: {valid_durs}."
        )
    if int(width) < 16 or int(height) < 16:
        raise ValueError("Stage 2 width and height must be at least 16 pixels.")
    if int(steps) < 2:
        raise ValueError(
            "Stage 2 steps must be at least 2 for High/Low noise split sampling."
        )
    if float(cfg) <= 0.0:
        raise ValueError("Stage 2 cfg must be greater than 0.")
    if float(shift) <= 0.0:
        raise ValueError("Stage 2 shift must be greater than 0.")

    effective_prompt = compose_stage2_prompt(prompt, camera_preset=camera_preset)
    use_flf2v = end_image is not None
    template_name = "stage2_wan22_flf2v.json" if use_flf2v else "stage2_wan22_i2v.json"

    wf = (
        copy.deepcopy(template)
        if template is not None
        else load_workflow_template(template_name, workflows_dir=workflows_dir)
    )

    wf["5"]["inputs"]["shift"] = float(shift)
    wf["6"]["inputs"]["shift"] = float(shift)
    wf["8"]["inputs"]["text"] = effective_prompt
    wf["9"]["inputs"]["text"] = (
        negative_prompt if negative_prompt is not None else DEFAULT_STAGE2_NEGATIVE_PROMPT
    )
    wf["10"]["inputs"]["image"] = start_image.strip()
    if use_flf2v:
        assert end_image is not None
        wf["17"]["inputs"]["image"] = end_image.strip()

    wf["11"]["inputs"]["width"] = int(width)
    wf["11"]["inputs"]["height"] = int(height)
    wf["11"]["inputs"]["length"] = STAGE2_DURATION_FRAMES[int(duration_sec)]

    total_steps = int(steps)
    split_step = max(1, total_steps // 2)
    for node_id, start_step, end_step in (
        ("12", 0, split_step),
        ("13", split_step, total_steps),
    ):
        wf[node_id]["inputs"]["steps"] = total_steps
        wf[node_id]["inputs"]["cfg"] = float(cfg)
        wf[node_id]["inputs"]["start_at_step"] = start_step
        wf[node_id]["inputs"]["end_at_step"] = end_step
        if seed is not None:
            wf[node_id]["inputs"]["noise_seed"] = int(seed)

    wf["15"]["inputs"]["frame_rate"] = STAGE2_FPS
    wf["15"]["inputs"]["filename_prefix"] = filename_prefix
    return wf

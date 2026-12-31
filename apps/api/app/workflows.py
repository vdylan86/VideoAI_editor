"""ComfyUI workflow builders for Higgs_clone."""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_WORKFLOWS_DIR = Path(__file__).resolve().parents[3] / "workflows"
DEFAULT_STAGE1_NEGATIVE_PROMPT = "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime, oversaturated"
DEFAULT_STAGE2_NEGATIVE_PROMPT = "static freeze frame, blurry, distorted face, extra limbs, morphing, flickering, watermark, text, oversaturated, fast jitter"
STAGE2_FPS = 16
STAGE2_DURATION_FRAMES: dict[int, int] = {3: 49, 5: 81}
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
    image: str
    weight: float = 0.85


@dataclass(frozen=True)
class LocationRef:
    image: str
    weight: float = 0.65


def load_workflow_template(template_name: str, workflows_dir: Path | None = None) -> dict[str, Any]:
    template_path = (workflows_dir or DEFAULT_WORKFLOWS_DIR) / template_name
    if not template_path.is_file():
        raise FileNotFoundError(f"Workflow template not found: {template_path}")
    return json.loads(template_path.read_text(encoding="utf-8"))


def compose_stage1_prompt(shot_prompt: str, *, character_tokens: Sequence[str] = (), location_tokens: str | None = None) -> str:
    parts = [tok.strip() for tok in character_tokens if tok and tok.strip()]
    parts.extend(x.strip() for x in (shot_prompt, location_tokens) if x and x.strip())
    return ", ".join(parts)


def _coerce_ref(raw: CharacterRef | LocationRef | Mapping[str, Any], *, default_weight: float, label: str) -> tuple[str, float]:
    if isinstance(raw, (CharacterRef, LocationRef)):
        image, weight = raw.image, raw.weight
    elif isinstance(raw, Mapping):
        image, weight = raw.get("image") or raw.get("image_path") or "", raw.get("weight", default_weight)
    else:
        raise TypeError(f"{label} must be a Ref dataclass or mapping, got {type(raw).__name__}")
    if not isinstance(image, str) or not image.strip():
        raise ValueError(f"{label} image must be a non-empty ComfyUI image path/name.")
    if not (0.0 <= (w := float(weight)) <= 2.0):
        raise ValueError(f"{label} weight must be between 0.0 and 2.0, got {w}.")
    return image.strip(), w


def _apply_stage1_characters(wf: dict[str, Any], characters: list[tuple[str, float]]) -> tuple[list[Any], list[Any] | None]:
    if not characters:
        for nid in ("2", "4", "5"): wf.pop(nid, None)
        return ["1", 0], None
    wf["2"]["inputs"]["image"] = characters[0][0]
    wf["4"]["inputs"]["model"] = ["1", 0]
    wf["5"]["inputs"].update({"model": ["4", 0], "ipadapter": ["4", 1], "image": ["2", 0], "weight": characters[0][1]})
    current: list[Any] = ["5", 0]
    if len(characters) == 2:
        next_num = max((int(k) for k in wf if k.isdigit()), default=0) + 1
        load_id, face_id = str(next_num), str(next_num + 1)
        wf[load_id] = copy.deepcopy(wf["2"]); wf[load_id]["inputs"]["image"] = characters[1][0]
        wf[face_id] = copy.deepcopy(wf["5"])
        wf[face_id]["inputs"].update({"model": current, "ipadapter": ["4", 1], "image": [load_id, 0], "weight": characters[1][1]})
        current = [face_id, 0]
    return current, ["4", 1]


def _apply_stage1_location(wf: dict[str, Any], location: tuple[str, float] | None, *, model_ref: list[Any], faceid_ref: list[Any] | None) -> list[Any]:
    if location is None:
        for nid in ("3", "6", "7"): wf.pop(nid, None)
        return model_ref
    wf["3"]["inputs"]["image"] = location[0]
    wf["6"]["inputs"]["model"] = model_ref
    if faceid_ref is not None: wf["6"]["inputs"]["ipadapter"] = faceid_ref
    else: wf["6"]["inputs"].pop("ipadapter", None)
    wf["7"]["inputs"].update({"model": ["6", 0], "ipadapter": ["6", 1], "image": ["3", 0], "weight": location[1]})
    return ["7", 0]


def build_stage1_workflow(
    *, prompt: str, negative_prompt: str | None = None, seed: int | None = None,
    characters: Sequence[CharacterRef | Mapping[str, Any]] = (), location: LocationRef | Mapping[str, Any] | None = None,
    end_frame_prompt: str | None = None, end_frame_seed: int | None = None,
    width: int = 1024, height: int = 576, steps: int | None = None, cfg: float | None = None,
    filename_prefix: str = "stage1_keyframe", template: dict[str, Any] | None = None, workflows_dir: Path | None = None,
) -> dict[str, Any]:
    effective_prompt = end_frame_prompt if end_frame_prompt is not None else prompt
    if not effective_prompt or not effective_prompt.strip():
        raise ValueError("end_frame_prompt must not be empty when provided." if end_frame_prompt is not None else "Stage 1 prompt must not be empty.")
    if len(characters) > _MAX_STAGE1_CHARACTERS:
        raise ValueError(f"Stage 1 supports at most {_MAX_STAGE1_CHARACTERS} characters, got {len(characters)}.")

    norm_chars = [_coerce_ref(c, default_weight=0.85, label=f"character[{i}]") for i, c in enumerate(characters)]
    norm_loc = _coerce_ref(location, default_weight=0.65, label="location") if location is not None else None
    wf = copy.deepcopy(template) if template is not None else load_workflow_template("stage1_keyframe.json", workflows_dir=workflows_dir)
    model_ref, faceid_ref = _apply_stage1_characters(wf, norm_chars)
    final_model = _apply_stage1_location(wf, norm_loc, model_ref=model_ref, faceid_ref=faceid_ref)

    wf["8"]["inputs"]["text"] = effective_prompt
    if negative_prompt is not None: wf["9"]["inputs"]["text"] = negative_prompt
    wf["10"]["inputs"].update({"width": int(width), "height": int(height)})
    wf["11"]["inputs"]["model"] = final_model
    for k, v in (("seed", end_frame_seed if end_frame_seed is not None else seed), ("steps", steps), ("cfg", cfg)):
        if v is not None: wf["11"]["inputs"][k] = float(v) if k == "cfg" else int(v)
    wf["13"]["inputs"]["filename_prefix"] = filename_prefix
    return wf


def compose_stage2_prompt(prompt: str, *, camera_preset: str = "static") -> str:
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Stage 2 prompt must not be empty.")
    if camera_preset not in CAMERA_PRESET_PROMPTS:
        raise ValueError(f"Invalid camera_preset '{camera_preset}'; expected one of: {', '.join(sorted(CAMERA_PRESET_PROMPTS))}.")
    return f"{prompt.strip()}, {CAMERA_PRESET_PROMPTS[camera_preset]}, smooth natural animation"


def build_stage2_workflow(
    *, prompt: str, start_image: str, end_image: str | None = None, camera_preset: str = "static",
    negative_prompt: str | None = None, duration_sec: int = 3, width: int = 640, height: int = 360,
    seed: int | None = None, steps: int = 4, cfg: float = 1.0, shift: float = 5.0,
    filename_prefix: str = "stage2_wan22", template: dict[str, Any] | None = None, workflows_dir: Path | None = None,
) -> dict[str, Any]:
    if not isinstance(start_image, str) or not start_image.strip():
        raise ValueError("Stage 2 start_image must be a non-empty ComfyUI image path.")
    if end_image is not None and (not isinstance(end_image, str) or not end_image.strip()):
        raise ValueError("Stage 2 end_image must not be empty when provided.")
    if duration_sec not in STAGE2_DURATION_FRAMES:
        raise ValueError(f"Invalid duration_sec '{duration_sec}'; expected one of: {', '.join(str(d) for d in sorted(STAGE2_DURATION_FRAMES))}.")
    if int(width) < 16 or int(height) < 16 or int(steps) < 2 or float(cfg) <= 0.0 or float(shift) <= 0.0:
        raise ValueError("Stage 2 requires width/height >= 16, steps >= 2, and cfg/shift > 0.")

    effective_prompt = compose_stage2_prompt(prompt, camera_preset=camera_preset)
    use_flf2v = end_image is not None
    tpl_name = "stage2_wan22_flf2v.json" if use_flf2v else "stage2_wan22_i2v.json"
    wf = copy.deepcopy(template) if template is not None else load_workflow_template(tpl_name, workflows_dir=workflows_dir)

    wf["5"]["inputs"]["shift"] = wf["6"]["inputs"]["shift"] = float(shift)
    wf["8"]["inputs"]["text"] = effective_prompt
    wf["9"]["inputs"]["text"] = negative_prompt if negative_prompt is not None else DEFAULT_STAGE2_NEGATIVE_PROMPT
    wf["10"]["inputs"]["image"] = start_image.strip()
    if use_flf2v:
        wf["17"]["inputs"]["image"] = end_image.strip()  # type: ignore[union-attr]
    wf["11"]["inputs"].update({"width": int(width), "height": int(height), "length": STAGE2_DURATION_FRAMES[int(duration_sec)]})

    total_steps, split_step = int(steps), max(1, int(steps) // 2)
    for nid, s0, s1 in (("12", 0, split_step), ("13", split_step, total_steps)):
        wf[nid]["inputs"].update({"steps": total_steps, "cfg": float(cfg), "start_at_step": s0, "end_at_step": s1})
        if seed is not None: wf[nid]["inputs"]["noise_seed"] = int(seed)
    wf["15"]["inputs"].update({"frame_rate": STAGE2_FPS, "filename_prefix": filename_prefix})
    return wf

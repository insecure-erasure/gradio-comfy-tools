"""Video tool — chained Wan 2.1 (generate_video_multi.json) and Wan 2.2.

Wan 2.1 uses a single 4-segment chain. The frontend selects a nominal
duration (5/10/15/20 s), which maps to 1/2/3/4 fragments. Frames per
fragment, steps, crossfade length, prompts, the through-black boolean and
the single seed are injected by the backend.

Wan 2.2 keeps the original dual high/low workflow
(generate_video_wan22.json): frames, steps, prompt, negative, seed, LoRAs
and diffusion overrides are injected as before.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from comfy_client import ComfyClient
from config import Settings
from tools import _common
from tools._common import WorkflowError

WORKFLOW_DIR = "workflows"

VIDEO_MODEL_CONFIGS: dict[str, dict[str, Any]] = {
    "wan21": {
        "workflow_file": "generate_video_multi.json",
        "mode": "multi",
        "diffusion_model": "Wan2.1-I2V-14B-480P-StepDistill-CfgDistill-Lightx2v-nvfp4.safetensors",
        "sampler": "euler",
        "scheduler": "simple",
        "steps": 4,
        "cfg": 1.0,
        "model_sampling_shift": 3,
        "nag_scale": 11,
        "nag_alpha": 0.25,
        "nag_tau": 2.5,
        "vae_name": "wan_2.1_vae.safetensors",
        "clip_name": "umt5-xxl-encoder-Q6_K.gguf",
        "clip_type": "wan",
        "crossfade": 6,
    },
    "wan22": {
        "workflow_file": "generate_video_wan22.json",
        "high": {
            "diffusion_model": "Wan2.2-I2V-A14B-Moe-Distill-Lightx2v-high-nvfp4.safetensors",
            "sampler": "heun",
            "scheduler": "simple",
            "steps": 4,
            "cfg": 1.0,
            "start_at_step": 0,
            "end_at_step": 2,
            "add_noise": "enable",
            "return_with_leftover_noise": "enable",
            "model_sampling_shift": 5,
            "nag_scale": 11,
            "nag_alpha": 0.25,
            "nag_tau": 2.5,
        },
        "low": {
            "diffusion_model": "Wan2.2-I2V-A14B-Moe-Distill-Lightx2v-low-nvfp4.safetensors",
            "sampler": "euler",
            "scheduler": "simple",
            "steps": 4,
            "cfg": 1.0,
            "start_at_step": 2,
            "end_at_step": 10000,
            "add_noise": "disable",
            "return_with_leftover_noise": "disable",
            "model_sampling_shift": 5,
            "nag_scale": 11,
            "nag_alpha": 0.25,
            "nag_tau": 2.5,
        },
    },
}

MODEL_VERSIONS = list(VIDEO_MODEL_CONFIGS.keys())
DEFAULT_MODEL_VERSION = "wan21"

MIN_STEPS, MAX_STEPS = 4, 10
DEFAULT_FRAMES = 81
DEFAULT_CROSSFADE = 6
MIN_CROSSFADE, MAX_CROSSFADE = 1, 16
DEFAULT_CLIP_BLEND = False
DEFAULT_CLIP_BLEND_WEIGHT = 0.3

# Nominal duration -> number of chained fragments / prompt count.
DURATION_FRAGMENTS = {5: 1, 10: 2, 15: 3, 20: 4}
DURATION_INDEX = {5: 0, 10: 1, 15: 2, 20: 3}


class VideoError(ValueError):
    """User-facing parameter validation error."""


# --------------------------------------------------------------------------- #
# Workflow loading / node resolution
# --------------------------------------------------------------------------- #
def load_workflow(model_version: str) -> dict[str, dict]:
    cfg = VIDEO_MODEL_CONFIGS[model_version]
    return _common.load_workflow_json(Path(WORKFLOW_DIR) / cfg["workflow_file"])


def resolve_workflow(workflow: dict[str, dict], is_dual: bool) -> dict[str, dict]:
    """Resolve the Wan 2.2 common nodes + per-path nodes."""
    titles = [
        "Positive Prompt",
        "Negative Prompt",
        "Default Wan negative prompt",
        "Load Image (URL/Path)",
        "Load VAE",
        "CLIPLoader (GGUF)",
        "WanImageToVideo",
        "EasySeed",
        "Conditioning (Concat)",
        "Unsharpen mask",
        "Image Blend",
        "RTX Video Super Resolution",
        "Frame Interpolate",
        "Load Frame Interpolation Model",
        "Output MP4",
    ]
    resolved: dict[str, dict] = {}
    for t in titles:
        _, node = _common.resolve_node(workflow, t)
        resolved[t] = node

    if is_dual:
        for path_name in ("high", "low"):
            suffix = f" {path_name.upper()}"
            resolved[f"unet {path_name}"] = _common.resolve_node(workflow, f"Load Diffusion Model{suffix}")[1]
            resolved[f"lora {path_name}"] = _common.resolve_node(workflow, f"Power Lora Loader (rgthree){suffix}")[1]
            resolved[f"msampling {path_name}"] = _common.resolve_node(workflow, f"ModelSamplingSD3{suffix}")[1]
            resolved[f"nag {path_name}"] = _common.resolve_node(workflow, f"NAG {path_name.upper()}")[1]
            resolved[f"ksampler {path_name}"] = _common.resolve_node(workflow, f"KSampler {path_name.upper()}")[1]
    else:
        resolved["unet main"] = _common.resolve_node(workflow, "Load Diffusion Model")[1]
        resolved["lora main"] = _common.resolve_node(workflow, "Power Lora Loader (rgthree)")[1]
        resolved["msampling main"] = _common.resolve_node(workflow, "ModelSamplingSD3")[1]
        resolved["nag main"] = _common.resolve_node(workflow, "NAG HIGH")[1]
        resolved["ksampler main"] = _common.resolve_node(workflow, "KSampler")[1]
    return resolved


MULTI_COMMON_TITLES = {
    "p1": "P1",
    "p2": "P2",
    "p3": "P3",
    "p4": "P4",
    "negative": "Negative Prompt",
    "default_negative": "Default Wan negative prompt",
    "concat": "Conditioning (Concat)",
    "image": "Load Image (URL/Path)",
    "vae": "Load VAE",
    "clip": "CLIPLoader (GGUF)",
    "unet": "Load Diffusion Model",
    "lora": "Power Lora Loader (rgthree)",
    "nag": "NAG HIGH",
    "msampling": "ModelSamplingSD3",
    "sage": "SageAttention",
    "seed": "Seed",
    "clip_blend_index": "clip blend (0=off 1=on)",
    "clip_anchor_strength": "anchor clip strength",
    "clip_original_strength": "original clip strength",
    "duration_index": "duration index (0=5s 1=10s 2=15s 3=20s)",
    "seam": "seam mode (dip to black)",
    "black_pad": "black pad",
    "output": "Output MP4",
}


def resolve_multi_workflow(workflow: dict[str, dict]) -> dict[str, Any]:
    """Resolve the simplified Wan 2.1 chain by title and repeated class."""
    nodes: dict[str, Any] = {
        key: _common.resolve_node(workflow, title)[1]
        for key, title in MULTI_COMMON_TITLES.items()
    }
    nodes["i2v"] = [_common.resolve_node(workflow, f"S{i} / I2V")[1] for i in range(1, 5)]
    nodes["samplers"] = [_common.resolve_node(workflow, f"S{i} / sampler")[1] for i in range(1, 5)]
    nodes["anchors"] = [
        _common.resolve_node(workflow, "S1 anchor for S2")[1],
        _common.resolve_node(workflow, "S2 anchor for S3")[1],
        _common.resolve_node(workflow, "S3 anchor for S4")[1],
    ]
    nodes["tails"] = [
        _common.resolve_node(workflow, "S2 tail")[1],
        _common.resolve_node(workflow, "S3 tail")[1],
        _common.resolve_node(workflow, "S4 tail")[1],
    ]
    nodes["crossfades"] = [
        node for node in workflow.values() if node.get("class_type") == "CrossFadeImages"
    ]
    return nodes


# --------------------------------------------------------------------------- #
# Diffusion override / LoRAs
# --------------------------------------------------------------------------- #
def _parse_diffusion_config(model_version: str, diffusion: str) -> dict[str, str]:
    """Parse the ⚙️ advanced "Diffusion model (JSON)" override.

    Returns a {path_key: model_filename} map (``"main"`` for wan21,
    ``"high"/"low"`` for wan22). Empty string means "keep defaults".
    """
    diffusion = (diffusion or "").strip()
    if not diffusion:
        return {}
    try:
        parsed = json.loads(diffusion)
    except json.JSONDecodeError:
        parsed = diffusion  # treat as a plain filename
    if isinstance(parsed, str):
        if model_version == "wan22":
            raise VideoError('wan22 diffusion override must be JSON: {"high": ..., "low": ...}')
        return {"main": parsed.strip()}
    if not isinstance(parsed, dict):
        raise VideoError("diffusion must be a filename or a JSON object")
    out: dict[str, str] = {}
    if model_version == "wan22":
        for key in ("high", "low"):
            if parsed.get(key):
                out[key] = str(parsed[key]).strip()
    else:
        val = parsed.get("model") or parsed.get("main")
        if val:
            out["main"] = str(val).strip()
    for name in out.values():
        if not name or name.endswith((".json", ".yaml", ".yml")):
            raise VideoError(f"invalid diffusion model filename: {name!r}")
    return out


def _filter_loras_for_path(parsed_loras: list[Any], path: str) -> list[dict]:
    """Filter a parsed lora_config to those applicable to the given path."""
    out: list[dict] = []
    for item in parsed_loras:
        if isinstance(item, str):
            out.append({"model": item, "strength": 1.0, "paths": None})
        elif isinstance(item, dict):
            name = item.get("name", item.get("model", ""))
            strength = float(item.get("strength", 1.0))
            item_path = item.get("path")
            if item_path is None or item_path == path:
                out.append({"model": name, "strength": strength, "paths": item_path})
    return out


# --------------------------------------------------------------------------- #
# Parameter helpers
# --------------------------------------------------------------------------- #
def _as_int(value: Any, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise VideoError(f"{field} must be an integer, got {value!r}") from exc


def _as_float(value: Any, field: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise VideoError(f"{field} must be a number, got {value!r}") from exc


def _normalize_seam_mode(value: Any) -> bool:
    """Return True for through-black, False for a normal dissolve."""
    mode = str(value or "dissolve").strip().lower()
    if mode in {"black", "through_black", "through black", "dip_to_black", "dip to black", "true", "1"}:
        return True
    if mode in {"dissolve", "fade", "off", "false", "0", "none"}:
        return False
    raise VideoError(f"seam_mode must be 'dissolve' or 'black', got {value!r}")


def _normalize_prompts(prompt: str, prompts: Any, fragments: int) -> list[str]:
    """Return exactly four prompt strings (P1-P4) for the selected duration."""
    if prompts is None:
        raw = [prompt or ""]
    elif isinstance(prompts, (list, tuple)):
        raw = list(prompts)
    else:
        raise VideoError("prompts must be a list of strings")
    cleaned = [str(p).strip() for p in raw]
    if not cleaned:
        cleaned = [str(prompt or "").strip()]
    if len(cleaned) > 4:
        cleaned = cleaned[:4]
    if len(cleaned) < fragments:
        raise VideoError(
            f"duration {fragments} fragment(s) requires {fragments} prompt(s), "
            f"got {len(cleaned)}"
        )
    for i in range(fragments):
        if not cleaned[i]:
            raise VideoError(f"prompt for fragment {i + 1} must not be empty")
    cleaned.extend([""] * (4 - len(cleaned)))
    return cleaned


# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #
def _build_multi_workflow(
    workflow: dict[str, dict],
    cfg: dict[str, Any],
    *,
    image: str,
    prompt: str,
    prompts: Any,
    negative_prompt: str,
    frames: int,
    steps: int,
    seed: int,
    duration: int,
    crossfade: int,
    seam_mode: str,
    clip_blend: bool,
    clip_blend_weight: float,
    lora_config: str,
    diffusion: str,
) -> tuple[dict[str, dict], dict[str, Any]]:
    image = str(image or "")
    if not image.strip():
        raise VideoError("image must not be empty")
    duration = _as_int(duration, "duration")
    if duration not in DURATION_FRAGMENTS:
        raise VideoError(f"duration must be one of {sorted(DURATION_FRAGMENTS)}, got {duration}")
    fragments = DURATION_FRAGMENTS[duration]
    prompt_list = _normalize_prompts(prompt, prompts, fragments)

    resolved_steps = _as_int(steps, "steps") if steps else int(cfg.get("steps", 4))
    if not (MIN_STEPS <= resolved_steps <= MAX_STEPS):
        raise VideoError(f"steps must be in [{MIN_STEPS}, {MAX_STEPS}], got {resolved_steps}")

    resolved_frames = _common.snap_frames(_as_int(frames, "frames"))
    resolved_crossfade = _as_int(crossfade, "crossfade")
    if not (MIN_CROSSFADE <= resolved_crossfade <= MAX_CROSSFADE):
        raise VideoError(
            f"crossfade must be in [{MIN_CROSSFADE}, {MAX_CROSSFADE}], got {resolved_crossfade}"
        )
    if resolved_crossfade >= resolved_frames:
        raise VideoError("crossfade must be smaller than frames")

    seam_black = _normalize_seam_mode(seam_mode)
    resolved_clip_blend = bool(clip_blend)
    resolved_clip_weight = _as_float(clip_blend_weight, "clip_blend_weight")
    if not (0.0 <= resolved_clip_weight <= 1.0):
        raise VideoError(
            f"clip_blend_weight must be in [0, 1], got {resolved_clip_weight}"
        )
    seed_arg = _common.resolve_seed(seed, max_value=_common.EASY_SEED_MAX)
    loras = _common.parse_lora_config(lora_config)
    diffusion_override = _parse_diffusion_config("wan21", diffusion)

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_multi_workflow(wf)

    # Prompts P1-P4 (unused slots stay empty).
    for index, key in enumerate(("p1", "p2", "p3", "p4")):
        nodes[key]["inputs"]["text"] = prompt_list[index]

    # Extra negative prompt (concatenated with the workflow default).
    nodes["negative"]["inputs"]["text"] = str(negative_prompt or "").strip()

    # Source image.
    _common.configure_image_node(nodes["image"]["inputs"], image)

    # VAE / CLIP (workflow values are explicit in the config).
    nodes["vae"]["inputs"]["vae_name"] = cfg["vae_name"]
    nodes["clip"]["inputs"]["clip_name"] = cfg["clip_name"]
    nodes["clip"]["inputs"]["type"] = cfg["clip_type"]

    # Duration index selects the final output (S1/S2/S3/S4) lazily.
    nodes["duration_index"]["inputs"]["value"] = DURATION_INDEX[duration]

    # One seed shared by every KSampler.
    nodes["seed"]["inputs"]["seed"] = seed_arg

    # Frames and steps are applied to every segment.
    for i2v in nodes["i2v"]:
        i2v["inputs"]["length"] = resolved_frames
    for sampler in nodes["samplers"]:
        sampler["inputs"]["steps"] = resolved_steps
        sampler["inputs"]["sampler_name"] = cfg["sampler"]
        sampler["inputs"]["scheduler"] = cfg["scheduler"]
        sampler["inputs"]["cfg"] = cfg["cfg"]

    # Anchor = last frame; tail = whole segment. The crossfade overlaps the
    # last `crossfade` frames of the accumulated video with the new tail.
    for anchor in nodes["anchors"]:
        anchor["inputs"]["batch_index"] = resolved_frames - 1
        anchor["inputs"]["length"] = 1
    for tail in nodes["tails"]:
        tail["inputs"]["batch_index"] = 0
        tail["inputs"]["length"] = resolved_frames

    # Crossfade length, including the black pad used by through-black mode.
    for crossfade_node in nodes["crossfades"]:
        crossfade_node["inputs"]["transition_start_index"] = -resolved_crossfade
        crossfade_node["inputs"]["transitioning_frames"] = resolved_crossfade
    nodes["black_pad"]["inputs"]["batch_size"] = resolved_crossfade

    # Through-black boolean.
    nodes["seam"]["inputs"]["value"] = seam_black

    # Optional CLIP-vision embedding blend. Off uses the original image for
    # every segment; on blends the previous segment's last frame with the
    # original image for S2-S4. The weight is the original-image influence.
    nodes["clip_blend_index"]["inputs"]["value"] = 1 if resolved_clip_blend else 0
    nodes["clip_anchor_strength"]["inputs"]["value"] = 1.0 - resolved_clip_weight
    nodes["clip_original_strength"]["inputs"]["value"] = resolved_clip_weight

    # Diffusion model + LoRAs + sampling/NAG defaults.
    unet_name = cfg["diffusion_model"]
    if "main" in diffusion_override:
        unet_name = diffusion_override["main"]
    nodes["unet"]["inputs"]["unet_name"] = unet_name
    _common.apply_loras(nodes["lora"]["inputs"], _filter_loras_for_path(loras, "main"))
    nodes["msampling"]["inputs"]["shift"] = cfg["model_sampling_shift"]
    nodes["nag"]["inputs"]["nag_scale"] = cfg["nag_scale"]
    nodes["nag"]["inputs"]["nag_alpha"] = cfg["nag_alpha"]
    nodes["nag"]["inputs"]["nag_tau"] = cfg["nag_tau"]

    meta = {
        "model_version": "wan21",
        "mode": "multi",
        "duration": duration,
        "duration_index": DURATION_INDEX[duration],
        "fragments": fragments,
        "frames": resolved_frames,
        "steps": resolved_steps,
        "crossfade": resolved_crossfade,
        "seam_mode": "black" if seam_black else "dissolve",
        "clip_blend": resolved_clip_blend,
        "clip_blend_weight": resolved_clip_weight,
        "prompts": prompt_list[:fragments],
        "seed": seed_arg,
        "image": image,
    }
    return wf, meta


def build_workflow(
    workflow: dict[str, dict],
    model_version: str,
    *,
    image: str,
    prompt: str = "",
    prompts: Any = None,
    negative_prompt: str = "",
    frames: int = DEFAULT_FRAMES,
    steps: int = 0,
    seed: int = -1,
    duration: int = 5,
    crossfade: int = DEFAULT_CROSSFADE,
    seam_mode: str = "dissolve",
    clip_blend: bool = DEFAULT_CLIP_BLEND,
    clip_blend_weight: float = DEFAULT_CLIP_BLEND_WEIGHT,
    lora_config: str = "[]",
    diffusion: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into a copy of the workflow. Returns (workflow, meta)."""
    if model_version not in VIDEO_MODEL_CONFIGS:
        raise VideoError(f"Unknown model version {model_version!r}; options: {MODEL_VERSIONS}")
    cfg = VIDEO_MODEL_CONFIGS[model_version]

    if cfg.get("mode") == "multi":
        return _build_multi_workflow(
            workflow,
            cfg,
            image=image,
            prompt=prompt,
            prompts=prompts,
            negative_prompt=negative_prompt,
            frames=frames,
            steps=steps,
            seed=seed,
            duration=duration,
            crossfade=crossfade,
            seam_mode=seam_mode,
            clip_blend=clip_blend,
            clip_blend_weight=clip_blend_weight,
            lora_config=lora_config,
            diffusion=diffusion,
        )

    # ── Wan 2.2 dual high/low path (unchanged) ────────────────────────────
    is_dual = "high" in cfg
    if not image.strip():
        raise VideoError("image must not be empty")
    prompt = prompt.strip()
    if not prompt:
        raise VideoError("prompt must not be empty")
    resolved_steps = int(steps) if steps else int(cfg.get("steps", 4))
    if not (MIN_STEPS <= resolved_steps <= MAX_STEPS):
        raise VideoError(f"steps must be in [{MIN_STEPS}, {MAX_STEPS}], got {resolved_steps}")
    if is_dual and resolved_steps % 2 != 0:
        resolved_steps += 1  # wan22: odd -> even (rounded up)
    resolved_frames = _common.snap_frames(frames)
    seed_arg = _common.resolve_seed(seed, max_value=_common.EASY_SEED_MAX)
    loras = _common.parse_lora_config(lora_config)
    diffusion_override = _parse_diffusion_config(model_version, diffusion)

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_workflow(wf, is_dual)

    # Positive / negative prompt
    nodes["Positive Prompt"]["inputs"]["text"] = prompt
    if negative_prompt.strip():
        nodes["Negative Prompt"]["inputs"]["text"] = negative_prompt.strip()

    # Image source
    _common.configure_image_node(nodes["Load Image (URL/Path)"]["inputs"], image)

    # VAE / CLIP (always injected from defaults)
    nodes["Load VAE"]["inputs"]["vae_name"] = "wan_2.1_vae.safetensors"
    nodes["CLIPLoader (GGUF)"]["inputs"]["clip_name"] = "umt5-xxl-encoder-Q5_K_M.gguf"
    nodes["CLIPLoader (GGUF)"]["inputs"]["type"] = "wan"

    # Frames / seed
    nodes["WanImageToVideo"]["inputs"]["length"] = resolved_frames
    nodes["EasySeed"]["inputs"]["seed"] = seed_arg

    # Per-path values
    if is_dual:
        for path_name in ("high", "low"):
            pc = cfg[path_name]
            k = nodes[f"ksampler {path_name}"]
            k["inputs"]["sampler_name"] = pc["sampler"]
            k["inputs"]["scheduler"] = pc["scheduler"]
            k["inputs"]["cfg"] = pc["cfg"]
            k["inputs"]["steps"] = resolved_steps
            half = resolved_steps // 2
            k["inputs"]["start_at_step"] = 0 if path_name == "high" else half
            k["inputs"]["end_at_step"] = half if path_name == "high" else 10000
            k["inputs"]["add_noise"] = pc["add_noise"]
            k["inputs"]["return_with_leftover_noise"] = pc["return_with_leftover_noise"]
            nodes[f"unet {path_name}"]["inputs"]["unet_name"] = pc["diffusion_model"]
            nodes[f"msampling {path_name}"]["inputs"]["shift"] = pc["model_sampling_shift"]
            nodes[f"nag {path_name}"]["inputs"]["nag_scale"] = pc["nag_scale"]
            nodes[f"nag {path_name}"]["inputs"]["nag_alpha"] = pc["nag_alpha"]
            nodes[f"nag {path_name}"]["inputs"]["nag_tau"] = pc["nag_tau"]
            _common.apply_loras(nodes[f"lora {path_name}"]["inputs"], _filter_loras_for_path(loras, path_name))
        for path_name, model_name in diffusion_override.items():
            nodes[f"unet {path_name}"]["inputs"]["unet_name"] = model_name
    else:
        pc = cfg
        k = nodes["ksampler main"]
        k["inputs"]["sampler_name"] = pc["sampler"]
        k["inputs"]["scheduler"] = pc["scheduler"]
        k["inputs"]["cfg"] = pc["cfg"]
        k["inputs"]["steps"] = resolved_steps
        nodes["unet main"]["inputs"]["unet_name"] = pc["diffusion_model"]
        nodes["msampling main"]["inputs"]["shift"] = pc["model_sampling_shift"]
        nodes["nag main"]["inputs"]["nag_scale"] = pc["nag_scale"]
        nodes["nag main"]["inputs"]["nag_alpha"] = pc["nag_alpha"]
        nodes["nag main"]["inputs"]["nag_tau"] = pc["nag_tau"]
        _common.apply_loras(nodes["lora main"]["inputs"], _filter_loras_for_path(loras, "main"))
        for path_name, model_name in diffusion_override.items():
            nodes[f"unet {path_name}"]["inputs"]["unet_name"] = model_name

    meta = {
        "model_version": model_version,
        "frames": resolved_frames,
        "steps": resolved_steps,
        "seed": seed_arg,
        "image": image,
    }
    return wf, meta


def generate_video(
    settings: Settings,
    *,
    image: str,
    model_version: str = DEFAULT_MODEL_VERSION,
    prompt: str = "",
    prompts: Any = None,
    negative_prompt: str = "",
    frames: int = DEFAULT_FRAMES,
    steps: int = 0,
    seed: int = -1,
    duration: int = 5,
    crossfade: int = DEFAULT_CROSSFADE,
    seam_mode: str = "dissolve",
    clip_blend: bool = DEFAULT_CLIP_BLEND,
    clip_blend_weight: float = DEFAULT_CLIP_BLEND_WEIGHT,
    lora_config: str = "[]",
    diffusion: str = "",
    timeout: float | None = None,
) -> str:
    """Run the Video workflow and return the output MP4 URL.

    Wan 2.1 chained jobs get a longer default timeout because up to four
    segments run sequentially. Even if this polling outlives the client's
    patience, the result URL is recorded by the job's WS listener on
    completion (see server._record_job_output).
    """
    workflow = load_workflow(model_version)
    wf, meta = build_workflow(
        workflow,
        model_version,
        image=image,
        prompt=prompt,
        prompts=prompts,
        negative_prompt=negative_prompt,
        frames=frames,
        steps=steps,
        seed=seed,
        duration=duration,
        crossfade=crossfade,
        seam_mode=seam_mode,
        clip_blend=clip_blend,
        clip_blend_weight=clip_blend_weight,
        lora_config=lora_config,
        diffusion=diffusion,
    )
    if timeout is None:
        timeout = 3600.0 if VIDEO_MODEL_CONFIGS[model_version].get("mode") == "multi" else 1800.0
    with ComfyClient(settings=settings) as client:
        prompt_id = client.queue_prompt(wf, extra_data={"preview_method": "auto"})
        outputs = client.wait_for_output(prompt_id, timeout=timeout)
    video = _common.find_output_video(outputs)
    return client.result_url(video["filename"], video.get("type", "output"))

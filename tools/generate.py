"""Generate tool — smart_generate_image.json (+ the variability variants).

Injects the model family config (model / CLIP / VAE / cfg / steps / sampler /
scheduler), the prompt, the resolution (megapixel + aspect ratio via
Flux Resolution Calc), steps, seed and LoRAs into the workflow, then submits
it via ComfyClient and returns the output image URL.

``build_variability_workflow`` is the "Increase randomness" variant:
Z-Image Turbo and Krea 2 share ``dit_var.json`` (KSamplerAdvanced split
schedule); FLUX.2 uses ``flux2_var.json`` (Flux2Scheduler + SplitSigmas +
two SamplerCustomAdvanced stages). Only the injection map changes (model
stack, prompt/resolution/steps/seed/LoRAs/initial conditioning and the
first-step threshold), never the technique.

``qwen_image_21.json`` serves BOTH modes for the Qwen Image 2.1 family: the
"Increase randomness" knob is a workflow input rather than a different file,
so ``qwen21`` is dispatched to ``build_qwen21_workflow`` whether or not
variability is on. That graph also carries the family's two checkpoints: a
``Custom Combo`` drives two ``ImpactSwitch`` nodes -- one for the model, one
for the sigma source -- because each checkpoint needs its own schedule. Both
are lazy (Impact Pack ``check_lazy_status``), so only the selected checkpoint
is evaluated: the inactive UNET + LoRA branch is never loaded (ComfyUI still
validates both files). The sigma schedule pins the step count (8 normally, 9
with variability), so the user ``steps`` value is ignored for this family.

``moss_t2i.json`` is the MOSS-Image family graph and carries its own
text-encoder selector: a ``Custom Combo`` (Qwen 3.5 9B / 4B) feeds a
``TwoWaySwitch`` that picks the matching ``CLIPLoader`` -- the 4B branch goes
through ``MOSSSmallerEncoderAdapter``. The same graph holds both modes: as
with qwen21, ``Increase randomness`` wraps five switches (split step 0/1, the
stage-2 latent and noise, and the derived step count) and the toggle is a node
input, so ``build_moss_workflow`` writes the chosen checkpoint and encoder
plus the mode into that one file.

``FAMILY_CONFIGS`` is the single source of truth for the family data.
``MODEL_CONFIGS`` and ``VARIABILITY_CONFIGS`` are derived views kept for
compatibility. ``vae_scale_factor`` is 16 for every family here so the
resolution aligns with each model's native grid (Krea 2 and FLUX.2 official
inference align to 16; the reference used 8 for Krea 2 and 64 for FLUX.2).
"""

from __future__ import annotations

import json
import math
import random
from typing import Any

from comfy_client import ComfyClient
from config import Settings
from tools import _common
from tools._common import WorkflowError

WORKFLOW_FILE = "workflows/smart_generate_image.json"
QWEN21_WORKFLOW_FILE = "workflows/qwen_image_21.json"
MOSS_WORKFLOW_FILE = "workflows/moss_t2i.json"
VARIABILITY_FAMILY = "zimage"  # default family for variability mode
# A family groups the checkpoints that share a text encoder, VAE, clip type
# and sampling technique; ``base_models`` lists the files that belong to it.
# The Qwen Image 2.1 family carries two of them and the graph's ``Custom
# Combo`` selects between their model/sigma branches. MOSS-Image carries
# several checkpoints too, plus a selectable text encoder (``text_encoders``).
QWEN21_FAMILY = "qwen21"
MOSS_FAMILY = "moss"

# Single source of truth for the Generate families. ``base_models`` lists the
# checkpoints that belong to the family (display name -> file, plus the
# workflow selector when the graph has one); ``standard`` feeds the
# single-stage workflow; ``variability`` feeds the two-stage "Increase
# randomness" workflow (Z-Image/Krea 2 share dit_var.json; FLUX.2 uses
# flux2_var.json; Qwen Image 2.1 reuses its own file). MODEL_CONFIGS /
# VARIABILITY_CONFIGS / VARIABILITY_WORKFLOW_FILES / FAMILY_BASE_MODELS are
# derived views kept for compatibility.
FAMILY_CONFIGS: dict[str, dict[str, Any]] = {
    "zimage": {
        "base_models": {
            "Z-Image Turbo": {"file": "z_image_turbo_int8_convrot.safetensors"},
        },
        "default_base_model": "Z-Image Turbo",
        "text_encoder": "qwen3_4b_int8_convrot_fp16emixed.safetensors",
        "vae": "Z-Image_half_natural_vae.safetensors",
        "clip_type": "lumina2",
        "standard": {
            "vae_scale_factor": 16,
            "cfg": 1.0,
            "steps": 9,
            "sampler": "euler",
            "scheduler": "simple",
            "sigma_selector_index": 1,
            "fixed_steps": False,
        },
        "variability": {
            "workflow": "workflows/dit_var.json",
            "steps": 10,
            "timestep_threshold": 0.105,
            "divisible_by": 16,
        },
    },
    "krea2": {
        "base_models": {
            "Krea 2": {"file": "krea2_turbo_mixed_nvfp4.safetensors"},
            "Krea 2 W4A8": {"file": "Krea-2-Turbo-w4a8.safetensors"},
        },
        "default_base_model": "Krea 2",
        "text_encoder": "qwen3_vl_4b_mxfp8.safetensors",
        "vae": "qwen_image_vae.safetensors",
        "clip_type": "krea2",
        "standard": {
            "vae_scale_factor": 16,
            "cfg": 1.0,
            "steps": 8,
            "sampler": "euler",
            "scheduler": "simple",
            "sigma_selector_index": 1,
            "fixed_steps": False,
        },
        "variability": {
            "workflow": "workflows/dit_var.json",
            "steps": 9,
            "timestep_threshold": 0.112,
            "divisible_by": 16,
        },
    },
    "flux2": {
        "base_models": {
            "FLUX.2 Klein": {"file": "flux-2-klein-9b-nvfp4.safetensors"},
            "FLUX.2 Klein W4A8": {"file": "Flux2-Klein-9B-w4a8.safetensors"},
        },
        "default_base_model": "FLUX.2 Klein",
        "text_encoder": "qwen3_8b_nvfp4.safetensors",
        "vae": "flux2-vae-small-bf16.safetensors",
        "clip_type": "flux2",
        "standard": {
            "vae_scale_factor": 16,
            "cfg": 1.0,
            "steps": 6,
            "sampler": "euler",
            "scheduler": "",
            "sigma_selector_index": 2,
            "fixed_steps": False,
        },
        "variability": {
            "workflow": "workflows/flux2_var.json",
            "steps": 7,
            "timestep_threshold": 0.13,
            "divisible_by": 16,
        },
    },
    # Qwen Image 2.1: two checkpoints, one graph. Each base model names the
    # ``Custom Combo`` option that switches BOTH the UNET and the sigma source
    # (the turbo branch's fixed ManualSigmas vs the Omni computed sigmas).
    "qwen21": {
        "base_models": {
            "Qwen Image 2.1": {
                "file": "qwen_image_2.1_turbo_int8_convrot.safetensors",
                "combo_index": 0,
                "combo_choice": "Qwen Image 2.1",
            },
            "Uncensored Omni": {
                "file": "qwen-image-2.1-step90000-INT8-ConvRot.safetensors",
                "combo_index": 1,
                "combo_choice": "Uncensored Omni",
            },
        },
        "default_base_model": "Qwen Image 2.1",
        "text_encoder": "qwen3_vl_8b_nvfp4.safetensors",
        "vae": "texture_fix_vae_for_qwen_image_2.1_bf16.safetensors",
        "clip_type": "qwen_image",
        "standard": {
            "vae_scale_factor": 16,
            "cfg": 1.0,
            "steps": 8,
            "sampler": "euler",
            "scheduler": "",
            "sigma_selector_index": 1,
            "fixed_steps": True,
        },
        "variability": {
            "workflow": QWEN21_WORKFLOW_FILE,
            "steps": 9,
            "timestep_threshold": 0.11,
            "divisible_by": 16,
        },
    },
    # MOSS-Image: several checkpoints share the same architecture, VAE and
    # text encoders. The graph exposes a Custom Combo that switches between
    # the full Qwen 3.5 9B encoder and the 4B encoder + adapter; the default
    # (4B) mirrors the saved workflow. The same graph carries the two-stage
    # "Increase randomness" path (the toggle is a node input, like qwen21).
    "moss": {
        "base_models": {
            "MOSS Image SFT": {"file": "moss_image_sft_int8_convrot.safetensors"},
            "Dirty Moss V3": {"file": "Dirty-MossV3-INT8-convrot.safetensors"},
            "Jib Mix MOSS V3": {"file": "Jib_Mix_Moss_V3_B_00001_INT8_convrot.safetensors"},
            "Kromoss": {"file": "kromoss_int8_convrot_mixed.safetensors"},
        },
        "default_base_model": "MOSS Image SFT",
        "text_encoder": "qwen35_4b_int8_convrot.safetensors",
        "text_encoders": {
            "Qwen 3.5 9B": {
                "file": "qwen35_9b_nvfp4_mxfp8.safetensors",
                "combo_index": 0,
                "combo_choice": "Qwen 3.5 9B",
            },
            "Qwen 3.5 4B": {
                "file": "qwen35_4b_int8_convrot.safetensors",
                "combo_index": 1,
                "combo_choice": "Qwen 3.5 4B",
            },
        },
        "default_text_encoder": "Qwen 3.5 4B",
        "vae": "flux2-vae-small-bf16.safetensors",
        "clip_type": "moss_image",
        "standard": {
            "vae_scale_factor": 16,
            "cfg": 1.0,
            "steps": 8,
            "sampler": "euler",
            "scheduler": "simple",
            "sigma_selector_index": 1,
            "fixed_steps": False,
        },
        # "Increase randomness" lives in the SAME graph as the standard mode
        # (the toggle is a node input, mirroring qwen21): stage 1 runs the
        # first step with the initial conditioning, stage 2 the rest, and the
        # graph derives the total as ``Base steps`` + 1 (its mathInt node).
        # ``steps`` here is therefore the TOTAL budget of the mode; the node
        # receives ``steps - 1``.
        "variability": {
            "workflow": MOSS_WORKFLOW_FILE,
            "steps": 9,
            "timestep_threshold": 0.11,
            "divisible_by": 16,
        },
    },
}

# Derived views with the same shapes/keys as the previous hand-written dicts.
MODEL_CONFIGS: dict[str, dict[str, Any]] = {
    family: {
        # The default base model is the family's "model" for the builders and
        # the UI label fallback; ``base_models`` holds the whole set.
        "model": cfg["base_models"][cfg["default_base_model"]]["file"],
        "text_encoder": cfg["text_encoder"],
        "vae": cfg["vae"],
        "vae_scale_factor": cfg["standard"]["vae_scale_factor"],
        "cfg": cfg["standard"]["cfg"],
        "steps": cfg["standard"]["steps"],
        "sampler": cfg["standard"]["sampler"],
        "scheduler": cfg["standard"]["scheduler"],
        "clip_type": cfg["clip_type"],
        "sigma_selector_index": cfg["standard"]["sigma_selector_index"],
        # True for the families whose step count is pinned by the workflow's
        # sigma schedule (Qwen Image 2.1): the UI locks its stepper and the
        # builder ignores the requested value.
        "fixed_steps": cfg["standard"]["fixed_steps"],
    }
    for family, cfg in FAMILY_CONFIGS.items()
}

VARIABILITY_CONFIGS: dict[str, dict[str, Any]] = {
    family: {
        "steps": cfg["variability"]["steps"],
        "timestep_threshold": cfg["variability"]["timestep_threshold"],
        "divisible_by": cfg["variability"]["divisible_by"],
    }
    for family, cfg in FAMILY_CONFIGS.items()
    if "variability" in cfg
}

VARIABILITY_WORKFLOW_FILES: dict[str, str] = {
    family: cfg["variability"]["workflow"]
    for family, cfg in FAMILY_CONFIGS.items()
    if "variability" in cfg
}

# Base models per family (names as shown in the UI), and the default one.
FAMILY_BASE_MODELS: dict[str, list[str]] = {
    family: list(cfg["base_models"]) for family, cfg in FAMILY_CONFIGS.items()
}
DEFAULT_BASE_MODELS: dict[str, str] = {
    family: cfg["default_base_model"] for family, cfg in FAMILY_CONFIGS.items()
}

# Text encoders per family (names as shown in the advanced modal; empty for
# the families whose graph hardcodes a single encoder), and the default one.
FAMILY_TEXT_ENCODERS: dict[str, list[str]] = {
    family: list(cfg.get("text_encoders", {})) for family, cfg in FAMILY_CONFIGS.items()
}
DEFAULT_TEXT_ENCODERS: dict[str, str] = {
    family: cfg.get("default_text_encoder", "") for family, cfg in FAMILY_CONFIGS.items()
}

FAMILY_OPTIONS = list(FAMILY_CONFIGS.keys())
VARIABILITY_FAMILIES = list(VARIABILITY_CONFIGS.keys())

DEFAULT_FAMILY = "zimage"
DEFAULT_ASPECT_RATIO = "2:3"
DEFAULT_MEGAPIXEL = 1.0
# Standard-mode bounds. The ceiling covers undistilled checkpoints: FLUX.2
# [klein] Base is not step-distilled and BFL recommends ~50 steps for it.
MIN_STEPS, MAX_STEPS = 1, 50
# MOSS-Image is the only family whose CFG is user-selectable. 1.0 is the
# workflow default (step-distilled checkpoints expect no guidance); the
# bounds mirror the face-swap tool, whose FLUX.2 guider uses the same range.
MIN_CFG, MAX_CFG = 0.0, 8.0
# Generate seeds go to RandomNoise or KSampler/KsamplerAdvanced, which accept
# the full uint64 range. FLUX.2 uses this explicitly; the other Generate
# builders use the same default.
RANDOM_NOISE_SEED_MAX = _common.UINT64_SEED_MAX
# The two-stage graph splits one schedule: stage 1 runs step 0 and stage 2
# runs 1..N, so N must be at least 2 for stage 2 to execute at all.
MIN_VARIABILITY_STEPS = 2


class GenerateError(ValueError):
    """User-facing parameter validation error."""


def load_workflow() -> dict[str, dict]:
    return _common.load_workflow_json(WORKFLOW_FILE)


def load_qwen21_workflow() -> dict[str, dict]:
    """Load the Qwen Image 2.1 / Chatrlabs Omni text-to-image graph."""
    return _common.load_workflow_json(QWEN21_WORKFLOW_FILE)


def load_moss_workflow() -> dict[str, dict]:
    """Load the MOSS-Image text-to-image graph (with its TE selector)."""
    return _common.load_workflow_json(MOSS_WORKFLOW_FILE)


def resolve_base_model(family: str, base_model: str = "") -> tuple[str, dict[str, Any]]:
    """Pick one of ``family``'s base models by name (or by file name).

    ``""`` means the family default. Raises GenerateError when the requested
    checkpoint does not belong to the family, which is what stops a model from
    being injected into a workflow that cannot run it.
    """
    try:
        cfg = FAMILY_CONFIGS[family]
    except KeyError:
        raise GenerateError(f"Unknown family {family!r}; options: {FAMILY_OPTIONS}") from None
    models = cfg["base_models"]
    if not base_model:
        name = cfg["default_base_model"]
        return name, models[name]
    if base_model in models:
        return base_model, models[base_model]
    # Accept the model FILE too (the advanced modal sends filenames).
    for name, entry in models.items():
        if entry["file"] == base_model:
            return name, entry
    raise GenerateError(
        f"Base model {base_model!r} does not belong to family {family!r}; "
        f"options: {list(models)}"
    )


def resolve_text_encoder(family: str, text_encoder: str = "") -> tuple[str, dict[str, Any]]:
    """Pick one of ``family``'s text encoders by name (or by file name).

    ``""`` means the family default. Families that hardcode a single encoder
    have no ``text_encoders`` map and only accept ``""``. Raises
    GenerateError when the requested encoder does not belong to the family.
    """
    try:
        cfg = FAMILY_CONFIGS[family]
    except KeyError:
        raise GenerateError(f"Unknown family {family!r}; options: {FAMILY_OPTIONS}") from None
    encoders = cfg.get("text_encoders") or {}
    if not text_encoder:
        default = cfg.get("default_text_encoder", "")
        if not default:
            return "", {"file": cfg["text_encoder"]}
        return default, encoders[default]
    if text_encoder in encoders:
        return text_encoder, encoders[text_encoder]
    # Accept the encoder FILE too (the API may carry a filename).
    for name, entry in encoders.items():
        if entry["file"] == text_encoder:
            return name, entry
    raise GenerateError(
        f"Text encoder {text_encoder!r} does not belong to family {family!r}; "
        f"options: {list(encoders)}"
    )


def family_model_files(family: str) -> list[str]:
    """The exact model files that belong to ``family`` (config order)."""
    try:
        models = FAMILY_CONFIGS[family]["base_models"]
    except KeyError:
        raise GenerateError(f"Unknown family {family!r}; options: {FAMILY_OPTIONS}") from None
    return [entry["file"] for entry in models.values()]


def installed_family_models(family: str, available: list[str]) -> dict[str, Any]:
    """Split the family's checkpoints by whether the server actually has them.

    Membership is an EXACT filename match against
    ``FAMILY_CONFIGS[family]["base_models"]`` — no pattern/prefix guessing, so
    a file never lands in a family just because its name looks similar.
    """
    try:
        cfg = FAMILY_CONFIGS[family]
    except KeyError:
        raise GenerateError(f"Unknown family {family!r}; options: {FAMILY_OPTIONS}") from None
    declared = family_model_files(family)
    have = set(available)
    return {
        "models": [f for f in declared if f in have],
        "default": cfg["base_models"][cfg["default_base_model"]]["file"],
        "missing": [f for f in declared if f not in have],
    }


def load_variability_workflow(family: str = VARIABILITY_FAMILY) -> dict[str, dict]:
    """Load the high-variability workflow for ``family``."""
    try:
        path = VARIABILITY_WORKFLOW_FILES[family]
    except KeyError:
        raise GenerateError(
            f"No variability workflow for {family!r}; options: {VARIABILITY_FAMILIES}"
        ) from None
    return _common.load_workflow_json(path)


def _resolve_nodes(workflow: dict[str, dict], titles: list[str]) -> dict[str, dict]:
    """Resolve each title to its node (raises on missing/ambiguous titles)."""
    return {t: _common.resolve_node(workflow, t)[1] for t in titles}


def resolve_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    """Resolve all Generate workflow nodes by _meta.title."""
    return _resolve_nodes(workflow, [
        "Load Diffusion Model",
        "Load CLIP",
        "Load VAE",
        "Prompt",
        "Flux Resolution Calc",
        "Aspect ratio",
        "Steps",
        "CFGGuider",
        "KSamplerSelect",
        "BasicScheduler",
        "Switch (SIGMAS)",
        "RandomNoise",
        "Power Lora Loader (rgthree)",
        "Random Preview Image",
    ])


def resolve_variability_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    """Resolve the dit_var.json (Z-Image Turbo / Krea 2) nodes by title."""
    return _resolve_nodes(workflow, [
        "Load Diffusion Model",
        "Load CLIP",
        "Load VAE",
        "Aspect ratio",
        "Flux Resolution Calc",
        "Prompt here",
        "Initial conditioning",
        "ConditioningTimestepThreshold",
        "Power Lora Loader (rgthree)",
        "KSampler (Advanced) 1",
        "KSampler (Advanced) 2",
        "Random Preview Image",
    ])


def resolve_qwen21_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    """Resolve the qwen_image_21.json nodes by title.

    Covers both families: the two UNETLoaders are resolved so the builder can
    write the model override into the branch the Combo selects, and only the
    active one is touched.
    """
    return _resolve_nodes(workflow, [
        "Load CLIP",
        "Load VAE",
        "Qwen Image 2.1 Model",
        "Chatrlabs Omni Model",
        "Custom Combo",
        "Aspect ratio",
        "Flux Resolution Calc",
        "Prompt",
        "Initial conditioning",
        "ConditioningTimestepThreshold",
        "Power Lora Loader (rgthree)",
        "Base steps",
        "Increase randomness",
        "RandomNoise",
        "Random Preview Image",
    ])


def resolve_moss_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    """Resolve the moss_t2i.json nodes by title.

    The two CLIP loaders belong to the TE selector and must stay apart (the
    inactive branch is kept intact), so they are resolved by their own titles
    and exposed under the canonical keys used by the builder. The graphs are
    edited by hand, so the historical/typo'd spellings still resolve (see
    ``_MOSS_TE_TITLES``).
    """
    nodes = _resolve_nodes(workflow, [
        "Load Diffusion Model",
        "Load VAE",
        "Custom Combo",
        "Flux Resolution Calc",
        "Aspect ratio",
        "Input prompt",
        "Initial conditioning",
        "ConditioningTimestepThreshold",
        "Power Lora Loader (rgthree)",
        "Base steps",
        "Increase randomness",
        "RandomNoise",
        "CFG Guider 1",
        "CFG Guider 2",
        "KSamplerSelect 1",
        "KSamplerSelect 2",
        "BasicScheduler",
        "Random Preview Image",
    ])
    for canonical, titles in _MOSS_TE_TITLES.items():
        for title in titles:
            try:
                nodes[canonical] = _common.resolve_node(workflow, title)[1]
                break
            except WorkflowError:
                continue
        else:  # pragma: no cover - the last spelling raises with the titles
            _common.resolve_node(workflow, titles[-1])
    return nodes


# The TE loaders' titles in moss_t2i.json. They are hand-edited, so the
# builder resolves whichever spelling is present and keeps writing the
# canonical keys "Load CLIP (Qwen 3.5 9B)" / "Load CLIP (Qwen 3.5 4B)".
# Both encoders are Qwen 3.5: "Qwen 3 4B model" was a typo in the graph and
# stays listed as an accepted alias.
_MOSS_TE_TITLES: dict[str, tuple[str, ...]] = {
    "Load CLIP (Qwen 3.5 9B)": ("Qwen 3.5 9B model", "Load CLIP (Qwen 3.5 9B)"),
    "Load CLIP (Qwen 3.5 4B)": (
        "Qwen 3.5 4B model",
        "Qwen 3 4B model",
        "Load CLIP (Qwen 3.5 4B)",
    ),
}


def resolve_flux2_variability_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    """Resolve the flux2_var.json (FLUX.2) nodes by title."""
    return _resolve_nodes(workflow, [
        "Load Diffusion Model",
        "Load CLIP",
        "Load VAE",
        "Aspect ratio",
        "Flux Resolution Calc",
        "Prompt here",
        "Initial conditioning",
        "ConditioningTimestepThreshold",
        "Power Lora Loader (rgthree)",
        "Flux2Scheduler",
        "SplitSigmas",
        "SamplerCustomAdvanced 1",
        "SamplerCustomAdvanced 2",
        "DisableNoise",
        "RandomNoise",
        "CFGGuider 1",
        "CFGGuider 2",
        "KSamplerSelect 1",
        "KSamplerSelect 2",
        "Random Preview Image",
    ])


def normalize_aspect_ratio(raw: str) -> tuple[int, int]:
    """'16:9' or '1920x1080' -> reduced W:H (by GCD). Raises GenerateError."""
    s = raw.strip().lower().replace("x", ":")
    parts = s.split(":")
    if len(parts) != 2:
        raise GenerateError(
            f"Invalid aspect ratio format: {raw!r}. Use W:H (e.g. 16:9) or WxH (e.g. 1920x1080)."
        )
    try:
        w, h = int(parts[0]), int(parts[1])
    except ValueError:
        raise GenerateError(
            f"Invalid numbers in aspect ratio: {raw!r}. Both parts must be integers."
        ) from None
    if w <= 0 or h <= 0:
        raise GenerateError(f"Aspect ratio must be positive: {raw!r}")
    g = math.gcd(w, h)
    return w // g, h // g


def _normalize_params(
    *,
    prompt: str,
    steps: int,
    family_cfg: dict[str, Any],
    megapixel: float,
    aspect_ratio: str,
    seed: int,
    lora_config: str,
    model: str,
    seed_max: int = _common.UINT64_SEED_MAX,
) -> dict[str, Any]:
    """Validate + normalize the parameters shared by both Generate workflows.

    ``family_cfg`` supplies the default step count. Returns the normalized
    model/prompt/steps, the reduced W:H and the resolved seed + parsed LoRAs,
    so each builder only has to map them onto its own nodes. ``seed_max``
    defaults to the uint64 range used by RandomNoise/KSampler nodes.
    """
    model = model.strip()
    if model.endswith((".json", ".yaml", ".yml")):
        raise GenerateError("model must be a model filename, not a workflow file")
    prompt = prompt.strip()
    if not prompt:
        raise GenerateError("prompt must not be empty")
    if steps == 0:
        steps = int(family_cfg["steps"])
    if not (MIN_STEPS <= steps <= MAX_STEPS):
        raise GenerateError(f"steps must be in [{MIN_STEPS}, {MAX_STEPS}], got {steps}")
    if not (0.1 <= megapixel <= 2.0):
        raise GenerateError(f"megapixel must be in [0.1, 2.0], got {megapixel}")
    reduced_w, reduced_h = normalize_aspect_ratio(aspect_ratio)
    return {
        "model": model,
        "prompt": prompt,
        "steps": steps,
        "reduced_w": reduced_w,
        "reduced_h": reduced_h,
        "seed": _common.resolve_seed(seed, max_value=seed_max),
        "loras": _common.parse_lora_config(lora_config),
    }


# --------------------------------------------------------------------------- #
# Common injection helpers (shared by the standard and variability builders)
# --------------------------------------------------------------------------- #
def _inject_model_stack(
    nodes: dict[str, dict],
    cfg: dict[str, Any],
    p: dict[str, Any],
    base_model: str = "",
) -> None:
    """Write the family model stack into the shared loader nodes.

    ``base_model`` is the family's default checkpoint file; the free-form
    ``model`` parameter still wins when the user types a file in the modal.
    """
    nodes["Load Diffusion Model"]["inputs"]["unet_name"] = p["model"] or base_model or cfg["model"]
    nodes["Load CLIP"]["inputs"]["clip_name"] = cfg["text_encoder"]
    nodes["Load CLIP"]["inputs"]["type"] = cfg["clip_type"]
    nodes["Load VAE"]["inputs"]["vae_name"] = cfg["vae"]


def _inject_resolution(
    nodes: dict[str, dict],
    p: dict[str, Any],
    megapixel: float,
    divisible_by: int,
    *,
    set_aspect_ratio: bool = False,
) -> None:
    """Write megapixel/grid and the reduced W:H into the resolution nodes.

    The standard workflow also pins ``aspect_ratio`` to the classic portrait
    label (the custom ratio link is what actually drives it); the variability
    workflows leave that field untouched.
    """
    nodes["Flux Resolution Calc"]["inputs"]["megapixel"] = str(megapixel)
    nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] = str(divisible_by)
    if set_aspect_ratio:
        nodes["Flux Resolution Calc"]["inputs"]["aspect_ratio"] = "2:3 (Classic Portrait)"
    nodes["Aspect ratio"]["inputs"]["string_a"] = str(p["reduced_w"])
    nodes["Aspect ratio"]["inputs"]["string_b"] = str(p["reduced_h"])


def _inject_prompt(
    nodes: dict[str, dict],
    p: dict[str, Any],
    *,
    title: str = "Prompt",
    key: str = "value",
) -> None:
    """Write the prompt into a standard/variability prompt node."""
    nodes[title]["inputs"][key] = p["prompt"]


def _inject_variability_conditioning(
    nodes: dict[str, dict],
    p: dict[str, Any],
    initial_conditioning: str,
    threshold: float,
    *,
    prompt_title: str = "Prompt here",
    prompt_key: str = "text",
) -> None:
    """Prompt + first-step conditioning + threshold (dit/flux2/qwen21).

    ``prompt_title``/``prompt_key`` differ per graph: the dit and flux2
    workflows use ``Prompt here`` / ``text``, qwen_image_21.json uses the
    ``Prompt`` primitive / ``value``.
    """
    nodes[prompt_title]["inputs"][prompt_key] = p["prompt"]
    nodes["Initial conditioning"]["inputs"]["text"] = initial_conditioning.strip()
    nodes["ConditioningTimestepThreshold"]["inputs"]["value"] = threshold


def _inject_loras(nodes: dict[str, dict], p: dict[str, Any]) -> None:
    """Apply the parsed LoRA config to the shared Power Lora Loader."""
    _common.apply_loras(nodes["Power Lora Loader (rgthree)"]["inputs"], p["loras"])


def build_workflow(
    workflow: dict[str, dict],
    *,
    family: str = DEFAULT_FAMILY,
    prompt: str = "",
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    megapixel: float = DEFAULT_MEGAPIXEL,
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    model: str = "",
    base_model: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into a copy of the workflow.

    ``base_model`` selects one of the family's checkpoints (name or file;
    ``""`` = the family default) and ``model`` remains the free-form file
    override. Returns ``(workflow, meta)`` where ``meta`` carries resolved
    info for logging/tests: reduced W:H, resolved steps/seed, family config.
    """
    if family == QWEN21_FAMILY:
        raise GenerateError(
            f"Family {family!r} uses {QWEN21_WORKFLOW_FILE}; call "
            "build_qwen21_workflow (generate_image dispatches it for you)"
        )
    if family == MOSS_FAMILY:
        raise GenerateError(
            f"Family {family!r} uses {MOSS_WORKFLOW_FILE}; call "
            "build_moss_workflow (generate_image dispatches it for you)"
        )
    if family not in MODEL_CONFIGS:
        raise GenerateError(f"Unknown family {family!r}; options: {FAMILY_OPTIONS}")
    cfg = MODEL_CONFIGS[family]
    base_name, base_entry = resolve_base_model(family, base_model)
    p = _normalize_params(
        prompt=prompt,
        steps=steps,
        family_cfg=cfg,
        megapixel=megapixel,
        aspect_ratio=aspect_ratio,
        seed=seed,
        lora_config=lora_config,
        model=model,
    )

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_workflow(wf)

    # Shared trunk: model stack, resolution, prompt and LoRAs.
    _inject_model_stack(nodes, cfg, p, base_entry["file"])
    _inject_resolution(
        nodes, p, megapixel, cfg["vae_scale_factor"], set_aspect_ratio=True
    )
    _inject_prompt(nodes, p, title="Prompt", key="value")
    _inject_loras(nodes, p)

    # Steps / seed / cfg / sampler
    nodes["Steps"]["inputs"]["value"] = p["steps"]
    nodes["BasicScheduler"]["inputs"]["steps"] = p["steps"]
    nodes["RandomNoise"]["inputs"]["noise_seed"] = p["seed"]
    nodes["CFGGuider"]["inputs"]["cfg"] = cfg["cfg"]
    nodes["KSamplerSelect"]["inputs"]["sampler_name"] = cfg["sampler"]

    # Scheduler — only override when the family defines one (flux2 uses
    # Flux2Scheduler internally; leaving "simple" avoids validation errors on
    # unused-but-connected nodes)
    if cfg["scheduler"]:
        nodes["BasicScheduler"]["inputs"]["scheduler"] = cfg["scheduler"]

    # Sigma selector: 1 = BasicScheduler (zimage/krea2), 2 = Flux2Scheduler (flux2)
    nodes["Switch (SIGMAS)"]["inputs"]["select"] = cfg["sigma_selector_index"]

    meta = {
        "family": family,
        "base_model": base_name,
        "reduced_w": p["reduced_w"],
        "reduced_h": p["reduced_h"],
        "steps": p["steps"],
        "seed": p["seed"],
        "megapixel": megapixel,
    }
    return wf, meta


def _build_flux2_variability_workflow(
    workflow: dict[str, dict],
    *,
    family: str = "flux2",
    prompt: str = "",
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    megapixel: float = DEFAULT_MEGAPIXEL,
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    model: str = "",
    base_model: str = "",
    initial_conditioning: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into the FLUX.2 high-variability workflow.

    ``flux2_var.json`` runs a single ``Flux2Scheduler`` through
    ``SplitSigmas(step=1)``: stage 1 consumes the high sigmas (one step) and
    stage 2 the low sigmas (steps - 1), reusing stage 1's latent with
    ``DisableNoise`` so it continues the same schedule. The samplers
    (res_multistep / euler), shifts, cfg and graph topology are fixed by the
    technique; only the model stack, prompt, resolution, steps, seed, LoRAs,
    initial conditioning and first-step threshold are injected.
    """
    if family != "flux2":
        raise GenerateError(f"FLUX.2 variability requires family='flux2', got {family!r}")
    cfg = MODEL_CONFIGS[family]
    vcfg = VARIABILITY_CONFIGS[family]
    base_name, base_entry = resolve_base_model(family, base_model)
    p = _normalize_params(
        prompt=prompt,
        steps=steps,
        family_cfg=vcfg,
        megapixel=megapixel,
        aspect_ratio=aspect_ratio,
        seed=seed,
        lora_config=lora_config,
        model=model,
        seed_max=RANDOM_NOISE_SEED_MAX,
    )
    if p["steps"] < MIN_VARIABILITY_STEPS:
        raise GenerateError(
            f"steps must be >= {MIN_VARIABILITY_STEPS} in variability mode "
            f"(stage 1 takes one step, stage 2 the remaining steps), got {p['steps']}"
        )

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_flux2_variability_workflow(wf)

    # Shared trunk: model stack, resolution, gated conditioning and LoRAs.
    _inject_model_stack(nodes, cfg, p, base_entry["file"])
    _inject_resolution(nodes, p, megapixel, vcfg["divisible_by"])
    _inject_variability_conditioning(
        nodes, p, initial_conditioning, vcfg["timestep_threshold"]
    )
    _inject_loras(nodes, p)

    # One schedule split at step 1; the seed feeds stage 1's RandomNoise.
    nodes["Flux2Scheduler"]["inputs"]["steps"] = p["steps"]
    nodes["RandomNoise"]["inputs"]["noise_seed"] = p["seed"]

    meta = {
        "family": family,
        "base_model": base_name,
        "reduced_w": p["reduced_w"],
        "reduced_h": p["reduced_h"],
        "steps": p["steps"],
        "seed": p["seed"],
        "megapixel": megapixel,
        "divisible_by": vcfg["divisible_by"],
        "timestep_threshold": vcfg["timestep_threshold"],
        "variability": True,
        "workflow": "flux2_var.json",
    }
    return wf, meta


def build_qwen21_workflow(
    workflow: dict[str, dict],
    *,
    family: str = QWEN21_FAMILY,
    base_model: str = "",
    variability: bool = False,
    prompt: str = "",
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    megapixel: float = DEFAULT_MEGAPIXEL,
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    model: str = "",
    initial_conditioning: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into the Qwen Image 2.1 / Chatrlabs Omni graph.

    One graph covers both checkpoints AND both modes:

    - the ``Custom Combo`` index selects the branch, and a ``mathInt(+1)``
      feeds the same index to the model switch and to the sigma-source
      switch (fixed ``ManualSigmas`` for Qwen 2.1, computed ``Qwen21Sigmas``
      for Omni);
    - ``Increase randomness`` wraps five switches (split step 0/1, the
      ManualSigmas pair, the Omni step count, and the stage-2 latent/noise).

    ``steps`` is accepted for signature parity with the other builders and
    **ignored**: the schedule pins the step count (``standard.steps``, or
    ``variability.steps`` in variability mode). For Qwen 2.1 the lists are
    baked into ``ManualSigmas``; for Omni the count comes from ``Base steps``
    and the variability toggle derives ``base + 1`` (the graph's ``mathInt``),
    so ``Base steps`` is written with the standard value in both modes.

    ``base_model`` picks one of the family's checkpoints (name or file; ``""``
    = Qwen Image 2.1, the default), and that choice is what drives the Combo
    index — the checkpoint and its sigma source travel together.

    As in the other variability workflows, the LoRA loader feeds stage 2
    only, and the seed goes to the single shared ``RandomNoise``.
    """
    if family != QWEN21_FAMILY:
        raise GenerateError(
            f"build_qwen21_workflow requires family={QWEN21_FAMILY!r}, got {family!r}"
        )
    cfg = MODEL_CONFIGS[family]
    vcfg = VARIABILITY_CONFIGS[family]
    base_name, base_entry = resolve_base_model(family, base_model)
    # The sigma source pins the steps: 8 normally, 9 with variability (the
    # graph derives the second one from ``Base steps`` + 1). The frontend
    # locks its stepper for this family (FAMILY_DEFAULTS.fixedSteps) so the
    # value it sends is irrelevant, and meta reports what will actually run.
    base_steps = int(base_entry.get("steps", cfg["steps"]))
    effective_steps = base_steps + 1 if variability else base_steps
    p = _normalize_params(
        prompt=prompt,
        steps=effective_steps,
        family_cfg=cfg,
        megapixel=megapixel,
        aspect_ratio=aspect_ratio,
        seed=seed,
        lora_config=lora_config,
        model=model,
        seed_max=RANDOM_NOISE_SEED_MAX,
    )

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_qwen21_workflow(wf)

    # Shared trunk: CLIP/VAE, the branch model, resolution, gated conditioning
    # and LoRAs. Only the selected branch's UNETLoader is touched, so a model
    # override never leaks into the other checkpoint.
    nodes["Load CLIP"]["inputs"]["clip_name"] = cfg["text_encoder"]
    nodes["Load CLIP"]["inputs"]["type"] = cfg["clip_type"]
    nodes["Load VAE"]["inputs"]["vae_name"] = cfg["vae"]
    branch = (
        "Chatrlabs Omni Model"
        if base_entry.get("combo_index") == 1
        else "Qwen Image 2.1 Model"
    )
    nodes[branch]["inputs"]["unet_name"] = p["model"] or base_entry["file"]
    nodes["Custom Combo"]["inputs"]["index"] = base_entry.get("combo_index", 0)
    nodes["Custom Combo"]["inputs"]["choice"] = base_entry.get(
        "combo_choice", base_name
    )

    _inject_resolution(nodes, p, megapixel, cfg["vae_scale_factor"])
    _inject_variability_conditioning(
        nodes,
        p,
        initial_conditioning,
        vcfg["timestep_threshold"],
        prompt_title="Prompt",
        prompt_key="value",
    )
    _inject_loras(nodes, p)

    # Base steps is the STANDARD count; the variability branch derives +1.
    nodes["Base steps"]["inputs"]["int"] = base_steps
    nodes["Increase randomness"]["inputs"]["value"] = bool(variability)
    nodes["RandomNoise"]["inputs"]["noise_seed"] = p["seed"]

    meta = {
        "family": family,
        "base_model": base_name,
        "model": nodes[branch]["inputs"]["unet_name"],
        "branch": branch,
        "combo_index": base_entry.get("combo_index", 0),
        "reduced_w": p["reduced_w"],
        "reduced_h": p["reduced_h"],
        "steps": effective_steps,
        "seed": p["seed"],
        "megapixel": megapixel,
        "divisible_by": cfg["vae_scale_factor"],
        "timestep_threshold": vcfg["timestep_threshold"],
        "variability": bool(variability),
        "fixed_steps": True,
        "workflow": "qwen_image_21.json",
    }
    return wf, meta


def build_moss_workflow(
    workflow: dict[str, dict],
    *,
    family: str = MOSS_FAMILY,
    base_model: str = "",
    text_encoder: str = "",
    prompt: str = "",
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    megapixel: float = DEFAULT_MEGAPIXEL,
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    model: str = "",
    variability: bool = False,
    initial_conditioning: str = "",
    cfg: float | None = None,
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into the MOSS-Image graph (``moss_t2i.json``).

    ``base_model`` picks one of the family's checkpoints and ``text_encoder``
    one of its two encoders through the ``Custom Combo`` + ``TwoWaySwitch``
    pair; the prompt/resolution/steps/seed/LoRAs go into the usual nodes.
    ``cfg`` overrides the family's guidance value (1.0) on BOTH guiders when
    given; ``None`` keeps the workflow default. Sampler and scheduler stay at
    the family config (also the workflow's defaults).

    One graph covers both modes, like ``qwen_image_21.json``:
    ``Increase randomness`` wraps five switches (the split step, the stage-2
    latent and noise, and the step count). Stage 1 runs the first step with
    the ``Initial conditioning`` text, stage 2 the rest, and the graph derives
    the total as ``Base steps`` + 1 -- so ``steps`` is the TOTAL budget of the
    mode and the node gets ``steps - 1`` in variability mode. Unlike Qwen's
    two checkpoints, MOSS has no per-model schedule: a single
    ``BasicScheduler`` feeds ``SplitSigmas``.
    """
    if family != MOSS_FAMILY:
        raise GenerateError(
            f"build_moss_workflow requires family={MOSS_FAMILY!r}, got {family!r}"
        )
    family_cfg = MODEL_CONFIGS[family]
    vcfg = VARIABILITY_CONFIGS[family]
    base_name, base_entry = resolve_base_model(family, base_model)
    te_name, te_entry = resolve_text_encoder(family, text_encoder)
    if cfg is not None:
        try:
            cfg = float(cfg)
        except (TypeError, ValueError):
            raise GenerateError(f"cfg must be a number, got {cfg!r}") from None
        if not (MIN_CFG <= cfg <= MAX_CFG):
            raise GenerateError(
                f"cfg must be in [{MIN_CFG:g}, {MAX_CFG:g}], got {cfg:g}"
            )
    effective_cfg = family_cfg["cfg"] if cfg is None else cfg
    p = _normalize_params(
        prompt=prompt,
        steps=steps,
        family_cfg=vcfg if variability else family_cfg,
        megapixel=megapixel,
        aspect_ratio=aspect_ratio,
        seed=seed,
        lora_config=lora_config,
        model=model,
        seed_max=RANDOM_NOISE_SEED_MAX,
    )
    if variability and p["steps"] < MIN_VARIABILITY_STEPS:
        raise GenerateError(
            f"steps must be >= {MIN_VARIABILITY_STEPS} in variability mode "
            f"(stage 1 takes the first one), got {p['steps']}"
        )
    # The node holds the STANDARD count; the toggle's mathInt adds the extra
    # step, so the request's number is what the two stages add up to.
    base_steps = p["steps"] - 1 if variability else p["steps"]

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_moss_workflow(wf)

    # Model stack: only the selected checkpoint and encoder branch change.
    nodes["Load Diffusion Model"]["inputs"]["unet_name"] = p["model"] or base_entry["file"]
    nodes["Load VAE"]["inputs"]["vae_name"] = family_cfg["vae"]
    te_branch = (
        "Load CLIP (Qwen 3.5 9B)"
        if te_entry.get("combo_index") == 0
        else "Load CLIP (Qwen 3.5 4B)"
    )
    nodes[te_branch]["inputs"]["clip_name"] = te_entry["file"]
    nodes[te_branch]["inputs"]["type"] = family_cfg["clip_type"]
    nodes["Custom Combo"]["inputs"]["index"] = te_entry.get("combo_index", 0)
    nodes["Custom Combo"]["inputs"]["choice"] = te_entry.get(
        "combo_choice", te_name
    )

    _inject_resolution(nodes, p, megapixel, family_cfg["vae_scale_factor"])
    _inject_variability_conditioning(
        nodes,
        p,
        initial_conditioning,
        vcfg["timestep_threshold"],
        prompt_title="Input prompt",
        prompt_key="value",
    )
    _inject_loras(nodes, p)

    # Mode + schedule. ``Base steps`` feeds the ``Steps selector`` (Base steps
    # vs its mathInt +1), the seed goes to the single shared ``RandomNoise``
    # and both guiders take the selected CFG (stage 1 runs on the raw UNET, so
    # the LoRA loader keeps feeding stage 2 only, same as the other families).
    nodes["Base steps"]["inputs"]["int"] = base_steps
    nodes["Increase randomness"]["inputs"]["value"] = bool(variability)
    nodes["RandomNoise"]["inputs"]["noise_seed"] = p["seed"]
    nodes["CFG Guider 1"]["inputs"]["cfg"] = effective_cfg
    nodes["CFG Guider 2"]["inputs"]["cfg"] = effective_cfg
    nodes["KSamplerSelect 1"]["inputs"]["sampler_name"] = family_cfg["sampler"]
    nodes["KSamplerSelect 2"]["inputs"]["sampler_name"] = family_cfg["sampler"]
    nodes["BasicScheduler"]["inputs"]["scheduler"] = family_cfg["scheduler"]

    meta = {
        "family": family,
        "base_model": base_name,
        "text_encoder": te_name,
        "text_encoder_file": te_entry["file"],
        "text_encoder_index": te_entry.get("combo_index", 0),
        "model": nodes["Load Diffusion Model"]["inputs"]["unet_name"],
        "reduced_w": p["reduced_w"],
        "reduced_h": p["reduced_h"],
        "steps": p["steps"],
        "base_steps": base_steps,
        "seed": p["seed"],
        "cfg": effective_cfg,
        "megapixel": megapixel,
        "divisible_by": family_cfg["vae_scale_factor"],
        "timestep_threshold": vcfg["timestep_threshold"],
        "variability": bool(variability),
        "fixed_steps": False,
        "workflow": "moss_t2i.json",
    }
    return wf, meta


def build_variability_workflow(
    workflow: dict[str, dict],
    *,
    family: str = VARIABILITY_FAMILY,
    prompt: str = "",
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    megapixel: float = DEFAULT_MEGAPIXEL,
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    model: str = "",
    base_model: str = "",
    text_encoder: str = "",
    initial_conditioning: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into a copy of the high-variability workflow.

    Z-Image Turbo and Krea 2 use ``dit_var.json`` (this function); FLUX.2 is
    dispatched to ``_build_flux2_variability_workflow`` because it uses the
    Flux2Scheduler + SplitSigmas graph, and Qwen Image 2.1 / MOSS Image to
    ``build_qwen21_workflow`` / ``build_moss_workflow`` (each one's standard
    file, the toggle being a node input). The two-stage sampler technique is
    fixed in each workflow and must NOT be overridden. Only the model stack,
    prompt, resolution, steps, seed, LoRAs, the model override, the initial
    conditioning and the family-specific first-step threshold are injected.

    For dit_var, the seed goes to ``KSampler (Advanced) 1`` only. ``KSampler
    (Advanced) 2`` runs with ``add_noise: disable`` (ComfyUI ignores its
    ``noise_seed``) so it stays at its fixed 0. The same step count goes to
    both stages — they split a single 0..N schedule. The LoRA loader feeds
    the second stage only, which is deliberate.
    """
    if family == MOSS_FAMILY:
        return build_moss_workflow(
            workflow,
            family=family,
            base_model=base_model,
            text_encoder=text_encoder,
            variability=True,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            initial_conditioning=initial_conditioning,
        )
    if family == QWEN21_FAMILY:
        return build_qwen21_workflow(
            workflow,
            family=family,
            base_model=base_model,
            variability=True,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            initial_conditioning=initial_conditioning,
        )
    if family == "flux2":
        return _build_flux2_variability_workflow(
            workflow,
            family=family,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            base_model=base_model,
            initial_conditioning=initial_conditioning,
        )
    if family not in VARIABILITY_CONFIGS:
        raise GenerateError(
            f"Variability mode is only available for {VARIABILITY_FAMILIES} "
            f"(Z-Image Turbo / Krea 2 / FLUX.2), got {family!r}"
        )
    cfg = MODEL_CONFIGS[family]
    vcfg = VARIABILITY_CONFIGS[family]
    base_name, base_entry = resolve_base_model(family, base_model)
    p = _normalize_params(
        prompt=prompt,
        steps=steps,
        family_cfg=vcfg,
        megapixel=megapixel,
        aspect_ratio=aspect_ratio,
        seed=seed,
        lora_config=lora_config,
        model=model,
    )
    if p["steps"] < MIN_VARIABILITY_STEPS:
        raise GenerateError(
            f"steps must be >= {MIN_VARIABILITY_STEPS} in variability mode "
            f"(the two samplers split one schedule), got {p['steps']}"
        )

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_variability_workflow(wf)

    # Shared trunk: model stack, resolution, gated conditioning and LoRAs.
    _inject_model_stack(nodes, cfg, p, base_entry["file"])
    _inject_resolution(nodes, p, megapixel, vcfg["divisible_by"])
    _inject_variability_conditioning(
        nodes, p, initial_conditioning, vcfg["timestep_threshold"]
    )
    _inject_loras(nodes, p)

    # Same step count in both stages; seed only in the first stage
    nodes["KSampler (Advanced) 1"]["inputs"]["steps"] = p["steps"]
    nodes["KSampler (Advanced) 2"]["inputs"]["steps"] = p["steps"]
    nodes["KSampler (Advanced) 1"]["inputs"]["noise_seed"] = p["seed"]

    meta = {
        "family": family,
        "base_model": base_name,
        "reduced_w": p["reduced_w"],
        "reduced_h": p["reduced_h"],
        "steps": p["steps"],
        "seed": p["seed"],
        "megapixel": megapixel,
        "divisible_by": vcfg["divisible_by"],
        "timestep_threshold": vcfg["timestep_threshold"],
        "variability": True,
        "workflow": "dit_var.json",
    }
    return wf, meta


def generate_image(
    settings: Settings,
    *,
    family: str = DEFAULT_FAMILY,
    prompt: str = "",
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    megapixel: float = DEFAULT_MEGAPIXEL,
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    model: str = "",
    base_model: str = "",
    text_encoder: str = "",
    timeout: float = 120.0,
    variability: bool = False,
    initial_conditioning: str = "",
    cfg: float | None = None,
) -> str:
    """Run the Generate workflow and return the output image URL.

    ``base_model`` picks one of the family's checkpoints (name or file; ``""``
    = the family default) and ``model`` stays the free-form file override.
    ``text_encoder`` picks one of the MOSS-Image encoders (name or file; ``""``
    = its default) and is ignored by the families with a single encoder.
    ``variability=True`` (the "Increase randomness" advanced option) selects
    the two-stage high-variability workflow for the family: dit_var.json for
    Z-Image Turbo / Krea 2, flux2_var.json for FLUX.2. Qwen Image 2.1 and
    MOSS Image always use their own file, where the toggle is a node input.
    ``initial_conditioning`` is the conditioning that replaces the prompt for
    the first timestep slice of that workflow (ignored otherwise). ``cfg``
    overrides the guidance on the MOSS-Image guiders (0–8; ``None`` keeps
    the family's 1.0) and is ignored by the families without a CFG control.
    """
    if family == MOSS_FAMILY:
        workflow = load_moss_workflow()
        wf, meta = build_moss_workflow(
            workflow,
            family=family,
            base_model=base_model,
            text_encoder=text_encoder,
            variability=variability,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            initial_conditioning=initial_conditioning,
            cfg=cfg,
        )
    elif family == QWEN21_FAMILY:
        # Both modes share qwen_image_21.json: the toggle is a node input.
        workflow = load_qwen21_workflow()
        wf, meta = build_qwen21_workflow(
            workflow,
            family=family,
            base_model=base_model,
            variability=variability,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            initial_conditioning=initial_conditioning,
        )
    elif variability:
        workflow = load_variability_workflow(family)
        wf, meta = build_variability_workflow(
            workflow,
            family=family,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            base_model=base_model,
            initial_conditioning=initial_conditioning,
        )
    else:
        workflow = load_workflow()
        wf, meta = build_workflow(
            workflow,
            family=family,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            megapixel=megapixel,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            model=model,
            base_model=base_model,
        )
    with ComfyClient(settings=settings) as client:
        # preview_method: auto — the sampler decodes its intermediate latent
        # each step (tiny VAE / latent2rgb) and streams JPEG previews over
        # the WS, which server.py's job listener captures for the live
        # preview in the Generate tab. Only enabled here (image tools); the
        # flag is per-prompt and reset after execution.
        prompt_id = client.queue_prompt(wf, extra_data={"preview_method": "auto"})
        outputs = client.wait_for_output(prompt_id, timeout=timeout)
    image = _common.find_output_image(outputs)
    return client.result_url(image["filename"], image.get("type", "output"))

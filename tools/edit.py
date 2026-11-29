"""Edit tool — edit_image.json (FLUX.2) / qwen_image_21_edit.json (Qwen 2.1).

Edits or restores a source image (previous filename or external URL):
injects the image source (LoadImageByUrlOrPath), the edit/restoration prompt,
the seed, steps, ColorMatch strength and LoRAs into the workflow, then
submits via ComfyClient and returns the output image URL.

Restore mode also loads the family's restoration LoRA, appended after the
user's LoRAs in the ``Power Lora Loader`` slots. Its name is resolved against
``GET /models/loras`` by basename (``_common.match_by_basename``), so the
injected value is exactly the string ComfyUI lists — subfolder and OS
separator included — and it keeps working if the file is reorganised.

Two families are supported:

- ``flux2`` (default) — the original graph, unchanged.
- ``qwen21`` — ``qwen_image_21_edit.json``: a single-stage Qwen Image 2.1
  edit. The source image feeds ``TextEncodeQwenImage21``, whose LATENT output
  becomes the sampler input, so the result keeps the source resolution. Its
  checkpoint comes from the same family definition the Generate tool uses
  (``FAMILY_CONFIGS["qwen21"]["base_models"]``): Qwen Image 2.1 turbo (fixed
  ManualSigmas list) or the Uncensored Omni finetune, which the graph runs
  through its own 8-step turbo LoRA. Both the model and the sigma source are
  selected by the graph's ``Custom Combo``, so ``base_model`` is what picks
  them. The sigma schedules are NOT touched: 8 steps, never overridden.
"""

from __future__ import annotations

import json
import math
from typing import Any

from comfy_client import ComfyClient
from config import Settings
from tools import _common
from tools._common import WorkflowError
# Single source of truth for what belongs to a family (same table the
# Generate tool uses): the edit Qwen flow needs its model stack and the
# checkpoint → combo-branch mapping.
from tools.generate import FAMILY_CONFIGS, resolve_base_model

WORKFLOW_FILE = "workflows/edit_image.json"
QWEN21_WORKFLOW_FILE = "workflows/qwen_image_21_edit.json"

# ColorMatch node (inserted after VAEDecode): matches the result palette to
# the source. `strength` 0 = off (no visual change), 1 = full transfer.
COLOR_MATCH_TITLE = "Color Match"
MIN_COLOR_MATCH, MAX_COLOR_MATCH = 0.0, 1.0

# Restore mode's PROMPT is composed by the workflow: each graph holds its own
# "Restore prompt" constant, joins it to the "Prompt" primitive with a blank
# line (StringConcatenate) and the "Restore mode" boolean selects between the
# plain prompt (edit) and that pair (restore) via "Prompt selector". The
# backend only fills the "Prompt" primitive and flips the boolean.
RESTORE_MODE_TITLE = "Restore mode"

# Restore mode's LoRA goes through the Power Lora Loader (its slots are dynamic
# dicts, so a stale name cannot fail prompt VALIDATION). The basename is looked
# up in the server's list at request time and the installed name is injected
# verbatim — that is what makes it work on Linux (`flux2/...`) and Windows
# (`flux2\...`) and after the LoRA folders are reorganised.
RESTORE_LORA_BASENAMES = {
    "flux2": "Flux2-Klein-Image-RestoreV1.safetensors",
    "qwen21": "qwen-image-2.1-restore.safetensors",
}

RESTORE_LORA_STRENGTH = 1.0

MODES = ("edit", "restore")
# Families the Edit tab can run. ``flux2`` is the original graph; ``qwen21``
# adds the Qwen Image 2.1 edit (see the module docstring).
FAMILIES = ("flux2", "qwen21")
DEFAULT_FAMILY = "flux2"
QWEN21_FAMILY = "qwen21"

MIN_STEPS, MAX_STEPS = 1, 15


class EditError(ValueError):
    """User-facing parameter validation error."""


def _color_match_strength(value: Any) -> float | None:
    """Validate the optional ColorMatch strength (0..1); None = keep default."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise EditError("color_match must be a number")
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        raise EditError("color_match must be a number")
    if not math.isfinite(parsed) or not (MIN_COLOR_MATCH <= parsed <= MAX_COLOR_MATCH):
        raise EditError(
            f"color_match must be in [{MIN_COLOR_MATCH}, {MAX_COLOR_MATCH}], got {value}"
        )
    return parsed


def workflow_file(family: str = DEFAULT_FAMILY) -> str:
    """Workflow file for a family (validates the family)."""
    family = (family or DEFAULT_FAMILY).strip().lower()
    if family == QWEN21_FAMILY:
        return QWEN21_WORKFLOW_FILE
    if family == DEFAULT_FAMILY:
        return WORKFLOW_FILE
    raise EditError(f"Unknown family {family!r}; options: {list(FAMILIES)}")


def load_workflow(family: str = DEFAULT_FAMILY) -> dict[str, dict]:
    return _common.load_workflow_json(workflow_file(family))


def resolve_qwen21_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    """Resolve the qwen_image_21_edit.json nodes by title."""
    titles = [
        "Load Image (URL/Path)",
        "Load CLIP",
        "Load VAE",
        "Prompt",
        "Restore prompt",
        RESTORE_MODE_TITLE,
        "Text Encode Qwen Image 2.1",
        "Power Lora Loader (rgthree)",
        "Qwen Image 2.1 Model",
        "Chatrlabs Omni Model",
        "Custom Combo",
        "RandomNoise",
        "Random Preview Image",
    ]
    return {t: _common.resolve_node(workflow, t)[1] for t in titles}


def resolve_workflow(workflow: dict[str, dict]) -> dict[str, dict]:
    titles = [
        "Load Image (URL/Path)",
        "Load Diffusion Model",
        "Prompt",
        "Restore prompt",
        RESTORE_MODE_TITLE,
        "RandomNoise",
        "Flux2Scheduler",
        "Power Lora Loader (rgthree)",
        "Color Match",
        "Random Preview Image",
    ]
    resolved: dict[str, dict] = {}
    for t in titles:
        _, node = _common.resolve_node(workflow, t)
        resolved[t] = node
    return resolved





def _with_restore_lora(loras: list[Any], restore_lora: str) -> list[Any]:
    """Append the restore LoRA AFTER the user's LoRAs (restore mode only)."""
    if not restore_lora:
        raise EditError(
            "restore mode needs the installed restore LoRA: resolve it with "
            "resolve_restore_lora() before building the workflow"
        )
    return list(loras) + [{"name": restore_lora, "strength": RESTORE_LORA_STRENGTH}]


def resolve_restore_lora(client: ComfyClient, family: str = DEFAULT_FAMILY) -> str:
    """The family's restore LoRA, exactly as the ComfyUI server lists it.

    ComfyUI returns subfolder paths with the OS separator (``flux2/...`` on
    Linux, ``flux2\\...`` on Windows) and the loader rejects anything else, so
    the basename is matched against ``GET /models/loras`` and the installed
    name is injected verbatim.
    """
    basename = RESTORE_LORA_BASENAMES.get(family)
    if basename is None:
        raise EditError(f"Unknown family {family!r}; options: {list(FAMILIES)}")
    installed = client.list_loras()
    found = _common.match_by_basename(installed, basename)
    if found is None:
        raise EditError(
            f"restore LoRA {basename!r} is not installed on the ComfyUI server "
            f"(no match among its {len(installed)} LoRAs)"
        )
    return found


def build_qwen21_workflow(
    workflow: dict[str, dict],
    *,
    image: str,
    prompt: str = "",
    seed: int = -1,
    lora_config: str = "[]",
    base_model: str = "",
    restore: bool = False,
    restore_lora: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into the Qwen Image 2.1 edit graph.

    The source image goes into ``LoadImageByUrlOrPath``, which feeds
    ``TextEncodeQwenImage21``: its latent output is the sampler's
    ``latent_image`` (img2img-ish edit at the source resolution) and its two
    conditioning outputs are the CFG guider's positive/negative.

    ``base_model`` (family checkpoint) picks the ``Custom Combo`` branch:
    Qwen Image 2.1 → turbo UNET + fixed ``ManualSigmas``; Uncensored Omni →
    the step90000 finetune + its 8-step turbo LoRA + computed ``Qwen21Sigmas``.

    Deliberately NOT injected: the sigma schedules and step counts (the
    technique is fixed in the graph), ``color_match`` (the Qwen graph has no
    ColorMatch node) and ``TextEncodeQwenImage21.resolution``.
    """
    if not image.strip():
        raise EditError("image must not be empty")
    seed_arg = _common.resolve_seed(seed, max_value=_common.UINT64_SEED_MAX)
    loras = _common.parse_lora_config(lora_config)
    if restore:
        loras = _with_restore_lora(loras, restore_lora)
    family_cfg = FAMILY_CONFIGS[QWEN21_FAMILY]
    base_name, base_entry = resolve_base_model(QWEN21_FAMILY, base_model)

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_qwen21_workflow(wf)

    # Source image + model stack (the graph's VAE is replaced by the family's
    # texture-fix VAE; the text encoder matches the workflow).
    _common.configure_image_node(nodes["Load Image (URL/Path)"]["inputs"], image)
    nodes["Load CLIP"]["inputs"]["clip_name"] = family_cfg["text_encoder"]
    nodes["Load CLIP"]["inputs"]["type"] = family_cfg["clip_type"]
    nodes["Load VAE"]["inputs"]["vae_name"] = family_cfg["vae"]

    # Prompt: the user's text verbatim. Restore is composed IN THE GRAPH
    # ("Restore prompt" constant + blank line + prompt, selected by the
    # "Restore mode" boolean), so nothing is appended here. The FLUX
    # restoration LoRA is never injected into a Qwen model. (The encoder's own
    # ``negative_prompt`` widget is zeroed by the graph, so a negative prompt
    # has no effect in this flow.)
    nodes["Prompt"]["inputs"]["value"] = prompt.strip()
    nodes[RESTORE_MODE_TITLE]["inputs"]["value"] = restore

    # Checkpoint: only the selected branch's UNETLoader is written, so the
    # model override never leaks into the other checkpoint.
    branch = (
        "Chatrlabs Omni Model"
        if base_entry.get("combo_index") == 1
        else "Qwen Image 2.1 Model"
    )
    nodes[branch]["inputs"]["unet_name"] = base_entry["file"]
    nodes["Custom Combo"]["inputs"]["index"] = base_entry.get("combo_index", 0)
    nodes["Custom Combo"]["inputs"]["choice"] = base_entry.get(
        "combo_choice", base_name
    )

    nodes["RandomNoise"]["inputs"]["noise_seed"] = seed_arg
    _common.apply_loras(nodes["Power Lora Loader (rgthree)"]["inputs"], loras)

    meta = {
        "family": QWEN21_FAMILY,
        "base_model": base_name,
        "model": base_entry["file"],
        "branch": branch,
        "combo_index": base_entry.get("combo_index", 0),
        "mode": "restore" if restore else "edit",
        "seed": seed_arg,
        "image": image,
        # Fixed by the graph's sigma schedule: reported so callers/logs do not
        # assume a requested step count was honoured.
        "steps": None,
        "color_match": None,
        # The resolved restore LoRA appended to the user's slots (None in edit).
        "restore_lora": restore_lora if restore else None,
        "workflow": "qwen_image_21_edit.json",
    }
    return wf, meta


def build_workflow(
    workflow: dict[str, dict],
    *,
    image: str,
    mode: str = "edit",
    family: str = DEFAULT_FAMILY,
    base_model: str = "",
    prompt: str = "",
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    color_match: float | None = None,
    restore_lora: str = "",
) -> tuple[dict[str, dict], dict[str, Any]]:
    """Inject parameters into a copy of the workflow. Returns (workflow, meta).

    For ``family="qwen21"`` this dispatches to the Qwen edit builder, which
    ignores ``steps``/``color_match`` (both fixed/absent in that graph).
    """
    family = (family or DEFAULT_FAMILY).strip().lower()
    if family not in FAMILIES:
        raise EditError(f"Unknown family {family!r}; options: {list(FAMILIES)}")
    mode = (mode or "edit").strip().lower()
    if mode not in MODES:
        raise EditError(f"Invalid mode {mode!r}; must be 'edit' or 'restore'")
    if not image.strip():
        raise EditError("image must not be empty")
    if family == QWEN21_FAMILY:
        return build_qwen21_workflow(
            workflow,
            image=image,
            prompt=prompt,
            seed=seed,
            lora_config=lora_config,
            base_model=base_model,
            restore=mode == "restore",
            restore_lora=restore_lora,
        )
    if steps and not (MIN_STEPS <= steps <= MAX_STEPS):
        raise EditError(f"steps must be in [{MIN_STEPS}, {MAX_STEPS}], got {steps}")
    seed_arg = _common.resolve_seed(seed, max_value=_common.UINT64_SEED_MAX)
    loras = _common.parse_lora_config(lora_config)
    color_match = _color_match_strength(color_match)
    restore = mode == "restore"
    if restore:
        loras = _with_restore_lora(loras, restore_lora)

    # Restore mode: both the restoration LoRA and the prompt live in the graph
    # ("Prompt selector", driven by RESTORE_MODE_TITLE); the
    # backend only flips the boolean below.
    value = prompt.strip()

    base_name, base_entry = resolve_base_model(family, base_model)

    wf: dict[str, dict] = json.loads(json.dumps(workflow))  # deep copy
    nodes = resolve_workflow(wf)

    # Source image
    _common.configure_image_node(nodes["Load Image (URL/Path)"]["inputs"], image)
    # Checkpoint of the family (the model dropdown in ⚙️)
    nodes["Load Diffusion Model"]["inputs"]["unet_name"] = base_entry["file"]

    # Prompt: the user's text only; "Restore mode" lets the graph add its own
    # restore sentence + blank line (the restore LoRA goes in the Power Lora
    # Loader slots, appended above).
    nodes["Prompt"]["inputs"]["value"] = value
    nodes[RESTORE_MODE_TITLE]["inputs"]["value"] = restore

    # Seed + steps (FLUX.2 guidance stack: RandomNoise + Flux2Scheduler)
    nodes["RandomNoise"]["inputs"]["noise_seed"] = seed_arg
    if steps:
        nodes["Flux2Scheduler"]["inputs"]["steps"] = steps

    # LoRAs
    _common.apply_loras(nodes["Power Lora Loader (rgthree)"]["inputs"], loras)

    # Optional ColorMatch strength (the node ships at 0.0 = no-op; the UI
    # sends the user's value, while API clients that omit it keep the
    # previous behaviour).
    if color_match is not None:
        nodes[COLOR_MATCH_TITLE]["inputs"]["strength"] = color_match

    meta = {
        "family": family,
        "base_model": base_name,
        "model": base_entry["file"],
        "mode": mode,
        "steps": steps,
        "seed": seed_arg,
        "image": image,
        "restore_lora": restore_lora if restore else None,
        "color_match": color_match,
    }
    return wf, meta


def edit_image(
    settings: Settings,
    *,
    image: str,
    mode: str = "edit",
    family: str = DEFAULT_FAMILY,
    base_model: str = "",
    prompt: str = "",
    steps: int = 0,
    seed: int = -1,
    lora_config: str = "[]",
    color_match: float | None = None,
    timeout: float = 120.0,
) -> str:
    """Run the Edit workflow (FLUX.2 or Qwen Image 2.1) and return its URL."""
    mode = (mode or "edit").strip().lower()
    if mode not in MODES:
        raise EditError(f"Invalid mode {mode!r}; must be 'edit' or 'restore'")
    with ComfyClient(settings=settings) as client:
        # Restore mode loads the family's restore LoRA in the Power Lora
        # Loader; its installed name can only be known from the server list
        # (subfolder + OS separator), so it is resolved here, once per request.
        restore_lora = (
            resolve_restore_lora(client, family) if mode == "restore" else ""
        )
        workflow = load_workflow(family)
        wf, meta = build_workflow(
            workflow,
            image=image,
            mode=mode,
            family=family,
            base_model=base_model,
            prompt=prompt,
            steps=steps,
            seed=seed,
            lora_config=lora_config,
            color_match=color_match,
            restore_lora=restore_lora,
        )
        # preview_method: auto — the SamplerCustomAdvanced decodes its
        # intermediate latent each step and streams JPEG previews over the WS,
        # which server.py's job listener captures for the live preview in the
        # Edit tab (same mechanism as Generate; the flag is per-prompt and
        # auto-reset).
        prompt_id = client.queue_prompt(wf, extra_data={"preview_method": "auto"})
        outputs = client.wait_for_output(prompt_id, timeout=timeout)
    image_rec = _common.find_output_image(outputs)
    return client.result_url(image_rec["filename"], image_rec.get("type", "output"))

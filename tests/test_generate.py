"""Tests for tools.generate — workflow injection (no server needed)."""

from __future__ import annotations

import pytest

from tools import _common
from tools.generate import (
    DEFAULT_BASE_MODELS,
    FAMILY_BASE_MODELS,
    FAMILY_CONFIGS,
    FAMILY_OPTIONS,
    MAX_STEPS,
    MODEL_CONFIGS,
    MOSS_FAMILY,
    QWEN21_FAMILY,
    RANDOM_NOISE_SEED_MAX,
    VARIABILITY_CONFIGS,
    VARIABILITY_FAMILY,
    VARIABILITY_FAMILIES,
    VARIABILITY_WORKFLOW_FILES,
    build_qwen21_workflow,
    build_moss_workflow,
    family_model_files,
    installed_family_models,
    build_variability_workflow,
    build_workflow,
    load_qwen21_workflow,
    load_moss_workflow,
    load_variability_workflow,
    load_workflow,
    normalize_aspect_ratio,
    resolve_base_model,
    resolve_flux2_variability_workflow,
    resolve_qwen21_workflow,
    resolve_moss_workflow,
    resolve_variability_workflow,
    resolve_workflow,
    GenerateError,
)


@pytest.fixture
def wf():
    return load_workflow()


def test_families_match_reference():
    # spot-check the family configs (Krea 2 aligns to 16, not the reference's
    # VAE scale of 8 — see docs/BACKEND.md §5.1)
    z = MODEL_CONFIGS["zimage"]
    assert z["model"] == "z_image_turbo_int8_convrot.safetensors"
    assert z["vae_scale_factor"] == 16
    assert z["clip_type"] == "lumina2"
    k = MODEL_CONFIGS["krea2"]
    assert k["vae"] == "qwen_image_vae.safetensors"
    assert k["vae_scale_factor"] == 16
    assert k["clip_type"] == "krea2"
    f = MODEL_CONFIGS["flux2"]
    assert f["model"] == "flux-2-klein-9b-nvfp4.safetensors"
    assert f["vae_scale_factor"] == 16
    assert f["sigma_selector_index"] == 2
    assert f["scheduler"] == ""


def test_resolve_workflow_all_titles_present(wf):
    nodes = resolve_workflow(wf)
    for t in [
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
    ]:
        assert t in nodes, f"missing node {t}"


def test_build_workflow_defaults(wf):
    built, meta = build_workflow(wf, family="zimage", prompt="hello")
    assert meta["family"] == "zimage"
    # model config injected
    nodes = resolve_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "z_image_turbo_int8_convrot.safetensors"
    assert nodes["Load CLIP"]["inputs"]["clip_name"] == "qwen3_4b_int8_convrot_fp16emixed.safetensors"
    assert nodes["Load CLIP"]["inputs"]["type"] == "lumina2"
    assert nodes["Load VAE"]["inputs"]["vae_name"] == "Z-Image_half_natural_vae.safetensors"
    # resolution
    assert nodes["Flux Resolution Calc"]["inputs"]["megapixel"] == "1.0"
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "2"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "3"
    # steps default 9, seed resolved (random for -1)
    assert nodes["Steps"]["inputs"]["value"] == 9
    assert nodes["BasicScheduler"]["inputs"]["steps"] == 9
    assert 0 <= nodes["RandomNoise"]["inputs"]["noise_seed"] <= RANDOM_NOISE_SEED_MAX
    assert nodes["CFGGuider"]["inputs"]["cfg"] == 1.0
    assert nodes["KSamplerSelect"]["inputs"]["sampler_name"] == "euler"
    assert nodes["BasicScheduler"]["inputs"]["scheduler"] == "simple"
    assert nodes["Switch (SIGMAS)"]["inputs"]["select"] == 1


def test_build_workflow_flux2(wf):
    built, meta = build_workflow(wf, family="flux2", prompt="hello", steps=8, seed=42)
    nodes = resolve_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "flux-2-klein-9b-nvfp4.safetensors"
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    # flux2 leaves scheduler empty (uses Flux2Scheduler)
    assert nodes["BasicScheduler"]["inputs"]["scheduler"] == "simple"  # workflow default
    assert nodes["Switch (SIGMAS)"]["inputs"]["select"] == 2
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 42


def test_build_workflow_explicit_params(wf):
    built, meta = build_workflow(
        wf, family="krea2", prompt="hi", aspect_ratio="16:9", megapixel=2.0, steps=15, seed=7
    )
    assert (meta["reduced_w"], meta["reduced_h"]) == (16, 9)
    nodes = resolve_workflow(built)
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "9"
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    assert nodes["Flux Resolution Calc"]["inputs"]["megapixel"] == "2.0"
    assert nodes["Steps"]["inputs"]["value"] == 15
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 7


def test_build_workflow_model_override(wf):
    """⚙️ advanced: ``model`` overrides the family default unet_name."""
    built, meta = build_workflow(
        wf, family="zimage", prompt="hi", model="my-custom-model.safetensors"
    )
    nodes = resolve_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "my-custom-model.safetensors"
    # empty model keeps the family default
    built2, _ = build_workflow(wf, family="flux2", prompt="hi")
    nodes2 = resolve_workflow(built2)
    assert nodes2["Load Diffusion Model"]["inputs"]["unet_name"] == "flux-2-klein-9b-nvfp4.safetensors"
    with pytest.raises(GenerateError):
        build_workflow(wf, family="zimage", prompt="hi", model="../evil.json")


def test_build_workflow_loras(wf):
    built, meta = build_workflow(
        wf,
        family="flux2",
        prompt="hi",
        lora_config='[{"name": "flux2/Flux2-Klein-Image-RestoreV1.safetensors", "strength": 1.0}]',
    )
    nodes = resolve_workflow(built)
    loader = nodes["Power Lora Loader (rgthree)"]["inputs"]
    assert loader["lora_1"]["on"] is True
    assert loader["lora_1"]["lora"] == "flux2/Flux2-Klein-Image-RestoreV1.safetensors"
    assert loader["lora_1"]["strength"] == 1.0
    # disabled slots stay off
    assert loader["lora_2"]["on"] is False


def test_build_workflow_accepts_max_steps(wf):
    """MAX_STEPS (50) must reach the graph verbatim: it is a real ceiling for
    undistilled checkpoints (FLUX.2 Klein Base), not a UI-only number."""
    built, meta = build_workflow(wf, family="zimage", prompt="hi", steps=MAX_STEPS)
    assert MAX_STEPS == 50
    assert meta["steps"] == 50
    nodes = resolve_workflow(built)
    assert nodes["Steps"]["inputs"]["value"] == 50
    assert nodes["BasicScheduler"]["inputs"]["steps"] == 50

    with pytest.raises(GenerateError):
        build_workflow(wf, prompt="hi", steps=MAX_STEPS + 1)


def test_build_workflow_validations(wf):
    with pytest.raises(GenerateError):
        build_workflow(wf, family="nope", prompt="hi")
    with pytest.raises(GenerateError):
        build_workflow(wf, prompt="   ")
    with pytest.raises(GenerateError):
        build_workflow(wf, prompt="hi", steps=99)
    with pytest.raises(GenerateError):
        build_workflow(wf, prompt="hi", megapixel=5.0)
    with pytest.raises(GenerateError):
        build_workflow(wf, prompt="hi", aspect_ratio="bogus")


def test_normalize_aspect_ratio():
    assert normalize_aspect_ratio("16:9") == (16, 9)
    assert normalize_aspect_ratio("1920x1080") == (16, 9)
    assert normalize_aspect_ratio("2:3") == (2, 3)
    with pytest.raises(GenerateError):
        normalize_aspect_ratio("abc")
    with pytest.raises(GenerateError):
        normalize_aspect_ratio("1.5:1")


def test_deep_copy_not_mutating_source(wf):
    built, _ = build_workflow(wf, family="krea2", prompt="hi", steps=15)
    assert wf["484"]["inputs"]["value"] == 8  # untouched original (krea2 default steps 8)
    assert built["484"]["inputs"]["value"] == 15


# --------------------------------------------------------------------------- #
# Variability workflow (dit_var.json) — "Increase randomness" (Z-Image Turbo /
# Krea 2)
# --------------------------------------------------------------------------- #
@pytest.fixture
def vwf():
    return load_variability_workflow()


@pytest.fixture
def fvwf():
    return load_variability_workflow("flux2")


def test_variability_resolve_titles(vwf):
    nodes = resolve_variability_workflow(vwf)
    for t in [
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
    ]:
        assert t in nodes, f"missing node {t}"


@pytest.mark.parametrize("wf_fixture", ["vwf", "fvwf"])
def test_variability_auraflow_shifts_match(request, wf_fixture):
    """Both stages split ONE schedule, so their AuraFlow shifts must match.

    A mismatch (e.g. stage 1 shift 7 / stage 2 shift 3) feeds stage 2 a latent
    whose noise level disagrees with the sigma it assumes, which shows up as
    noise or colour mottling instead of an image.
    """
    wf = request.getfixturevalue(wf_fixture)
    shifts = {
        node_id: node["inputs"]["shift"]
        for node_id, node in wf.items()
        if node.get("class_type") == "ModelSamplingAuraFlow"
    }
    assert len(shifts) == 2, shifts
    assert len(set(shifts.values())) == 1, f"stage shifts diverge: {shifts}"


def test_variability_build_defaults(vwf):
    built, meta = build_variability_workflow(vwf, prompt="hello")
    assert meta["variability"] is True
    assert meta["family"] == VARIABILITY_FAMILY
    nodes = resolve_variability_workflow(built)
    # zimage config
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "z_image_turbo_int8_convrot.safetensors"
    assert nodes["Load CLIP"]["inputs"]["clip_name"] == "qwen3_4b_int8_convrot_fp16emixed.safetensors"
    assert nodes["Load CLIP"]["inputs"]["type"] == "lumina2"
    assert nodes["Load VAE"]["inputs"]["vae_name"] == "Z-Image_half_natural_vae.safetensors"
    # resolution
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "2"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "3"
    assert nodes["ConditioningTimestepThreshold"]["inputs"]["value"] == 0.105
    assert nodes["Prompt here"]["inputs"]["text"] == "hello"
    # steps go to BOTH stages (same value)
    assert nodes["KSampler (Advanced) 1"]["inputs"]["steps"] == 10
    assert nodes["KSampler (Advanced) 2"]["inputs"]["steps"] == 10
    # seed goes to stage 1 only; stage 2 stays fixed at 0
    assert 0 <= nodes["KSampler (Advanced) 1"]["inputs"]["noise_seed"] <= RANDOM_NOISE_SEED_MAX
    assert nodes["KSampler (Advanced) 2"]["inputs"]["noise_seed"] == 0
    # the technique (samplers/schedulers/shifts/cfg) is never touched
    assert nodes["KSampler (Advanced) 1"]["inputs"]["sampler_name"] == "res_multistep"
    assert nodes["KSampler (Advanced) 2"]["inputs"]["sampler_name"] == "euler"
    assert nodes["KSampler (Advanced) 1"]["inputs"]["cfg"] == 1
    assert nodes["KSampler (Advanced) 2"]["inputs"]["add_noise"] == "disable"


def test_variability_build_krea2_defaults(vwf):
    """Krea 2 uses the same graph with its own model stack and 9 steps."""
    built, meta = build_variability_workflow(vwf, family="krea2", prompt="hello")
    assert meta["family"] == "krea2"
    assert meta["steps"] == 9
    assert meta["timestep_threshold"] == 0.112
    nodes = resolve_variability_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "krea2_turbo_mixed_nvfp4.safetensors"
    assert nodes["Load CLIP"]["inputs"]["clip_name"] == "qwen3_vl_4b_mxfp8.safetensors"
    assert nodes["Load CLIP"]["inputs"]["type"] == "krea2"
    assert nodes["Load VAE"]["inputs"]["vae_name"] == "qwen_image_vae.safetensors"
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    assert nodes["ConditioningTimestepThreshold"]["inputs"]["value"] == 0.112
    # schedule split: 0 -> 1 (stage 1) and 1 -> 10000 (stage 2), steps 9
    assert nodes["KSampler (Advanced) 1"]["inputs"]["steps"] == 9
    assert nodes["KSampler (Advanced) 1"]["inputs"]["start_at_step"] == 0
    assert nodes["KSampler (Advanced) 1"]["inputs"]["end_at_step"] == 1
    assert nodes["KSampler (Advanced) 2"]["inputs"]["steps"] == 9
    assert nodes["KSampler (Advanced) 2"]["inputs"]["start_at_step"] == 1
    assert nodes["KSampler (Advanced) 2"]["inputs"]["end_at_step"] == 10000
    # the technique is shared with Z-Image Turbo
    assert nodes["KSampler (Advanced) 1"]["inputs"]["sampler_name"] == "res_multistep"
    assert nodes["KSampler (Advanced) 2"]["inputs"]["sampler_name"] == "euler"


def test_flux2_variability_resolve_titles(fvwf):
    nodes = resolve_flux2_variability_workflow(fvwf)
    for t in [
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
    ]:
        assert t in nodes, f"missing node {t}"


def test_flux2_variability_build_defaults(fvwf):
    built, meta = build_variability_workflow(fvwf, family="flux2", prompt="hello")
    assert meta["family"] == "flux2"
    assert meta["steps"] == 7
    assert meta["timestep_threshold"] == 0.13
    assert meta["divisible_by"] == 16
    assert meta["workflow"] == "flux2_var.json"
    nodes = resolve_flux2_variability_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "flux-2-klein-9b-nvfp4.safetensors"
    assert nodes["Load CLIP"]["inputs"]["clip_name"] == "qwen3_8b_nvfp4.safetensors"
    assert nodes["Load CLIP"]["inputs"]["type"] == "flux2"
    assert nodes["Load VAE"]["inputs"]["vae_name"] == "flux2-vae-small-bf16.safetensors"
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    assert nodes["ConditioningTimestepThreshold"]["inputs"]["value"] == 0.13
    assert nodes["Prompt here"]["inputs"]["text"] == "hello"
    assert nodes["Flux2Scheduler"]["inputs"]["steps"] == 7
    assert nodes["SplitSigmas"]["inputs"]["step"] == 1
    assert nodes["KSamplerSelect 1"]["inputs"]["sampler_name"] == "res_multistep"
    assert nodes["KSamplerSelect 2"]["inputs"]["sampler_name"] == "euler"
    assert nodes["CFGGuider 1"]["inputs"]["cfg"] == 1
    assert nodes["CFGGuider 2"]["inputs"]["cfg"] == 1
    assert 0 <= nodes["RandomNoise"]["inputs"]["noise_seed"] <= RANDOM_NOISE_SEED_MAX

    # One schedule split at step 1: high -> stage 1, low -> stage 2, and
    # stage 2 continues from stage 1's latent with no new noise.
    split_id, _ = _common.resolve_node(built, "SplitSigmas")
    stage1_id, _ = _common.resolve_node(built, "SamplerCustomAdvanced 1")
    stage2_id, _ = _common.resolve_node(built, "SamplerCustomAdvanced 2")
    disable_id, _ = _common.resolve_node(built, "DisableNoise")
    assert built[stage1_id]["inputs"]["sigmas"] == [split_id, 0]
    assert built[stage2_id]["inputs"]["sigmas"] == [split_id, 1]
    assert built[stage2_id]["inputs"]["noise"] == [disable_id, 0]
    assert built[stage2_id]["inputs"]["latent_image"] == [stage1_id, 0]


def test_flux2_variability_explicit_params(fvwf):
    built, meta = build_variability_workflow(
        fvwf,
        family="flux2",
        prompt="hi",
        aspect_ratio="16:9",
        megapixel=2.0,
        steps=12,
        seed=42,
    )
    assert (meta["reduced_w"], meta["reduced_h"]) == (16, 9)
    nodes = resolve_flux2_variability_workflow(built)
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "9"
    assert nodes["Flux2Scheduler"]["inputs"]["steps"] == 12
    assert nodes["SplitSigmas"]["inputs"]["step"] == 1
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 42


def test_flux2_variability_model_lora_and_conditioning(fvwf):
    built, _ = build_variability_workflow(
        fvwf,
        family="flux2",
        prompt="hi",
        model="my-custom.safetensors",
        lora_config='[{"name": "flux2/foo.safetensors", "strength": 0.8}]',
        initial_conditioning="  blurry  ",
    )
    nodes = resolve_flux2_variability_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "my-custom.safetensors"
    assert nodes["Initial conditioning"]["inputs"]["text"] == "blurry"
    loader = nodes["Power Lora Loader (rgthree)"]["inputs"]
    # The workflow only defines lora_2; apply_loras must fill it.
    assert loader["lora_2"]["on"] is True
    assert loader["lora_2"]["lora"] == "flux2/foo.safetensors"
    assert loader["lora_2"]["strength"] == 0.8


def test_flux2_variability_validations(fvwf):
    with pytest.raises(GenerateError):
        build_variability_workflow(fvwf, family="flux2", prompt="hi", steps=1)
    with pytest.raises(GenerateError):
        build_variability_workflow(fvwf, family="flux2", prompt="   ")


def test_flux2_variability_preserves_uint64_seed(fvwf):
    # RandomNoise.noise_seed accepts uint64; the Generate seed must not be
    # clamped to uint32 for this flow.
    seed = 99910461318452
    built, meta = build_variability_workflow(fvwf, family="flux2", prompt="hi", seed=seed)
    nodes = resolve_flux2_variability_workflow(built)
    assert meta["seed"] == seed
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == seed


def test_flux2_variability_deep_copy_not_mutating_source(fvwf):
    built, _ = build_variability_workflow(fvwf, family="flux2", prompt="hi", steps=12, seed=7)
    assert fvwf["100"]["inputs"]["steps"] == 8
    assert fvwf["103"]["inputs"]["noise_seed"] == 0
    assert built["100"]["inputs"]["steps"] == 12
    assert built["103"]["inputs"]["noise_seed"] == 7


def test_variability_family_configs_cover_supported_families():
    assert set(VARIABILITY_CONFIGS) == {"zimage", "krea2", "flux2", "qwen21", "moss"}
    assert set(VARIABILITY_FAMILIES) == set(VARIABILITY_CONFIGS)
    assert VARIABILITY_FAMILY in VARIABILITY_CONFIGS


def test_family_configs_single_source():
    assert set(FAMILY_CONFIGS) == set(MODEL_CONFIGS)
    # Only the families with a two-stage technique have variability configs.
    assert set(VARIABILITY_CONFIGS) == {
        family for family, cfg in FAMILY_CONFIGS.items() if "variability" in cfg
    }
    assert set(VARIABILITY_CONFIGS) == set(VARIABILITY_WORKFLOW_FILES)
    assert FAMILY_OPTIONS == list(FAMILY_CONFIGS)

    for family, cfg in FAMILY_CONFIGS.items():
        # "model" is the family's default base model file
        assert (
            MODEL_CONFIGS[family]["model"]
            == cfg["base_models"][cfg["default_base_model"]]["file"]
        )
        assert MODEL_CONFIGS[family]["text_encoder"] == cfg["text_encoder"]
        assert MODEL_CONFIGS[family]["vae"] == cfg["vae"]
        assert MODEL_CONFIGS[family]["clip_type"] == cfg["clip_type"]
        for key, value in cfg["standard"].items():
            assert MODEL_CONFIGS[family][key] == value
        for key, value in cfg.get("variability", {}).items():
            if key == "workflow":
                assert VARIABILITY_WORKFLOW_FILES[family] == value
            else:
                assert VARIABILITY_CONFIGS[family][key] == value


def test_family_default_steps():
    """Standard-mode defaults per family, and the separate variability budget."""
    assert {f: MODEL_CONFIGS[f]["steps"] for f in MODEL_CONFIGS} == {
        "zimage": 9,
        "krea2": 8,
        "flux2": 6,
        "qwen21": 8,
        "moss": 8,
    }
    assert {f: VARIABILITY_CONFIGS[f]["steps"] for f in VARIABILITY_CONFIGS} == {
        "zimage": 10,
        "krea2": 9,
        "flux2": 7,
        "qwen21": 9,
        "moss": 9,
    }
    # fixed_steps marks the families whose sigma schedule pins the count
    assert {f for f in MODEL_CONFIGS if MODEL_CONFIGS[f]["fixed_steps"]} == {"qwen21"}


def test_variability_explicit_params(vwf):
    built, meta = build_variability_workflow(
        vwf, prompt="hi", aspect_ratio="16:9", megapixel=2.0, steps=12, seed=42
    )
    assert (meta["reduced_w"], meta["reduced_h"]) == (16, 9)
    nodes = resolve_variability_workflow(built)
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "9"
    assert nodes["KSampler (Advanced) 1"]["inputs"]["steps"] == 12
    assert nodes["KSampler (Advanced) 2"]["inputs"]["steps"] == 12
    assert nodes["KSampler (Advanced) 1"]["inputs"]["noise_seed"] == 42
    assert nodes["KSampler (Advanced) 2"]["inputs"]["noise_seed"] == 0


def test_variability_model_override_and_loras(vwf):
    built, _ = build_variability_workflow(
        vwf,
        prompt="hi",
        model="my-custom.safetensors",
        lora_config='[{"name": "zit/foo.safetensors", "strength": 0.8}]',
    )
    nodes = resolve_variability_workflow(built)
    assert nodes["Load Diffusion Model"]["inputs"]["unet_name"] == "my-custom.safetensors"
    loader = nodes["Power Lora Loader (rgthree)"]["inputs"]
    assert loader["lora_1"]["on"] is True
    assert loader["lora_1"]["lora"] == "zit/foo.safetensors"
    assert loader["lora_1"]["strength"] == 0.8


def test_variability_initial_conditioning(vwf):
    # Default: the workflow's original empty conditioning ("").
    built, _ = build_variability_workflow(vwf, prompt="hi")
    assert resolve_variability_workflow(built)["Initial conditioning"]["inputs"]["text"] == ""
    # The advanced "Initial conditioning" field overrides it (stripped).
    built2, _ = build_variability_workflow(vwf, prompt="hi", initial_conditioning="  blurry  ")
    assert resolve_variability_workflow(built2)["Initial conditioning"]["inputs"]["text"] == "blurry"


def test_variability_rejects_other_families(vwf):
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, family="nope", prompt="hi")
    with pytest.raises(GenerateError):
        load_variability_workflow("nope")


def test_variability_validations(vwf):
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, prompt="   ")
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, prompt="hi", steps=99)
    # 1 step would leave the second sampler with nothing to run
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, prompt="hi", steps=1)
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, prompt="hi", megapixel=5.0)
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, prompt="hi", aspect_ratio="bogus")
    with pytest.raises(GenerateError):
        build_variability_workflow(vwf, prompt="hi", model="../evil.json")


def test_variability_deep_copy_not_mutating_source(vwf):
    built, _ = build_variability_workflow(vwf, prompt="hi", steps=12, seed=7)
    assert vwf["75"]["inputs"]["steps"] == 10
    assert vwf["75"]["inputs"]["noise_seed"] == 0
    assert vwf["90:93"]["inputs"]["value"] == 0.105
    assert built["75"]["inputs"]["steps"] == 12
    assert built["75"]["inputs"]["noise_seed"] == 7


def test_variability_krea2_not_mutating_source(vwf):
    built, _ = build_variability_workflow(vwf, family="krea2", prompt="hi")
    assert vwf["90:93"]["inputs"]["value"] == 0.105
    assert vwf["89"]["inputs"]["clip_name"] == "qwen3_4b_int8_convrot_fp16emixed.safetensors"
    assert built["90:93"]["inputs"]["value"] == 0.112
    assert built["89"]["inputs"]["clip_name"] == "qwen3_vl_4b_mxfp8.safetensors"


# --------------------------------------------------------------------------- #
# Qwen Image 2.1 / Chatrlabs Omni (qwen_image_21.json) — one graph for both
# modes; the sigma schedule pins the step count.
# --------------------------------------------------------------------------- #
@pytest.fixture
def qwf():
    return load_qwen21_workflow()


def _qwen21_switches(workflow: dict) -> list[dict]:
    """Both routing switches (model + sigma source), by class -- not by id."""
    return [
        n for n in workflow.values()
        if isinstance(n, dict) and n.get("class_type") == "ImpactSwitch"
    ]


def _qwen21_lora_node(workflow: dict) -> dict:
    """The single ``LoraLoaderModelOnly`` (the Omni branch's turbo LoRA)."""
    loras = [
        n for n in workflow.values()
        if isinstance(n, dict) and n.get("class_type") == "LoraLoaderModelOnly"
    ]
    assert len(loras) == 1, "expected exactly one LoRA loader"
    return loras[0]


def _qwen21_steps_plus_one(workflow: dict) -> dict:
    """The ``Math Int`` that adds 1 to ``Base steps`` (variability count)."""
    base = resolve_qwen21_workflow(workflow)["Base steps"]
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") != "easy mathInt":
            continue
        source = node["inputs"].get("a")
        if isinstance(source, (list, tuple)) and source and workflow.get(str(source[0])) is base:
            return node
    raise AssertionError("Math Int (+1) fed by Base steps not found")


def test_qwen21_resolve_titles(qwf):
    nodes = resolve_qwen21_workflow(qwf)
    for t in [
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
    ]:
        assert t in nodes, f"missing node {t}"


def test_qwen21_family_configs():
    """One family, two base models: the checkpoint choice lives inside it."""
    cfg = FAMILY_CONFIGS[QWEN21_FAMILY]
    assert FAMILY_BASE_MODELS[QWEN21_FAMILY] == ["Qwen Image 2.1", "Uncensored Omni"]
    assert DEFAULT_BASE_MODELS[QWEN21_FAMILY] == "Qwen Image 2.1"
    assert cfg["clip_type"] == "qwen_image"
    assert cfg["text_encoder"] == "qwen3_vl_8b_nvfp4.safetensors"
    assert cfg["vae"] == "texture_fix_vae_for_qwen_image_2.1_bf16.safetensors"
    # The step count is pinned: 8 standard, 9 with variability, and the graph
    # derives the second one (Base steps + 1) from the first.
    assert cfg["standard"]["steps"] == 8
    assert cfg["standard"]["fixed_steps"] is True
    assert cfg["variability"]["steps"] == cfg["standard"]["steps"] + 1
    assert cfg["variability"]["divisible_by"] == cfg["standard"]["vae_scale_factor"]
    # Each checkpoint names the Combo option that switches its model branch
    # AND its sigma source.
    combos = {
        name: (entry["combo_index"], entry["combo_choice"])
        for name, entry in cfg["base_models"].items()
    }
    assert combos == {
        "Qwen Image 2.1": (0, "Qwen Image 2.1"),
        "Uncensored Omni": (1, "Uncensored Omni"),
    }


def test_family_base_models_are_well_formed():
    """Every family declares its checkpoints; a file belongs to one family."""
    seen: dict[str, str] = {}
    for family, cfg in FAMILY_CONFIGS.items():
        models = cfg["base_models"]
        assert models, f"{family} has no base models"
        assert cfg["default_base_model"] in models, family
        assert FAMILY_BASE_MODELS[family] == list(models)
        for name, entry in models.items():
            assert entry["file"].endswith(".safetensors"), (family, name)
            assert entry["file"] not in seen, f"{entry['file']} also in {seen.get(entry['file'])}"
            seen[entry["file"]] = family
            # The combo fields travel together (qwen_image_21 only).
            assert ("combo_index" in entry) == ("combo_choice" in entry)


def test_family_model_files_are_the_declared_checkpoints():
    assert family_model_files("qwen21") == [
        "qwen_image_2.1_turbo_int8_convrot.safetensors",
        "qwen-image-2.1-step90000-INT8-ConvRot.safetensors",
    ]
    assert family_model_files("zimage") == ["z_image_turbo_int8_convrot.safetensors"]
    with pytest.raises(GenerateError):
        family_model_files("nope")


def test_installed_family_models_is_exact_membership():
    """Only declared files count: no pattern/prefix guessing."""
    available = [
        "z_image_turbo_int8_convrot.safetensors",
        "z_image_turbo_int8_convrot-v2.safetensors",       # looks similar, is NOT it
        "krea2_turbo_mixed_nvfp4.safetensors",
        "Krea-2-Turbo-w4a8.safetensors",
        "flux-2-klein-9b-nvfp4.safetensors",
        "Flux2-Klein-9B-w4a8.safetensors",
        "flux3_image_klein_sd_MXFP8.safetensors",  # another family entirely
        "qwen_image_2.1_turbo_int8_convrot.safetensors",
        "kromoss_int8_convrot.safetensors",
    ]
    z = installed_family_models("zimage", available)
    assert z == {
        "models": ["z_image_turbo_int8_convrot.safetensors"],
        "default": "z_image_turbo_int8_convrot.safetensors",
        "missing": [],
    }
    q = installed_family_models("qwen21", available)
    assert q["models"] == ["qwen_image_2.1_turbo_int8_convrot.safetensors"]
    # Declared but not installed -> reported, not silently substituted.
    assert q["missing"] == ["qwen-image-2.1-step90000-INT8-ConvRot.safetensors"]
    assert q["default"] == "qwen_image_2.1_turbo_int8_convrot.safetensors"
    assert installed_family_models("krea2", available) == {
        "models": [
            "krea2_turbo_mixed_nvfp4.safetensors",
            "Krea-2-Turbo-w4a8.safetensors",
        ],
        "default": "krea2_turbo_mixed_nvfp4.safetensors",
        "missing": [],
    }
    f = installed_family_models("flux2", available)
    assert f["models"] == [
        "flux-2-klein-9b-nvfp4.safetensors",
        "Flux2-Klein-9B-w4a8.safetensors",
    ]
    assert f["missing"] == []
    assert installed_family_models("krea2", []) == {
        "models": [],
        "default": "krea2_turbo_mixed_nvfp4.safetensors",
        "missing": [
            "krea2_turbo_mixed_nvfp4.safetensors",
            "Krea-2-Turbo-w4a8.safetensors",
        ],
    }
    with pytest.raises(GenerateError):
        installed_family_models("nope", available)


def test_resolve_base_model_by_name_file_and_default():
    # "" -> family default
    assert resolve_base_model("qwen21")[0] == "Qwen Image 2.1"
    assert resolve_base_model("krea2")[0] == "Krea 2"
    # by display name
    assert resolve_base_model("qwen21", "Uncensored Omni")[1]["combo_index"] == 1
    # by file name (what the older `model` override carries)
    name, entry = resolve_base_model(
        "qwen21", "qwen-image-2.1-step90000-INT8-ConvRot.safetensors"
    )
    assert (name, entry["combo_index"]) == ("Uncensored Omni", 1)
    with pytest.raises(GenerateError):
        resolve_base_model("qwen21", "krea2_turbo_mixed_nvfp4.safetensors")
    with pytest.raises(GenerateError):
        resolve_base_model("nope", "")
    # Cross-family files are rejected by the builders too.
    with pytest.raises(GenerateError):
        build_qwen21_workflow(
            load_qwen21_workflow(), base_model="krea2_turbo_mixed_nvfp4.safetensors", prompt="x"
        )
    with pytest.raises(GenerateError):
        build_workflow(
            load_workflow(), family="krea2",
            base_model="qwen_image_2.1_turbo_int8_convrot.safetensors", prompt="x",
        )


def test_qwen21_build_standard(qwf):
    built, meta = build_qwen21_workflow(qwf, prompt="hello", seed=5)
    assert meta["base_model"] == "Qwen Image 2.1"
    assert meta["variability"] is False
    assert meta["steps"] == 8
    assert meta["fixed_steps"] is True
    assert meta["workflow"] == "qwen_image_21.json"
    assert meta["model"] == "qwen_image_2.1_turbo_int8_convrot.safetensors"
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Custom Combo"]["inputs"]["index"] == 0
    assert nodes["Custom Combo"]["inputs"]["choice"] == "Qwen Image 2.1"
    assert nodes["Qwen Image 2.1 Model"]["inputs"]["unet_name"] == meta["model"]
    # The other branch keeps its own checkpoint: the override never leaks.
    assert nodes["Chatrlabs Omni Model"]["inputs"]["unet_name"] == (
        "qwen-image-2.1-step90000-INT8-ConvRot.safetensors"
    )
    assert nodes["Load CLIP"]["inputs"]["clip_name"] == "qwen3_vl_8b_nvfp4.safetensors"
    assert nodes["Load CLIP"]["inputs"]["type"] == "qwen_image"
    assert nodes["Prompt"]["inputs"]["value"] == "hello"
    assert nodes["Base steps"]["inputs"]["int"] == 8
    assert nodes["Increase randomness"]["inputs"]["value"] is False
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 5
    assert nodes["ConditioningTimestepThreshold"]["inputs"]["value"] == 0.11
    assert nodes["Flux Resolution Calc"]["inputs"]["megapixel"] == "1.0"
    assert nodes["Flux Resolution Calc"]["inputs"]["divisible_by"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "2"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "3"


def test_qwen21_uncensored_omni_checkpoint(qwf):
    built, meta = build_qwen21_workflow(qwf, base_model="Uncensored Omni", prompt="hi", seed=1)
    assert meta["base_model"] == "Uncensored Omni"
    assert meta["model"] == "qwen-image-2.1-step90000-INT8-ConvRot.safetensors"
    assert meta["branch"] == "Chatrlabs Omni Model"
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Custom Combo"]["inputs"]["index"] == 1
    assert nodes["Custom Combo"]["inputs"]["choice"] == "Uncensored Omni"
    assert nodes["Qwen Image 2.1 Model"]["inputs"]["unet_name"] == (
        "qwen_image_2.1_turbo_int8_convrot.safetensors"
    )
    # The Omni turbo LoRA stays wired on its branch.
    assert _qwen21_lora_node(built)["inputs"]["lora_name"] == (
        "qwen21/chatrlabs-omni-turbo-8step-fp32.safetensors"
    )


@pytest.mark.parametrize("base_model", ["Qwen Image 2.1", "Uncensored Omni"])
def test_qwen21_variability(qwf, base_model):
    built, meta = build_qwen21_workflow(
        qwf, base_model=base_model, variability=True, prompt="hi", seed=9
    )
    assert meta["variability"] is True
    assert meta["steps"] == 9
    nodes = resolve_qwen21_workflow(built)
    # The toggle is a node input, and Base steps stays at the STANDARD count:
    # the graph's mathInt derives the variability count (base + 1).
    assert nodes["Increase randomness"]["inputs"]["value"] is True
    assert nodes["Base steps"]["inputs"]["int"] == 8
    assert _qwen21_steps_plus_one(built)["inputs"]["b"] == 1
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 9


def test_qwen21_steps_parameter_is_ignored(qwf):
    """The sigma schedule pins the count, so the UI value is discarded."""
    built, meta = build_qwen21_workflow(qwf, prompt="hi", steps=23)
    assert meta["steps"] == 8
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Base steps"]["inputs"]["int"] == 8
    built, meta = build_qwen21_workflow(
        qwf, variability=True, prompt="hi", steps=23
    )
    assert meta["steps"] == 9
    assert resolve_qwen21_workflow(built)["Base steps"]["inputs"]["int"] == 8


def test_qwen21_model_override_targets_active_branch(qwf):
    built, meta = build_qwen21_workflow(
        qwf, base_model="Uncensored Omni", prompt="hi", model="custom-mxfp8.safetensors"
    )
    assert meta["model"] == "custom-mxfp8.safetensors"
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Chatrlabs Omni Model"]["inputs"]["unet_name"] == "custom-mxfp8.safetensors"
    assert nodes["Qwen Image 2.1 Model"]["inputs"]["unet_name"] == (
        "qwen_image_2.1_turbo_int8_convrot.safetensors"
    )


def test_qwen21_conditioning_and_loras(qwf):
    built, _ = build_qwen21_workflow(
        qwf,
        family="qwen21",
        variability=True,
        prompt="hello",
        initial_conditioning="  blurry  ",
        lora_config='[{"name": "qwen21/style.safetensors", "strength": 0.6}]',
    )
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Initial conditioning"]["inputs"]["text"] == "blurry"
    slot = nodes["Power Lora Loader (rgthree)"]["inputs"]["lora_1"]
    assert slot["lora"] == "qwen21/style.safetensors"
    assert slot["strength"] == 0.6
    assert slot["on"] is True


def test_qwen21_aspect_ratio_and_megapixel(qwf):
    built, meta = build_qwen21_workflow(
        qwf, prompt="hi", aspect_ratio="16:9", megapixel=2.0
    )
    assert (meta["reduced_w"], meta["reduced_h"]) == (16, 9)
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Aspect ratio"]["inputs"]["string_a"] == "16"
    assert nodes["Aspect ratio"]["inputs"]["string_b"] == "9"
    assert nodes["Flux Resolution Calc"]["inputs"]["megapixel"] == "2.0"
    # custom_ratio must stay on: the label alone would ignore the W:H link.
    assert nodes["Flux Resolution Calc"]["inputs"]["custom_ratio"] is True


def test_qwen21_validation(qwf):
    # qwen21 is the builder default, so no family = the default base model
    built, meta = build_qwen21_workflow(qwf, prompt="hi")
    assert meta["family"] == "qwen21"
    with pytest.raises(GenerateError):
        build_qwen21_workflow(qwf, family="zimage", prompt="hi")  # only qwen21
    with pytest.raises(GenerateError):
        build_qwen21_workflow(qwf, base_model="Uncensored Omni 2", prompt="hi")
    with pytest.raises(GenerateError):
        build_qwen21_workflow(qwf, prompt="   ")
    with pytest.raises(GenerateError):
        build_qwen21_workflow(qwf, prompt="hi", megapixel=5.0)
    with pytest.raises(GenerateError):
        build_qwen21_workflow(qwf, prompt="hi", aspect_ratio="bogus")
    with pytest.raises(GenerateError):
        build_qwen21_workflow(qwf, prompt="hi", model="../evil.json")


def test_qwen21_standard_builder_rejects_qwen_families(qwf):
    from tools.generate import build_workflow

    with pytest.raises(GenerateError, match="qwen_image_21.json"):
        build_workflow(qwf, family="qwen21", prompt="hi")


def test_qwen21_variability_builder_dispatches(qwf):
    """build_variability_workflow must route the Qwen families to its builder."""
    built, meta = build_variability_workflow(
        load_variability_workflow("qwen21"), family="qwen21", prompt="hi", seed=3
    )
    assert meta["variability"] is True
    assert meta["steps"] == 9
    assert meta["workflow"] == "qwen_image_21.json"
    assert meta["seed"] == 3
    assert resolve_qwen21_workflow(built)["RandomNoise"]["inputs"]["noise_seed"] == 3


def test_qwen21_deep_copy_not_mutating_source(qwf):
    built, _ = build_qwen21_workflow(
        qwf, base_model="Uncensored Omni", variability=True, prompt="hi", seed=7
    )
    source = resolve_qwen21_workflow(qwf)
    result = resolve_qwen21_workflow(built)
    assert source["Custom Combo"]["inputs"]["index"] == 0
    assert source["Custom Combo"]["inputs"]["choice"] == "Qwen Image 2.1"
    assert source["RandomNoise"]["inputs"]["noise_seed"] == 0
    assert source["Increase randomness"]["inputs"]["value"] is False
    assert source["Base steps"]["inputs"]["int"] == 8
    assert result["Custom Combo"]["inputs"]["index"] == 1
    assert result["Custom Combo"]["inputs"]["choice"] == "Uncensored Omni"
    assert result["RandomNoise"]["inputs"]["noise_seed"] == 7
    assert result["Increase randomness"]["inputs"]["value"] is True


def test_qwen21_switches_are_lazy_impact_switches(qwf):
    """Both routing switches must be Impact Pack's lazy ``ImpactSwitch``.

    ``TwoWaySwitch`` (ControlAltAI) evaluates BOTH inputs, so selecting Qwen
    Image 2.1 still loaded the Omni checkpoint and applied its turbo LoRA to
    a model the switch then discarded. ``ImpactSwitch`` (``GeneralSwitch``)
    declares every ``inputN`` as lazy and ``check_lazy_status`` requests only
    the selected one, so the inactive branch is never evaluated (ComfyUI
    still validates the files of the whole prompt).
    """
    switches = _qwen21_switches(qwf)
    assert len(switches) == 2
    assert not [
        n for n in qwf.values()
        if isinstance(n, dict) and n.get("class_type") == "TwoWaySwitch"
    ]
    combo = resolve_qwen21_workflow(qwf)["Custom Combo"]
    for switch in switches:
        inputs = switch["inputs"]
        # Dynamic at execution time (not select_on_prompt) ...
        assert inputs["sel_mode"] is False
        # ... and 1/2 from the Combo index + 1, never a literal.
        math_int = qwf[str(inputs["select"][0])]
        assert math_int["class_type"] == "easy mathInt"
        operand, index_link = math_int["inputs"]["a"], math_int["inputs"]["b"]
        assert (operand, index_link[1]) == (1, 1)
        assert qwf[str(index_link[0])] is combo
    # One switch routes the checkpoints, the other the sigma source.
    by_input = {qwf[s["inputs"]["input1"][0]]["class_type"]: s for s in switches}
    model_switch = by_input["UNETLoader"]
    assert qwf[model_switch["inputs"]["input2"][0]]["class_type"] == "LoraLoaderModelOnly"
    sigma_switch = by_input["ComfySwitchNode"]
    assert qwf[sigma_switch["inputs"]["input2"][0]]["class_type"] == "Qwen21Sigmas"
    # Distinct titles keep the graph readable and ``resolve_node`` unambiguous.
    assert {s["_meta"]["title"] for s in switches} == {
        "Qwen 2.1 / Chatrlabs Omni (model)",
        "Qwen 2.1 / Chatrlabs Omni (sigmas)",
    }


# --------------------------------------------------------------------------- #
# MOSS Image (moss_t2i.json) — own text-encoder selector; one graph for both
# modes, like qwen21 (the toggle is a node input and the step count is
# derived as Base steps + 1).
# --------------------------------------------------------------------------- #
@pytest.fixture
def mwf():
    return load_moss_workflow()


def _moss_steps_plus_one(workflow: dict) -> dict:
    """The ``Math Int`` that adds 1 to ``Base steps`` (variability count)."""
    base = resolve_moss_workflow(workflow)["Base steps"]
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") != "easy mathInt":
            continue
        source = node["inputs"].get("a")
        if isinstance(source, (list, tuple)) and source and workflow.get(str(source[0])) is base:
            return node
    raise AssertionError("Math Int (+1) fed by Base steps not found")


def test_moss_resolve_titles(mwf):
    nodes = resolve_moss_workflow(mwf)
    for t in [
        "Load Diffusion Model",
        "Load VAE",
        "Custom Combo",
        "Aspect ratio",
        "Flux Resolution Calc",
        "Input prompt",
        "Initial conditioning",
        "ConditioningTimestepThreshold",
        "Power Lora Loader (rgthree)",
        "Base steps",
        "Increase randomness",
        "RandomNoise",
        "Load CLIP (Qwen 3.5 9B)",
        "Load CLIP (Qwen 3.5 4B)",
        "Random Preview Image",
    ]:
        assert t in nodes, f"missing node {t}"


def test_moss_te_loader_titles(mwf):
    """Both encoders are Qwen 3.5; the loaders' titles say so."""
    titles = {
        node.get("_meta", {}).get("title")
        for node in mwf.values()
        if isinstance(node, dict)
    }
    assert {"Qwen 3.5 9B model", "Qwen 3.5 4B model"} <= titles
    # The old typo'd spelling is gone from the graph (still an accepted alias).
    assert "Qwen 3 4B model" not in titles


def test_moss_family_configs():
    cfg = FAMILY_CONFIGS[MOSS_FAMILY]
    assert cfg["clip_type"] == "moss_image"
    assert cfg["standard"]["steps"] == 8
    assert cfg["standard"]["fixed_steps"] is False
    # The graph derives the extra step, so the configured variability budget
    # is the TOTAL and the node receives one less (unlike qwen21, whose sigma
    # schedule pins the count).
    assert cfg["variability"]["steps"] == cfg["standard"]["steps"] + 1
    assert cfg["variability"]["workflow"] == "workflows/moss_t2i.json"
    assert cfg["variability"]["divisible_by"] == cfg["standard"]["vae_scale_factor"]
    assert cfg["text_encoders"]["Qwen 3.5 4B"]["combo_index"] == 1


def test_moss_standard_mode(mwf):
    built, meta = build_moss_workflow(mwf, prompt="hi", seed=5, steps=6)
    nodes = resolve_moss_workflow(built)
    assert meta["variability"] is False
    assert (meta["steps"], meta["base_steps"]) == (6, 6)
    assert nodes["Increase randomness"]["inputs"]["value"] is False
    assert nodes["Base steps"]["inputs"]["int"] == 6
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 5
    assert nodes["Input prompt"]["inputs"]["value"] == "hi"
    assert meta["model"] == "moss_image_sft_int8_convrot.safetensors"
    # The step count is NOT derived when the toggle is off.
    assert _moss_steps_plus_one(built)["inputs"]["b"] == 1


def test_moss_variability_mode(mwf):
    built, meta = build_moss_workflow(
        mwf, prompt="hi", seed=5, variability=True, initial_conditioning="  blur  "
    )
    nodes = resolve_moss_workflow(built)
    assert meta["variability"] is True
    assert meta["timestep_threshold"] == 0.11
    # Default budget of the mode: 9 total, written as Base steps 8.
    assert (meta["steps"], meta["base_steps"]) == (9, 8)
    assert nodes["Increase randomness"]["inputs"]["value"] is True
    assert nodes["Base steps"]["inputs"]["int"] == 8
    assert nodes["Input prompt"]["inputs"]["value"] == "hi"
    assert nodes["Initial conditioning"]["inputs"]["text"] == "blur"
    assert nodes["ConditioningTimestepThreshold"]["inputs"]["value"] == 0.11
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 5


def test_moss_variability_honours_steps(mwf):
    # The request's number is the TOTAL of both stages, so the node gets -1.
    built, meta = build_moss_workflow(mwf, prompt="hi", variability=True, steps=5)
    assert meta["steps"] == 5
    assert resolve_moss_workflow(built)["Base steps"]["inputs"]["int"] == 4


def test_moss_cfg_override_reaches_both_guiders(mwf):
    # MOSS is the only Generate family with a user-selectable CFG: both
    # guiders (standard and variability share the graph) must get the value.
    built, meta = build_moss_workflow(mwf, prompt="hi", cfg=3.5)
    nodes = resolve_moss_workflow(built)
    assert meta["cfg"] == 3.5
    assert nodes["CFG Guider 1"]["inputs"]["cfg"] == 3.5
    assert nodes["CFG Guider 2"]["inputs"]["cfg"] == 3.5
    # 0 is a VALID explicit value (no guidance), not "use the default".
    built, meta = build_moss_workflow(mwf, prompt="hi", cfg=0.0)
    assert meta["cfg"] == 0.0
    assert resolve_moss_workflow(built)["CFG Guider 1"]["inputs"]["cfg"] == 0.0


def test_moss_cfg_defaults_to_one_and_rejects_out_of_bounds(mwf):
    built, meta = build_moss_workflow(mwf, prompt="hi")
    assert meta["cfg"] == 1.0
    assert resolve_moss_workflow(built)["CFG Guider 2"]["inputs"]["cfg"] == 1.0
    for bad in (-0.1, 8.1, "nope"):
        with pytest.raises(GenerateError):
            build_moss_workflow(mwf, prompt="hi", cfg=bad)


def test_moss_variability_rejects_single_step(mwf):
    with pytest.raises(GenerateError):
        build_moss_workflow(mwf, prompt="hi", variability=True, steps=1)


def test_moss_variability_via_dispatch(mwf):
    built, meta = build_variability_workflow(mwf, family=MOSS_FAMILY, prompt="hi")
    assert meta["variability"] is True
    assert meta["workflow"] == "moss_t2i.json"
    assert resolve_moss_workflow(built)["Increase randomness"]["inputs"]["value"] is True


def test_moss_text_encoder_selection(mwf):
    built, meta = build_moss_workflow(mwf, prompt="hi", text_encoder="Qwen 3.5 9B")
    nodes = resolve_moss_workflow(built)
    assert meta["text_encoder_index"] == 0
    assert meta["text_encoder_file"] == "qwen35_9b_nvfp4_mxfp8.safetensors"
    assert nodes["Load CLIP (Qwen 3.5 9B)"]["inputs"]["clip_name"] == (
        "qwen35_9b_nvfp4_mxfp8.safetensors"
    )
    # The unselected branch keeps its own file (no leak).
    assert nodes["Load CLIP (Qwen 3.5 4B)"]["inputs"]["clip_name"] == (
        "qwen35_4b_int8_convrot.safetensors"
    )
    combo = nodes["Custom Combo"]["inputs"]
    assert (combo["index"], combo["choice"]) == (0, "Qwen 3.5 9B")
    with pytest.raises(GenerateError):
        build_moss_workflow(mwf, prompt="hi", text_encoder="qwen3_8b_nvfp4.safetensors")

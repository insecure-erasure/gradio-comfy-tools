"""Tests for tools.video — workflow injection (no server needed)."""

from __future__ import annotations

import pytest

from tools import _common
from tools.video import (
    DURATION_FRAGMENTS,
    DURATION_INDEX,
    MODEL_VERSIONS,
    VIDEO_MODEL_CONFIGS,
    VideoError,
    build_workflow,
    load_workflow,
    resolve_multi_workflow,
    resolve_workflow,
)


@pytest.fixture
def wf21():
    return load_workflow("wan21")


@pytest.fixture
def wf22():
    return load_workflow("wan22")


def _multi_nodes(built):
    return resolve_multi_workflow(built)


def test_model_versions():
    assert MODEL_VERSIONS == ["wan21", "wan22"]
    assert VIDEO_MODEL_CONFIGS["wan21"]["mode"] == "multi"
    assert "high" in VIDEO_MODEL_CONFIGS["wan22"]


def test_duration_mapping():
    assert DURATION_FRAGMENTS == {5: 1, 10: 2, 15: 3, 20: 4}
    assert DURATION_INDEX == {5: 0, 10: 1, 15: 2, 20: 3}


def test_resolve_multi_workflow(wf21):
    nodes = resolve_multi_workflow(wf21)
    for key in (
        "p1", "p2", "p3", "p4", "negative", "image", "seed",
        "clip_blend_index", "clip_anchor_strength", "clip_original_strength",
        "duration_index", "seam", "black_pad",
    ):
        assert key in nodes
    assert len(nodes["i2v"]) == 4
    assert len(nodes["samplers"]) == 4
    assert len(nodes["anchors"]) == 3
    assert len(nodes["tails"]) == 3
    assert len(nodes["crossfades"]) == 9


def test_resolve_workflow_wan22(wf22):
    nodes = resolve_workflow(wf22, is_dual=True)
    for t in ["unet high", "unet low", "ksampler high", "ksampler low", "lora high", "lora low"]:
        assert t in nodes


def test_build_multi_5s(wf21):
    built, meta = build_workflow(
        wf21,
        "wan21",
        image="ComfyUI_prev_00001_.png",
        prompt="a cat walks",
        prompts=["a cat walks"],
        duration=5,
        frames=81,
        steps=4,
        seed=9,
        crossfade=6,
        seam_mode="dissolve",
    )
    nodes = _multi_nodes(built)
    assert nodes["p1"]["inputs"]["text"] == "a cat walks"
    assert nodes["p2"]["inputs"]["text"] == ""
    assert nodes["p3"]["inputs"]["text"] == ""
    assert nodes["p4"]["inputs"]["text"] == ""
    assert nodes["image"]["inputs"]["image"] == "ComfyUI_prev_00001_.png"
    assert nodes["duration_index"]["inputs"]["value"] == 0
    assert nodes["seed"]["inputs"]["seed"] == 9
    assert all(n["inputs"]["length"] == 81 for n in nodes["i2v"])
    assert all(n["inputs"]["steps"] == 4 for n in nodes["samplers"])
    assert all(n["inputs"]["noise_seed"] == ["1024", 0] for n in nodes["samplers"])
    assert all(n["inputs"]["batch_index"] == 80 and n["inputs"]["length"] == 1 for n in nodes["anchors"])
    assert all(n["inputs"]["batch_index"] == 0 and n["inputs"]["length"] == 81 for n in nodes["tails"])
    assert all(
        n["inputs"]["transition_start_index"] == -6 and n["inputs"]["transitioning_frames"] == 6
        for n in nodes["crossfades"]
    )
    assert nodes["black_pad"]["inputs"]["batch_size"] == 6
    assert nodes["seam"]["inputs"]["value"] is False
    assert nodes["clip_blend_index"]["inputs"]["value"] == 0
    assert nodes["clip_anchor_strength"]["inputs"]["value"] == 0.5
    assert nodes["clip_original_strength"]["inputs"]["value"] == 0.5
    assert meta == {
        "model_version": "wan21",
        "mode": "multi",
        "duration": 5,
        "duration_index": 0,
        "fragments": 1,
        "frames": 81,
        "steps": 4,
        "crossfade": 6,
        "seam_mode": "dissolve",
        "clip_blend": False,
        "clip_blend_weight": 0.5,
        "prompts": ["a cat walks"],
        "seed": 9,
        "image": "ComfyUI_prev_00001_.png",
    }


def test_build_multi_clip_blend(wf21):
    built, meta = build_workflow(
        wf21,
        "wan21",
        image="a.png",
        prompts=["p1"],
        duration=5,
        clip_blend=True,
        clip_blend_weight=0.25,
    )
    nodes = _multi_nodes(built)
    assert nodes["clip_blend_index"]["inputs"]["value"] == 1
    assert nodes["clip_anchor_strength"]["inputs"]["value"] == 0.75
    assert nodes["clip_original_strength"]["inputs"]["value"] == 0.25
    assert meta["clip_blend"] is True
    assert meta["clip_blend_weight"] == 0.25

    for bad in (-0.1, 1.1):
        with pytest.raises(VideoError):
            build_workflow(
                wf21, "wan21", image="a.png", prompts=["p1"],
                duration=5, clip_blend_weight=bad,
            )


@pytest.mark.parametrize(
    "duration,prompts,index,fragments",
    [
        (10, ["p1", "p2"], 1, 2),
        (15, ["p1", "p2", "p3"], 2, 3),
        (20, ["p1", "p2", "p3", "p4"], 3, 4),
    ],
)
def test_build_multi_prompt_mapping(wf21, duration, prompts, index, fragments):
    built, meta = build_workflow(
        wf21, "wan21", image="a.png", prompts=prompts, duration=duration
    )
    nodes = _multi_nodes(built)
    for i, text in enumerate(prompts, start=1):
        assert nodes[f"p{i}"]["inputs"]["text"] == text
    for i in range(len(prompts) + 1, 5):
        assert nodes[f"p{i}"]["inputs"]["text"] == ""
    assert nodes["duration_index"]["inputs"]["value"] == index
    assert meta["fragments"] == fragments
    assert meta["prompts"] == prompts


def test_build_multi_requires_all_prompts(wf21):
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=10)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1", "p2"], duration=15)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1", "p2", "p3"], duration=20)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1", "  "], duration=10)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=[], duration=5)


def test_build_multi_frames_snap_and_injection(wf21):
    built, meta = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1", "p2"], duration=10, frames=100
    )
    nodes = _multi_nodes(built)
    assert meta["frames"] == 101  # nearest 4n+1
    assert all(n["inputs"]["length"] == 101 for n in nodes["i2v"])
    assert all(n["inputs"]["batch_index"] == 100 for n in nodes["anchors"])
    assert all(n["inputs"]["batch_index"] == 0 and n["inputs"]["length"] == 101 for n in nodes["tails"])


def test_build_multi_steps(wf21):
    built, meta = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1"], duration=5, steps=6
    )
    nodes = _multi_nodes(built)
    assert meta["steps"] == 6
    assert all(n["inputs"]["steps"] == 6 for n in nodes["samplers"])
    # 0 = workflow default (4)
    built0, meta0 = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1"], duration=5, steps=0
    )
    assert meta0["steps"] == 4
    assert all(n["inputs"]["steps"] == 4 for n in _multi_nodes(built0)["samplers"])


def test_build_multi_crossfade_and_seam(wf21):
    built, meta = build_workflow(
        wf21,
        "wan21",
        image="a.png",
        prompts=["p1", "p2"],
        duration=10,
        crossfade=4,
        seam_mode="black",
    )
    nodes = _multi_nodes(built)
    assert meta["crossfade"] == 4
    assert meta["seam_mode"] == "black"
    assert nodes["seam"]["inputs"]["value"] is True
    assert nodes["black_pad"]["inputs"]["batch_size"] == 4
    assert all(
        n["inputs"]["transition_start_index"] == -4 and n["inputs"]["transitioning_frames"] == 4
        for n in nodes["crossfades"]
    )


def test_build_multi_negative(wf21):
    built, _ = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1"], duration=5, negative_prompt="blurry"
    )
    nodes = _multi_nodes(built)
    assert nodes["negative"]["inputs"]["text"] == "blurry"
    # The workflow's default negative prompt is untouched.
    assert nodes["default_negative"]["inputs"]["text"]


def test_build_multi_one_seed_node(wf21):
    built, _ = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1", "p2", "p3", "p4"], duration=20, seed=123
    )
    nodes = _multi_nodes(built)
    assert nodes["seed"]["inputs"]["seed"] == 123
    assert all(n["inputs"]["noise_seed"] == ["1024", 0] for n in nodes["samplers"])


def test_build_multi_lora_and_diffusion(wf21):
    built, _ = build_workflow(
        wf21,
        "wan21",
        image="a.png",
        prompts=["p1"],
        duration=5,
        lora_config='[{"name": "lora.sft", "strength": 0.5}]',
        diffusion="Wan2.1-custom.safetensors",
    )
    nodes = _multi_nodes(built)
    assert nodes["lora"]["inputs"]["lora_1"]["lora"] == "lora.sft"
    assert nodes["lora"]["inputs"]["lora_1"]["strength"] == 0.5
    assert nodes["unet"]["inputs"]["unet_name"] == "Wan2.1-custom.safetensors"


def test_build_multi_validations(wf21):
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="", prompts=["p1"])
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=7)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=5, steps=3)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=5, steps=11)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=5, crossfade=0)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=5, crossfade=17)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=5, crossfade=81)
    with pytest.raises(VideoError):
        build_workflow(wf21, "wan21", image="a.png", prompts=["p1"], duration=5, seam_mode="nope")
    with pytest.raises(VideoError):
        build_workflow(wf21, "nope", image="a.png", prompts=["p1"])


def test_build_multi_seed_clamped(wf21):
    built, meta = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1"], duration=5, seed=10**18
    )
    assert meta["seed"] == _common.EASY_SEED_MAX
    assert _multi_nodes(built)["seed"]["inputs"]["seed"] == _common.EASY_SEED_MAX


def test_deep_copy_not_mutating_source(wf21):
    built, _ = build_workflow(
        wf21, "wan21", image="a.png", prompts=["p1"], duration=5, frames=100, steps=6
    )
    # The source workflow keeps its parameterised links...
    assert wf21["998"]["inputs"]["length"] == ["4000", 0]
    assert wf21["2065"]["inputs"]["batch_index"] == ["4001", 0]
    assert wf21["2066"]["inputs"]["length"] == ["4000", 0]
    # ...while the built copy receives literal values from the backend.
    assert built["998"]["inputs"]["length"] == 101
    assert built["2065"]["inputs"]["batch_index"] == 100
    assert built["2066"]["inputs"]["length"] == 101


# ── Wan 2.2 (dual high/low) ────────────────────────────────────────────────
def test_build_workflow_wan22_dual(wf22):
    built, meta = build_workflow(wf22, "wan22", image="a.png", prompt="x", frames=81, steps=5, seed=3)
    nodes = resolve_workflow(built, is_dual=True)
    # odd steps -> even (5 -> 6)
    assert nodes["ksampler high"]["inputs"]["steps"] == 6
    assert nodes["ksampler low"]["inputs"]["steps"] == 6
    assert nodes["ksampler high"]["inputs"]["start_at_step"] == 0
    assert nodes["ksampler high"]["inputs"]["end_at_step"] == 3
    assert nodes["ksampler low"]["inputs"]["start_at_step"] == 3
    assert nodes["ksampler low"]["inputs"]["end_at_step"] == 10000
    assert nodes["unet high"]["inputs"]["unet_name"] == "Wan2.2-I2V-A14B-Moe-Distill-Lightx2v-high-nvfp4.safetensors"
    assert nodes["unet low"]["inputs"]["unet_name"] == "Wan2.2-I2V-A14B-Moe-Distill-Lightx2v-low-nvfp4.safetensors"
    assert nodes["ksampler high"]["inputs"]["sampler_name"] == "heun"
    assert nodes["ksampler low"]["inputs"]["sampler_name"] == "euler"
    assert nodes["nag high"]["inputs"]["nag_scale"] == 11
    assert nodes["nag low"]["inputs"]["nag_scale"] == 11
    assert meta["steps"] == 6


def test_build_workflow_wan22_even_steps_unchanged(wf22):
    built, meta = build_workflow(wf22, "wan22", image="a.png", prompt="x", steps=4)
    nodes = resolve_workflow(built, is_dual=True)
    assert nodes["ksampler high"]["inputs"]["steps"] == 4
    assert nodes["ksampler high"]["inputs"]["end_at_step"] == 2
    assert nodes["ksampler low"]["inputs"]["start_at_step"] == 2
    assert meta["steps"] == 4


def test_build_workflow_wan22_frames_snap(wf22):
    built, meta = build_workflow(wf22, "wan22", image="a.png", prompt="x", frames=100)
    nodes = resolve_workflow(built, is_dual=True)
    assert nodes["WanImageToVideo"]["inputs"]["length"] == 101
    assert meta["frames"] == 101


def test_build_workflow_wan22_negative(wf22):
    built, _ = build_workflow(wf22, "wan22", image="a.png", prompt="x", negative_prompt="blurry")
    nodes = resolve_workflow(built, is_dual=True)
    assert nodes["Negative Prompt"]["inputs"]["text"] == "blurry"


def test_build_workflow_wan22_diffusion_override(wf22):
    built, _ = build_workflow(
        wf22,
        "wan22",
        image="a.png",
        prompt="x",
        diffusion='{"high": "Wan2.2-custom-high.safetensors", "low": "Wan2.2-custom-low.safetensors"}',
    )
    nodes = resolve_workflow(built, is_dual=True)
    assert nodes["unet high"]["inputs"]["unet_name"] == "Wan2.2-custom-high.safetensors"
    assert nodes["unet low"]["inputs"]["unet_name"] == "Wan2.2-custom-low.safetensors"
    built2, _ = build_workflow(wf22, "wan22", image="a.png", prompt="x", diffusion='{"low": "Wan2.2-only-low.safetensors"}')
    nodes2 = resolve_workflow(built2, is_dual=True)
    assert nodes2["unet high"]["inputs"]["unet_name"] == VIDEO_MODEL_CONFIGS["wan22"]["high"]["diffusion_model"]
    assert nodes2["unet low"]["inputs"]["unet_name"] == "Wan2.2-only-low.safetensors"
    with pytest.raises(VideoError):
        build_workflow(wf22, "wan22", image="a.png", prompt="x", diffusion="Wan2.2-single.safetensors")


def test_build_workflow_wan22_loras_per_path(wf22):
    built, _ = build_workflow(
        wf22,
        "wan22",
        image="a.png",
        prompt="x",
        lora_config='[{"name": "lora_high.sft", "path": "high"}, {"name": "lora_both.sft"}]',
    )
    nodes = resolve_workflow(built, is_dual=True)
    high_loader = nodes["lora high"]["inputs"]
    low_loader = nodes["lora low"]["inputs"]
    assert high_loader["lora_1"]["lora"] == "lora_high.sft"
    assert high_loader["lora_2"]["lora"] == "lora_both.sft"
    assert low_loader["lora_1"]["lora"] == "lora_both.sft"
    assert low_loader["lora_1"]["on"] is True
    assert "lora_2" not in low_loader


def test_build_workflow_wan22_validations(wf22):
    with pytest.raises(VideoError):
        build_workflow(wf22, "wan22", image="", prompt="x")
    with pytest.raises(VideoError):
        build_workflow(wf22, "wan22", image="a.png", prompt="   ")
    with pytest.raises(VideoError):
        build_workflow(wf22, "wan22", image="a.png", prompt="x", steps=99)
    with pytest.raises(VideoError):
        build_workflow(wf22, "nope", image="a.png", prompt="x")

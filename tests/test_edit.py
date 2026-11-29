"""Tests for tools.edit — workflow injection (no server needed)."""

from __future__ import annotations

import json

import pytest

from tools.edit import (
    RESTORE_MODE_TITLE,
    build_workflow,
    load_workflow,
    resolve_workflow,
    EditError,
)


@pytest.fixture
def wf():
    return load_workflow()


def _id_by_title(workflow: dict, title: str) -> str:
    """Node id of the UNIQUE node titled ``title`` (no hardcoded ids)."""
    ids = [k for k, n in workflow.items() if n.get("_meta", {}).get("title") == title]
    assert len(ids) == 1, f"title {title!r} is missing or not unique ({len(ids)})"
    return ids[0]


def _node_by_title(workflow: dict, title: str) -> dict:
    return workflow[_id_by_title(workflow, title)]


def _qwen21_lora_node(workflow: dict) -> dict:
    """The single ``LoraLoaderModelOnly`` (the Omni branch's turbo LoRA)."""
    loras = [
        n for n in workflow.values()
        if isinstance(n, dict) and n.get("class_type") == "LoraLoaderModelOnly"
    ]
    assert len(loras) == 1, "expected exactly one LoRA loader"
    return loras[0]


def _qwen21_switches(workflow: dict) -> list[dict]:
    """Both routing switches (model + sigma source), by class."""
    return [
        n for n in workflow.values()
        if isinstance(n, dict) and n.get("class_type") == "ImpactSwitch"
    ]


def test_resolve_workflow_all_titles_present(wf):
    nodes = resolve_workflow(wf)
    for t in ["Load Image (URL/Path)", "Prompt", "RandomNoise", "Flux2Scheduler", "Power Lora Loader (rgthree)", "Color Match"]:
        assert t in nodes


def test_build_workflow_edit_filename(wf):
    built, meta = build_workflow(
        wf, image="ComfyUI_prev_00001_.png", mode="edit", prompt="make it green", steps=8, seed=5
    )
    nodes = resolve_workflow(built)
    img = nodes["Load Image (URL/Path)"]["inputs"]
    assert img["source"] == "temp"
    assert img["image"] == "ComfyUI_prev_00001_.png"
    assert nodes["Prompt"]["inputs"]["value"] == "make it green"
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 5
    assert nodes["Flux2Scheduler"]["inputs"]["steps"] == 8
    assert meta["mode"] == "edit"
    assert meta["restore_lora"] is False


def test_build_workflow_preserves_uint64_seed(wf):
    # RandomNoise.noise_seed accepts uint64; Edit must not clamp to uint32.
    seed = 99910461318452
    built, meta = build_workflow(
        wf, image="ComfyUI_prev_00001_.png", mode="edit", prompt="x", seed=seed
    )
    assert resolve_workflow(built)["RandomNoise"]["inputs"]["noise_seed"] == seed
    assert meta["seed"] == seed


def test_build_workflow_edit_url(wf):
    built, _ = build_workflow(
        wf, image="https://example.com/img.png", mode="edit", prompt="x"
    )
    nodes = resolve_workflow(built)
    img = nodes["Load Image (URL/Path)"]["inputs"]
    assert img["source"] == "url"
    assert img["url"] == "https://example.com/img.png"
    assert "image" not in img
    assert "Choose file to upload" not in img


def test_build_workflow_steps_default(wf):
    built, meta = build_workflow(wf, image="ComfyUI_prev_00001_.png", prompt="x", steps=0)
    nodes = resolve_workflow(built)
    # steps 0 = keep workflow default (6)
    assert nodes["Flux2Scheduler"]["inputs"]["steps"] == 6
    assert meta["steps"] == 0


def _restore_text(built: dict, concat_id: str, prefix_id: str) -> str:
    """What the graph composes for restore mode (prefix + delim + prompt)."""
    return built[prefix_id]["inputs"]["value"] + built[concat_id]["inputs"]["delimiter"]


def test_build_workflow_restore(wf):
    built, meta = build_workflow(wf, image="ComfyUI_prev_00001_.png", mode="restore")
    nodes = resolve_workflow(built)
    # restoration prompt prefix
    # The backend only flips the boolean; the graph holds the restore text.
    assert nodes["Prompt"]["inputs"]["value"] == ""
    assert nodes[RESTORE_MODE_TITLE]["inputs"]["value"] is True
    assert nodes["Restore prompt"]["inputs"]["value"].startswith("restore the image quality")
    # The restore LoRA lives in its OWN Power Lora Loader in the graph (slots
    # are dynamic dicts: a stale name can never fail prompt validation), and
    # the user's loader stays untouched.
    user_loader = nodes["Power Lora Loader (rgthree)"]["inputs"]
    assert user_loader["lora_1"]["on"] is False
    restore = nodes["Restore LoRA"]["inputs"]
    assert nodes["Restore LoRA"]["class_type"] == "Power Lora Loader (rgthree)"
    assert restore["lora_1"] == {
        "on": True,
        "lora": "flux2/Flux2-Klein-Image-RestoreV1.safetensors",
        "strength": 1,
    }
    assert restore["model"] == ["231", 0]
    assert nodes["Model selector"]["inputs"]["switch"] == ["259", 0]
    assert nodes["Model selector"]["inputs"]["on_true"] == ["261", 0]
    assert built["234"]["inputs"]["model"] == ["262", 0]
    assert meta["restore_lora"] is True


def test_build_workflow_restore_with_prompt(wf):
    built, _ = build_workflow(wf, image="ComfyUI_prev_00001_.png", mode="restore", prompt="keep the colors")
    nodes = resolve_workflow(built)
    # The user's text goes into Prompt; the graph joins its own restore text.
    assert nodes["Prompt"]["inputs"]["value"] == "keep the colors"
    assert nodes[RESTORE_MODE_TITLE]["inputs"]["value"] is True
    assert nodes["Restore prompt"]["inputs"]["value"].startswith("restore the image quality")


def test_build_workflow_restore_keeps_only_the_user_loras(wf):
    built, _ = build_workflow(
        wf,
        image="ComfyUI_prev_00001_.png",
        mode="restore",
        lora_config='["user1.sft"]',
    )
    loader = resolve_workflow(built)["Power Lora Loader (rgthree)"]["inputs"]
    assert loader["lora_1"]["lora"] == "user1.sft"
    assert loader["lora_1"]["on"] is True
    # No extra slot for the restore LoRA: it lives in the graph now.
    assert loader["lora_2"]["on"] is False
    assert loader["lora_2"]["lora"] == ""


def test_build_workflow_color_match_strength(wf):
    built, meta = build_workflow(wf, image="a.png", prompt="x", color_match=0.75)
    assert resolve_workflow(built)["Color Match"]["inputs"]["strength"] == 0.75
    assert meta["color_match"] == 0.75


def test_build_workflow_color_match_wiring(wf):
    built, _ = build_workflow(wf, image="a.png", prompt="x", color_match=0.5)
    cm_id = next(nid for nid, n in built.items()
                 if n.get("_meta", {}).get("title") == "Color Match")
    cm = built[cm_id]["inputs"]
    assert cm["image_ref"] == ["245", 0]      # original source
    assert cm["image_target"] == ["222", 0]   # VAE Decode
    assert built["217"]["inputs"]["images"] == [cm_id, 0]  # output node


def test_build_workflow_color_match_default_keeps_workflow_value(wf):
    built, meta = build_workflow(wf, image="a.png", prompt="x")
    # Workflow default is 0.0 (no-op) so API clients that omit the parameter
    # keep the previous behaviour.
    assert resolve_workflow(built)["Color Match"]["inputs"]["strength"] == 0.0
    assert meta["color_match"] is None


def test_build_workflow_color_match_accepts_numeric_string(wf):
    built, _ = build_workflow(wf, image="a.png", prompt="x", color_match="0.25")
    assert resolve_workflow(built)["Color Match"]["inputs"]["strength"] == 0.25


def test_build_workflow_color_match_validations(wf):
    for bad in (-0.1, 1.1, "nope", True):
        with pytest.raises(EditError):
            build_workflow(wf, image="a.png", prompt="x", color_match=bad)


def test_build_workflow_validations(wf):
    with pytest.raises(EditError):
        build_workflow(wf, image="", prompt="x")
    with pytest.raises(EditError):
        build_workflow(wf, image="a.png", mode="bogus")
    with pytest.raises(EditError):
        build_workflow(wf, image="a.png", prompt="x", steps=99)


def test_deep_copy_not_mutating_source(wf):
    built, _ = build_workflow(wf, image="ComfyUI_prev_00001_.png", prompt="x", seed=3, steps=9)
    src = resolve_workflow(wf)
    assert src["RandomNoise"]["inputs"]["noise_seed"] == 1100351992931438  # original untouched
    assert src["Flux2Scheduler"]["inputs"]["steps"] == 6
    assert src["Color Match"]["inputs"]["strength"] == 0.0
    assert resolve_workflow(built)["RandomNoise"]["inputs"]["noise_seed"] == 3
    assert resolve_workflow(built)["Flux2Scheduler"]["inputs"]["steps"] == 9


# --------------------------------------------------------------------------- #
# Qwen Image 2.1 edit (qwen_image_21_edit.json)
# --------------------------------------------------------------------------- #
@pytest.fixture
def qwf():
    return load_workflow("qwen21")


def test_qwen21_workflow_and_families():
    from tools.edit import FAMILIES, workflow_file

    assert FAMILIES == ("flux2", "qwen21")
    assert workflow_file("flux2") == "workflows/edit_image.json"
    assert workflow_file("qwen21") == "workflows/qwen_image_21_edit.json"
    with pytest.raises(EditError):
        workflow_file("krea2")


def test_qwen21_resolve_titles(qwf):
    from tools.edit import resolve_qwen21_workflow

    nodes = resolve_qwen21_workflow(qwf)
    for t in [
        "Load Image (URL/Path)",
        "Load CLIP",
        "Load VAE",
        "Prompt",
        "Text Encode Qwen Image 2.1",
        "Power Lora Loader (rgthree)",
        "Qwen Image 2.1 Model",
        "Chatrlabs Omni Model",
        "Custom Combo",
        "RandomNoise",
        "Random Preview Image",
    ]:
        assert t in nodes, f"missing node {t}"


def test_qwen21_build_defaults(qwf):
    built, meta = build_workflow(
        qwf, family="qwen21", image="http://comfy/view?filename=a.png&type=temp",
        prompt="paint it in watercolor", seed=11,
    )
    from tools.edit import resolve_qwen21_workflow

    nodes = resolve_qwen21_workflow(built)
    # Source image feeds the encoder (its latent is the sampler input).
    img = nodes["Load Image (URL/Path)"]["inputs"]
    assert img["source"] == "url"
    assert img["url"] == "http://comfy/view?filename=a.png&type=temp"
    # Model stack: the family's text encoder + the TEXTURE FIX VAE (the
    # workflow ships qwen_image_2.1_vae_bf16 and must be overridden).
    assert nodes["Load VAE"]["inputs"]["vae_name"] == (
        "texture_fix_vae_for_qwen_image_2.1_bf16.safetensors"
    )
    assert nodes["Load CLIP"]["inputs"]["clip_name"] == "qwen3_vl_8b_nvfp4.safetensors"
    assert nodes["Load CLIP"]["inputs"]["type"] == "qwen_image"
    # Prompt + seed. The text goes verbatim into the ``Prompt`` primitive,
    # which the encoder reads directly: no header, nothing appended.
    assert nodes["Prompt"]["inputs"]["value"] == "paint it in watercolor"
    assert nodes["Text Encode Qwen Image 2.1"]["inputs"]["prompt"] == ["669", 0]
    assert "665" not in built  # the "## Edition description" node is gone
    assert nodes["RandomNoise"]["inputs"]["noise_seed"] == 11
    # Default checkpoint = Qwen Image 2.1 (combo 0), other branch untouched
    assert meta["base_model"] == "Qwen Image 2.1"
    assert nodes["Custom Combo"]["inputs"]["index"] == 0
    assert nodes["Qwen Image 2.1 Model"]["inputs"]["unet_name"] == (
        "qwen_image_2.1_turbo_mxfp8_simple.safetensors"
    )
    assert nodes["Chatrlabs Omni Model"]["inputs"]["unet_name"] == (
        "qwen-image-2.1-step90000-MXFP8-simple.safetensors"
    )
    assert meta["color_match"] is None
    assert meta["workflow"] == "qwen_image_21_edit.json"


def test_qwen21_sigmas_are_never_touched(qwf):
    """The schedule is the technique: 8 steps, both branches, always."""
    built, meta = build_workflow(
        qwf, family="qwen21", image="a.png", prompt="hi", steps=15, seed=1,
    )
    assert meta["steps"] is None  # the requested count is not honoured
    assert built["501"]["inputs"]["sigmas"] == (
        "1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0"
    )
    assert built["504"]["inputs"]["steps"] == 8


def test_qwen21_omni_checkpoint_selects_the_branch_and_its_lora(qwf):
    built, meta = build_workflow(
        qwf, family="qwen21", image="a.png", prompt="hi", seed=2,
        base_model="qwen-image-2.1-step90000-MXFP8-simple.safetensors",
    )
    assert meta["base_model"] == "Uncensored Omni"
    assert meta["combo_index"] == 1
    from tools.edit import resolve_qwen21_workflow

    nodes = resolve_qwen21_workflow(built)
    # The graph's own turbo LoRA stays wired on that branch.
    assert _qwen21_lora_node(built)["inputs"]["lora_name"] == (
        "qwen21/chatrlabs-omni-turbo-8step-fp32.safetensors"
    )
    assert nodes["Chatrlabs Omni Model"]["inputs"]["unet_name"] == (
        "qwen-image-2.1-step90000-MXFP8-simple.safetensors"
    )


def test_qwen21_rejects_foreign_checkpoints(qwf):
    with pytest.raises(Exception) as e:
        build_workflow(qwf, family="qwen21", image="a.png", prompt="hi",
                       base_model="flux-2-klein-9b-nvfp4.safetensors")
    assert "does not belong to family" in str(e.value)
    with pytest.raises(EditError):
        build_workflow(qwf, family="krea2", image="a.png")


def test_qwen21_loras(qwf):
    built, _ = build_workflow(
        qwf, family="qwen21", image="a.png", prompt="hi", seed=3,
        lora_config='[{"name": "qwen21/style.safetensors", "strength": 0.4}]',
    )
    from tools.edit import resolve_qwen21_workflow

    nodes = resolve_qwen21_workflow(built)
    slot = nodes["Power Lora Loader (rgthree)"]["inputs"]["lora_1"]
    assert slot == {"on": True, "lora": "qwen21/style.safetensors", "strength": 0.4}
    # The graph zeroes the encoder's negative branch: no negative is injected.
    assert nodes["Text Encode Qwen Image 2.1"]["inputs"]["negative_prompt"] == ""
    assert built["663"]["inputs"]["conditioning"] == ["496", 1]


def test_qwen21_restore_composes_in_the_graph(qwf):
    """The Qwen graph holds its own restore sentence; the backend only flips
    the boolean and fills the prompt (and no FLUX LoRA is injected)."""
    from tools.edit import resolve_qwen21_workflow

    built, meta = build_workflow(
        qwf, family="qwen21", image="a.png", mode="restore", prompt="extra detail",
    )
    nodes = resolve_qwen21_workflow(built)
    assert nodes["Prompt"]["inputs"]["value"] == "extra detail"
    assert nodes[RESTORE_MODE_TITLE]["inputs"]["value"] is True
    # The graph's own sentence + a REAL blank line as the delimiter.
    sentence = nodes["Restore prompt"]["inputs"]["value"]
    assert sentence.startswith("Restore the photo: remove blur, noise and compression")
    assert built["667"]["inputs"]["delimiter"] == "\n\n"
    # The FLUX wording never leaks into the Qwen family.
    assert "restore the image quality" not in sentence
    # The graph also owns the restore LoRA, in its own Power Lora Loader.
    restore = nodes["Restore LoRA"]["inputs"]
    assert nodes["Restore LoRA"]["class_type"] == "Power Lora Loader (rgthree)"
    assert restore["lora_1"] == {
        "on": True,
        "lora": "qwen21/qwen-image-2.1-restore.safetensors",
        "strength": 1,
    }
    model_switch_id = nodes["Model selector"]["inputs"]["on_false"][0]
    assert built[model_switch_id]["class_type"] == "ImpactSwitch"
    assert restore["model"] == [model_switch_id, 0]
    assert nodes["Model selector"]["inputs"]["switch"] == ["668", 0]
    assert nodes["Model selector"]["inputs"]["on_true"] == ["670", 0]
    # ...and the user's LoRA slots stack on top of that selector.
    assert built["492"]["inputs"]["model"] == ["671", 0]
    # The backend injects NO LoRA of its own for restore.
    assert "lora_1" not in nodes["Power Lora Loader (rgthree)"]["inputs"]
    assert meta["mode"] == "restore"
    # Restore mode applies the graph's own restore LoRA (nothing injected).
    assert meta["restore_lora"] is True
    assert "lora_1" not in nodes["Power Lora Loader (rgthree)"]["inputs"]


def test_flux2_honours_the_selected_checkpoint(wf):
    built, meta = build_workflow(wf, family="flux2", image="a.png", prompt="hi")
    assert meta["base_model"] == "FLUX.2 Klein"
    assert resolve_workflow(built)["Load Diffusion Model"]["inputs"]["unet_name"] == (
        "flux-2-klein-9b-nvfp4.safetensors"
    )


def test_flux2_edit_source_scale_stays_on_the_16_grid(wf):
    """FLUX.2 needs multiples of 16 (16x VAE, patch_size 1).

    ``ImageScaleToTotalPixels`` is the unconditional 1 MP budget clamp;
    ``resolution_steps: 16`` keeps the dims on the family grid so ``VAE
    Encode`` never silently centre-crops the source and ``Empty Flux 2
    Latent`` / ``Flux2Scheduler`` see the same numbers as the encoder.
    """
    scale_id = _id_by_title(wf, "ImageScaleToTotalPixels")
    scale = wf[scale_id]
    assert scale["class_type"] == "ImageScaleToTotalPixels"
    assert scale["inputs"]["megapixels"] == 1
    assert scale["inputs"]["resolution_steps"] == 16
    assert scale["inputs"]["image"] == [_id_by_title(wf, "Load Image (URL/Path)"), 0]
    assert _node_by_title(wf, "VAE Encode")["inputs"]["pixels"] == [scale_id, 0]


def test_restore_composition_is_per_family_and_lives_in_the_workflows(qwf, wf):
    """Each graph owns its restore text + the blank-line join; nothing is
    composed in Python."""
    from tools.edit import resolve_qwen21_workflow

    built_q, _ = build_workflow(qwf, family="qwen21", image="a.png", mode="restore", prompt="  ")
    built_f, _ = build_workflow(wf, image="a.png", mode="restore", prompt="  ")

    # Both graphs: constant → concat(delim "\n\n") → selector → encoder
    assert resolve_qwen21_workflow(built_q)["Prompt"]["inputs"]["value"] == ""
    assert built_q["666"]["class_type"] == "PrimitiveStringMultiline"
    assert built_q["667"]["class_type"] == "StringConcatenate"
    assert built_q["667"]["inputs"]["delimiter"] == "\n\n"
    assert built_q["669"]["class_type"] == "ComfySwitchNode"
    assert resolve_workflow(built_f)["Prompt"]["inputs"]["value"] == ""
    assert built_f["257"]["class_type"] == "PrimitiveStringMultiline"
    assert built_f["258"]["inputs"]["delimiter"] == "\n\n"
    assert built_f["260"]["class_type"] == "ComfySwitchNode"
    # Edit mode: the selector passes the prompt through untouched.
    for built, switch_id, prompt_id in ((built_q, "669", "664"), (built_f, "260", "249")):
        assert built[switch_id]["inputs"]["on_false"] == [prompt_id, 0]
        assert built[switch_id]["inputs"]["on_true"] != [prompt_id, 0]
    # Edit mode never prepends anything.
    built, _ = build_workflow(qwf, family="qwen21", image="a.png", mode="edit", prompt="hi")
    assert resolve_qwen21_workflow(built)["Prompt"]["inputs"]["value"] == "hi"


def test_flux2_prompt_has_no_scaffolding(wf):
    """Same approach as Qwen: the encoder reads the prompt verbatim.

    The old "## Edition description" + "## Features preservation" Concatenate
    nodes were removed, so identity/composition rely on ReferenceLatent, not on
    fixed text.
    """
    built, _ = build_workflow(wf, image="a.png", mode="edit", prompt="make him smile", seed=4)
    assert built["249"]["inputs"]["value"] == "make him smile"
    # No "## Edition description" / "## Features preservation": the encoder
    # reads the selector, which passes the prompt through in edit mode.
    assert built["221"]["inputs"]["text"] == ["260", 0]
    assert "## Edition description" not in json.dumps(built)
    assert "## Features preservation" not in json.dumps(built)
    # Restore: same prompt injection, the graph adds its own sentence.
    built, _ = build_workflow(wf, image="a.png", mode="restore", prompt="make him smile")
    assert built["249"]["inputs"]["value"] == "make him smile"
    assert built["259"]["inputs"]["value"] is True
    assert built["221"]["inputs"]["text"] == ["260", 0]


def test_restore_loras_are_family_prefixed(wf, qwf):
    """ComfyUI matches lora_name EXACTLY against its list.

    The FLUX restore LoRA lives in `flux2/` and the Qwen one in `qwen21/`; a
    bare filename makes ComfyUI reject the whole prompt with
    "Value not in list: lora_name" (seen in the wild), and a Windows separator
    would break on the ComfyUI host.
    """
    for workflow, prefix in ((wf, "flux2/"), (qwf, "qwen21/")):
        names = []
        for node in workflow.values():
            if node["class_type"] in ("LoraLoaderModelOnly", "LoraLoader"):
                names.append(node["inputs"]["lora_name"])
            elif node["class_type"] == "Power Lora Loader (rgthree)":
                # Slots are dynamic dicts: the restore LoRA lives here so a
                # stale name cannot block PROMPT validation.
                names += [
                    slot["lora"]
                    for key, slot in node["inputs"].items()
                    if key.startswith("lora_") and slot.get("lora")
                ]
        assert names, "no LoRA name found"
        for name in names:
            assert name.startswith(prefix), f"{name} is not in {prefix}"
            assert "\\" not in name, f"{name} uses a Windows separator"


def test_both_lora_loaders_have_distinct_titles(wf, qwf):
    """Two Power Lora Loaders per graph: resolve_node works by UNIQUE title.

    The user's loader keeps the canonical title (that is what `_common.
    apply_loras` resolves); the restore one is titled "Restore LoRA" so the
    two can never be confused — and a duplicate would make the builder raise
    "not unique" instead of silently writing into the wrong node.
    """
    for workflow, user_id, restore_id in ((wf, "234", "261"), (qwf, "492", "670")):
        titles = [n["_meta"].get("title") for n in workflow.values()]
        assert len(titles) == len(set(titles)), "duplicate node titles"
        loaders = [
            nid for nid, n in workflow.items()
            if n["class_type"] == "Power Lora Loader (rgthree)"
        ]
        assert sorted(loaders) == sorted([user_id, restore_id])
        assert workflow[user_id]["_meta"]["title"] == "Power Lora Loader (rgthree)"
        assert workflow[restore_id]["_meta"]["title"] == "Restore LoRA"


def test_user_loras_never_land_in_the_restore_loader(wf, qwf):
    for workflow, user_id, restore_id, kwargs in (
        (wf, "234", "261", {}),
        (qwf, "492", "670", {"family": "qwen21"}),
    ):
        built, _ = build_workflow(
            workflow, image="a.png", mode="restore", prompt="x",
            lora_config='[{"name": "user.safetensors", "strength": 0.6}]',
            **kwargs,
        )
        user = built[user_id]["inputs"]
        restore = built[restore_id]["inputs"]
        # The user's LoRA goes to slot 1 of the USER loader...
        assert user["lora_1"] == {"on": True, "lora": "user.safetensors", "strength": 0.6}
        # ...and no extra active slot appears there for the restore LoRA.
        assert not any(
            slot.get("on") and slot.get("lora", "").endswith(".safetensors")
            and "restore" in slot.get("lora", "").lower()
            for key, slot in user.items()
            if key.startswith("lora_")
        )
        # The restore loader holds exactly one active slot: the restore LoRA.
        active = {
            key: slot for key, slot in restore.items()
            if key.startswith("lora_") and slot.get("on")
        }
        assert list(active) == ["lora_1"]
        assert active["lora_1"]["strength"] == 1
        assert "restore" in active["lora_1"]["lora"].lower()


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
    combo = _node_by_title(qwf, "Custom Combo")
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
    sigma_switch = by_input["ManualSigmas"]
    assert qwf[sigma_switch["inputs"]["input2"][0]]["class_type"] == "Qwen21Sigmas"
    assert {s["_meta"]["title"] for s in switches} == {
        "Qwen 2.1 / Chatrlabs Omni (model)",
        "Qwen 2.1 / Chatrlabs Omni (sigmas)",
    }


def test_qwen21_source_scale_uses_the_family_grid(qwf):
    """The 1 MP clamp sits in front of the encoder on the 16 px grid.

    ``ImageScaleToTotalPixels`` is unconditional (it scales both ways), so it
    is a budget clamp, not an "only if larger" rule; ``resolution_steps``
    keeps width/height on the family's ``vae_scale_factor`` (16).
    """
    scale_id = _id_by_title(qwf, "ImageScaleToTotalPixels")
    scale = qwf[scale_id]
    assert scale["class_type"] == "ImageScaleToTotalPixels"
    assert scale["inputs"]["megapixels"] == 1
    assert scale["inputs"]["resolution_steps"] == 16
    assert scale["inputs"]["image"] == [_id_by_title(qwf, "Load Image (URL/Path)"), 0]
    assert _node_by_title(qwf, "Text Encode Qwen Image 2.1")["inputs"]["images.image_1"] == (
        [scale_id, 0]
    )

"""Generate tab: locked steps + the ⚙️ "Model" list of the selected family.

The toolbar dropdown picks the FAMILY; the advanced modal's "Model" dropdown
lists only that family's checkpoints, fetched from the backend (family config
∩ what ComfyUI has installed, exact filenames). Covers the node unit tests of
`syncVariabilitySteps()` / `generateFields()` / `fillFamilyModelSelect()` plus
the static contract: same families in both mirrors, the lock re-asserted on
load, and the chosen file reaching the API as `base_model` with its family.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.generate import FAMILY_CONFIGS

ROOT = Path(__file__).resolve().parent.parent
NODE_TEST = ROOT / "tests" / "js" / "qwen21_steps_test.js"


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for the JS unit tests")
def test_qwen21_steps_unit_tests():
    proc = subprocess.run(
        ["node", str(NODE_TEST)], capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, "\n" + proc.stdout + proc.stderr


def _family_defaults_keys(state: str) -> list[str]:
    block = state.split("const FAMILY_DEFAULTS = {", 1)[1].split("\n};", 1)[0]
    # Entries are `key: {` at two-space indentation (nested objects are deeper).
    return re.findall(r"^  (\w+):\s*\{", block, re.M)


def test_family_defaults_mirror_the_backend():
    state = _read("static", "js", "state.js")
    # Same families in both mirrors (the UI keeps its own order: Krea 2 first,
    # the app default). The checkpoints are NOT mirrored: they come from the
    # API, which owns the family/base-model definition.
    assert set(_family_defaults_keys(state)) == set(FAMILY_CONFIGS)
    assert "baseModels" not in state
    # The toolbars are built from this object (one entry per family).
    assert "Object.entries(FAMILY_DEFAULTS)" in _read("static", "js", "tabs.js")


def test_qwen21_declares_both_checkpoints():
    state = _read("static", "js", "state.js")
    stanza = state.split("qwen21: {", 1)[1].split("\n  },", 1)[0]
    assert "fixedSteps: true" in stanza
    # The Qwen family pins its steps in both tabs (Generate and Edit).
    assert state.count("fixedSteps: true") == 2


def test_stepper_is_locked_and_reasserted_after_restore():
    generate = _read("static", "js", "generate.js")
    # The sync writes the count AND locks the input.
    assert "input.disabled = !!defaults.fixedSteps;" in generate
    # The +/- buttons and manual typing are no-ops while locked.
    assert generate.count("if (input.disabled) return;") == 2
    main = _read("static", "js", "main.js")
    # A persisted value must not be poured back into the locked input on load.
    assert "FAMILY_DEFAULTS[toolbarValues.genFamily]?.fixedSteps" in main


def test_model_choice_lives_in_the_advanced_modal():
    modal = _read("static", "js", "modal.js")
    # The Generate field is the family's installed checkpoints, fetched.
    assert "label: 'Model', type: 'select', key: 'base_model', familyModels: true" in modal
    assert "/api/diffusion-models?family=" in modal
    assert "function fillFamilyModelSelect(" in modal
    # The pick is stored with its family so it can be validated client-side.
    assert "mapped.base_family = family;" in modal
    # Open and save resolve the family the same way (Generate vs Edit tab).
    assert modal.count("? toolbarValues.genFamily : toolbarValues.editFamily") == 2
    # The free-form filename override is gone from the Generate tab.
    assert "label: 'Model name'" not in modal.split("edit:", 1)[0]
    generate = _read("static", "js", "generate.js")
    assert "baseModelForRequest(adv, family)" in generate
    assert "base_model: baseModel" in generate
    assert "adv.model" not in generate
    # The toolbar keeps ONE dropdown, and it lists families.
    tabs = _read("static", "js", "tabs.js")
    assert 'id="genModelFamily"' in tabs
    assert tabs.count("<select id=\"gen") == 1
    server = _read("server.py")
    assert 'base_model=str(body.get("base_model", ""))' in server
    assert "installed_family_models(family, models)" in server

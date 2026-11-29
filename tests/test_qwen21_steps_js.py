"""Generate tab: locked steps + base model choice of the Qwen Image 2.1 family.

Covers the node unit tests of `syncVariabilitySteps()` / `generateFields()`
(the checkpoint lives in the ⚙️ advanced modal, not in a second toolbar
dropdown) plus the static contract: the frontend `FAMILY_DEFAULTS` must mirror
the backend `FAMILY_CONFIGS`, the lock is re-asserted on load, and the chosen
checkpoint reaches the API as `base_model`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.generate import DEFAULT_BASE_MODELS, FAMILY_BASE_MODELS, FAMILY_CONFIGS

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
    # the app default).
    assert set(_family_defaults_keys(state)) == set(FAMILY_CONFIGS)
    # The toolbars are built from this object (one entry per family).
    assert "Object.entries(FAMILY_DEFAULTS)" in _read("static", "js", "tabs.js")


def test_qwen21_declares_both_checkpoints():
    state = _read("static", "js", "state.js")
    stanza = state.split("qwen21: {", 1)[1].split("\n  },", 1)[0]
    assert "fixedSteps: true" in stanza
    listed = re.findall(r"'([^']+)'", stanza.split("baseModels:", 1)[1].split("]", 1)[0])
    assert listed == FAMILY_BASE_MODELS["qwen21"]
    assert f"defaultBaseModel: '{DEFAULT_BASE_MODELS['qwen21']}'" in stanza
    # Only the Qwen family pins its steps now.
    assert state.count("fixedSteps: true") == 1


def test_stepper_is_locked_and_reasserted_after_restore():
    generate = _read("static", "js", "generate.js")
    # The sync writes the count AND locks the input.
    assert "input.disabled = !!defaults.fixedSteps;" in generate
    # The +/- buttons and manual typing are no-ops while locked.
    assert generate.count("if (input.disabled) return;") == 2
    main = _read("static", "js", "main.js")
    # A persisted value must not be poured back into the locked input on load.
    assert "FAMILY_DEFAULTS[toolbarValues.genFamily]?.fixedSteps" in main


def test_base_model_lives_in_the_advanced_modal():
    modal = _read("static", "js", "modal.js")
    # The field is built from the family's checkpoints and saved as base_model.
    assert "label: 'Base model', type: 'select', key: 'base_model'" in modal
    assert "mapped[f.key] = values[f.key] || '';" in modal
    # A static option list is rendered instead of the diffusion-model list.
    assert "if (f.options) {" in modal
    generate = _read("static", "js", "generate.js")
    assert "const baseModel = baseModels.includes(adv.base_model || '') ? adv.base_model : '';" in generate
    assert "base_model: baseModel" in generate
    # No second toolbar dropdown.
    assert "genBaseModel" not in _read("static", "js", "tabs.js")
    assert "genBaseModel" not in _read("static", "js", "state.js")
    server = _read("server.py")
    assert 'base_model=str(body.get("base_model", ""))' in server

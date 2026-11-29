"""Generate tab: locked steps + the ⚙️ "Model" list of the selected family.

The toolbar dropdown picks the FAMILY; the advanced modal's "Model" dropdown
lists only that family's checkpoints (by name, not by file), which is what
drives the Qwen graph's Custom Combo. Covers the node unit tests of
`syncVariabilitySteps()` / `generateFields()` plus the static contract: the
frontend `FAMILY_DEFAULTS` mirrors the backend `FAMILY_CONFIGS`, the lock is
re-asserted on load, and the chosen checkpoint reaches the API as
`base_model`.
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


def _family_defaults(state: str) -> dict[str, dict]:
    """Parse the frontend mirror into {family: {baseModels, defaultBaseModel}}."""
    block = state.split("const FAMILY_DEFAULTS = {", 1)[1].split("\n};", 1)[0]
    out: dict[str, dict] = {}
    # Entries are `key: {` at two-space indentation (nested objects are deeper).
    for match in re.finditer(r"^  (\w+):\s*\{", block, re.M):
        rest = block[match.end():]
        end = re.search(r"^  \},", rest, re.M)
        stanza = rest[: end.start() if end else len(rest)]
        models = re.search(r"baseModels:\s*\[(.*?)\]", stanza, re.S).group(1)
        default = re.search(r"defaultBaseModel:\s*'([^']+)'", stanza).group(1)
        out[match.group(1)] = {
            "baseModels": re.findall(r"'([^']+)'", models),
            "defaultBaseModel": default,
        }
    return out


def test_family_defaults_mirror_the_backend():
    state = _read("static", "js", "state.js")
    mirror = _family_defaults(state)
    # Same families, same checkpoints, same default in both mirrors (the UI
    # keeps its own order: Krea 2 first, the app default).
    assert set(mirror) == set(FAMILY_CONFIGS)
    for family, defaults in mirror.items():
        assert defaults["baseModels"] == FAMILY_BASE_MODELS[family], family
        assert defaults["defaultBaseModel"] == DEFAULT_BASE_MODELS[family], family
    # The toolbars are built from this object (one entry per family).
    assert "Object.entries(FAMILY_DEFAULTS)" in _read("static", "js", "tabs.js")


def test_qwen21_declares_both_checkpoints():
    state = _read("static", "js", "state.js")
    stanza = state.split("qwen21: {", 1)[1].split("\n  },", 1)[0]
    assert "fixedSteps: true" in stanza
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


def test_model_choice_lives_in_the_advanced_modal():
    modal = _read("static", "js", "modal.js")
    # The Generate field is the family's checkpoint list, saved as base_model.
    assert "label: 'Model', type: 'select', key: 'base_model'" in modal
    assert "options: baseModels," in modal
    assert "default: defaultBaseModelFor(family)," in modal
    assert "mapped[f.key] = values[f.key] || '';" in modal
    # A static option list is rendered instead of the diffusion-model files.
    assert "if (f.options) {" in modal
    # The free-form filename override is gone from the Generate tab.
    assert "label: 'Model name'" not in modal.split("edit:", 1)[0]
    generate = _read("static", "js", "generate.js")
    assert "baseModels.includes(adv.base_model || '')" in generate
    assert "base_model: baseModel" in generate
    assert "adv.model" not in generate
    # The toolbar keeps ONE dropdown, and it lists families.
    tabs = _read("static", "js", "tabs.js")
    assert 'id="genModelFamily"' in tabs
    assert tabs.count("<select id=\"gen") == 1
    server = _read("server.py")
    assert 'base_model=str(body.get("base_model", ""))' in server

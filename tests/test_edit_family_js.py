"""Edit tab: model family switch (FLUX.2 Klein / Qwen Image 2.1).

Covers the node unit tests of `onEditFamilyChange()` (steps pinned and locked
for Qwen, ColorMatch disabled, Outpaint button/chip disabled, and everything
restored for FLUX.2) plus the static contract: the toolbar dropdown, the ⚙️
"Model" list, the request payload and the API passthrough.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE_TEST = ROOT / "tests" / "js" / "edit_family_test.js"


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for the JS unit tests")
def test_edit_family_unit_tests():
    proc = subprocess.run(
        ["node", str(NODE_TEST)], capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, "\n" + proc.stdout + proc.stderr


def test_edit_toolbar_has_one_model_dropdown_with_both_families():
    tabs = _read("static", "js", "tabs.js")
    assert 'id="editModelFamily"' in tabs
    assert "Object.entries(EDIT_FAMILY_DEFAULTS)" in tabs
    # Restored + re-applied on every toolbar paint, like the Generate one.
    assert "document.getElementById('editModelFamily').value = toolbarValues.editFamily;" in tabs
    assert "onEditFamilyChange()" in tabs
    state = _read("static", "js", "state.js")
    assert "const EDIT_FAMILY_DEFAULTS = {" in state
    assert "label: 'FLUX.2 Klein'" in state
    assert "label: 'Qwen Image 2.1'" in state
    # The Qwen family pins its steps in both tabs (Generate and Edit).
    assert state.count("fixedSteps: true") == 2


def test_edit_modal_model_field_reuses_the_family_list():
    modal = _read("static", "js", "modal.js")
    assert "function editFields()" in modal
    assert "label: 'Model', type: 'select', key: 'base_model', familyModels: true" in modal
    # The same fetch/fill path as Generate, keyed by the Edit family.
    assert "tab === 'generate' || tab === 'edit'" in modal
    assert "toolbarValues.editFamily" in modal


def test_edit_payload_and_api_carry_family_and_checkpoint():
    edit = _read("static", "js", "edit.js")
    assert "function editBaseModelForRequest(adv, family)" in edit
    assert "family, base_model: baseModel, prompt, steps, seed," in edit
    # ColorMatch is FLUX-only: the Qwen request sends 0.
    assert "color_match: family === 'flux2' ? getEditColorMatchValue() : 0," in edit
    server = _read("server.py")
    assert 'family=str(body.get("family", "flux2"))' in server
    assert 'base_model=str(body.get("base_model", ""))' in server


def test_qwen_edit_disables_colormatch_and_outpaint():
    edit = _read("static", "js", "edit.js")
    # Steps pinned to the schedule, not to the requested value.
    assert "steps.title = 'Fixed by the model\\'s sigma schedule (8 steps)';" in edit
    # ColorMatch forced to 0 and locked.
    assert "cm.disabled = qwen;" in edit
    assert "_setEditColorMatchValue(0);" in edit
    # Outpaint: the 🧩 button and the ⛶ chip both go inert.
    assert "extBtn.disabled = qwen;" in edit
    assert "extChip.disabled = qwen;" in edit
    css = _read("static", "css", "components.css")
    assert ".prompt-chip:disabled {" in css
    # The chips are rebuilt on every tab switch: the state must be re-applied.
    tabs = _read("static", "js", "tabs.js")
    assert "if (typeof applyEditFamilyControls === 'function') applyEditFamilyControls();" in tabs

"""Model-scoped LoRA configs (Generate/Edit family switches).

Covers the node unit tests plus the static wiring: changing the toolbar model
drops the previous family's LoRA config, the request builders filter it by the
active model's directory, and the editor prunes stale rows before rendering.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE_TEST = ROOT / "tests" / "js" / "lora_model_scoping_test.js"


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for the JS unit tests")
def test_lora_model_scoping_unit_tests():
    proc = subprocess.run(
        ["node", str(NODE_TEST)], capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, "\n" + proc.stdout + proc.stderr


def test_model_switch_clears_the_previous_tools_lora_config():
    state = _read("static", "js", "state.js")
    assert "function clearToolLoras(tab)" in state
    generate = _read("static", "js", "generate.js")
    assert "const previousFamily = toolbarValues.genFamily;" in generate
    assert "if (previousFamily !== sel.value) clearToolLoras('generate');" in generate
    edit = _read("static", "js", "edit.js")
    assert "const previousFamily = toolbarValues.editFamily;" in edit
    assert "if (previousFamily !== sel.value) clearToolLoras('edit');" in edit


def test_requests_only_send_loras_of_the_active_model():
    generate = _read("static", "js", "generate.js")
    assert "loraConfigForDir(adv.lora || '[]', loraDirForGenerate(family))" in generate
    edit = _read("static", "js", "edit.js")
    assert "loraConfigForDir(adv.lora || '[]', loraDirForEdit(family))" in edit
    state = _read("static", "js", "state.js")
    assert "function loraDirOfName(name)" in state
    assert "function loraRowsForDir(rows, dir)" in state
    assert "function loraConfigForDir(json, dir)" in state


def test_editor_prunes_rows_from_the_previous_model():
    modal = _read("static", "js", "modal.js")
    assert "function pruneModelScopedLoras(paths)" in modal
    assert "pruneModelScopedLoras(loraPaths);" in modal
    # One mapping source: the editor and the request builders agree.
    assert "return loraDirForGenerate(toolbarValues.genFamily);" in modal
    assert "return loraDirForEdit(toolbarValues.editFamily);" in modal
    assert "dir: loraDirOfName(n)" in modal

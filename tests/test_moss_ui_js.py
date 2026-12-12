"""MOSS-Image Generate UI: 🎚️ CFG + split step/regular LoRA editors.

The first-open default of the step-distillation dropdown is DMD2, and the two
editors merge into the single `lora_config` array the existing workflow loader
consumes. Covers the node unit tests plus the static wiring (CFG is sent as
`cfg`, the split is MOSS-only, and the template carries the 🎚️ row).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE_TEST = ROOT / "tests" / "js" / "moss_ui_test.js"


def _read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for the JS unit tests")
def test_moss_ui_unit_tests():
    proc = subprocess.run(
        ["node", str(NODE_TEST)], capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, "\n" + proc.stdout + proc.stderr


def test_cfg_control_is_wired_to_the_generate_api():
    template = _read("templates", "partials", "tab_generate.html")
    assert 'id="genCfgRow"' in template
    assert 'id="genCfg"' in template
    assert 'step="0.05"' in template
    assert 'onblur="onGenCfgBlur()"' in template
    assert 'stepGenCfg(-0.05)' in template
    assert 'formatGenCfg' in _read("static", "js", "generate.js")
    assert 'formatGenCfg' in _read("static", "js", "tabs.js")
    assert 'title="CFG (guidance)">🎚️' in template
    generate = _read("static", "js", "generate.js")
    assert "cfgForRequest(family)" in generate
    assert "cfg," in generate.split("api('/api/generate'", 1)[1]
    server = _read("server.py")
    assert 'cfg=float(cfg_raw) if cfg_raw not in (None, "") else None' in server


def test_lora_split_is_moss_only_and_keeps_the_workflow_loader():
    modal = _read("static", "js", "modal.js")
    assert "toolbarValues.genFamily === 'moss'" in modal
    assert "label: 'Step-distillation LoRA'" in modal
    assert "MOSS_STEP_LORA_DEFAULT_MARKER = 'dmd2'" in modal
    # One backend array: the existing Power Lora Loader needs no change.
    assert "combineLoraSetsJson(loraPaths)" in modal
    assert "lora_config=str(body.get(\"lora_config\", \"[]\"))" in _read("server.py")

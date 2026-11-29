"""Fixed-step lock of the Generate tab (Qwen Image 2.1 / Uncensored Omni).

Covers the node unit tests of `syncVariabilitySteps()` (the stepper is pinned
to the family's 8/9 count and disabled) plus the static contract: the family
flags live in `state.js` and the lock is re-asserted on load.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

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


def test_family_defaults_carry_the_qwen_pairs_flags():
    state = _read("static", "js", "state.js")
    for family in ("qwen21:", "qwen21_omni:"):
        assert family in state
    # Both pin the step count: 8 standard, 9 with "Increase randomness".
    assert state.count("fixedSteps: true") == 2
    assert "label: 'Qwen Image 2.1'" in state
    assert "label: 'Uncensored Omni'" in state


def test_stepper_is_locked_and_reasserted_after_restore():
    generate = _read("static", "js", "generate.js")
    # The sync writes the count AND locks the input.
    assert "input.disabled = !!defaults.fixedSteps;" in generate
    # The +/- buttons and manual typing are no-ops while locked.
    assert generate.count("if (input.disabled) return;") == 2
    main = _read("static", "js", "main.js")
    # A persisted value must not be poured back into the locked input on load.
    assert "if (FAMILY_DEFAULTS[toolbarValues.genFamily]?.fixedSteps) syncVariabilitySteps();" in main

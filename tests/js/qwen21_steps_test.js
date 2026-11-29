// Unit tests for the two Generate-toolbar behaviours of the Qwen Image 2.1
// family: the locked 👣 stepper and the checkpoint ("base model") select.
// Run directly (`node tests/js/qwen21_steps_test.js`) or via pytest
// (tests/test_qwen21_steps_js.py), which skips without node.

const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const DIR = path.join(__dirname, '..', '..', 'static', 'js');

// state.js declares FAMILY_DEFAULTS as a top-level `const` (script-scoped, so
// it does not reach globalThis) and generate.js reads it: run both as ONE
// script so the declarations stay in the same scope. Function declarations
// still land on the global object, which is how the tests call them.
const src = ['state.js', 'generate.js']
  .map((f) => fs.readFileSync(path.join(DIR, f), 'utf8'))
  .join('\n;\n');

// Minimal element stand-in: like the DOM, `value` is always a string, and the
// element is created on first lookup (the real pane ships with the inputs).
class FakeEl {
  constructor() {
    this._value = '';
    this.disabled = false;
    this.title = '';
    this.innerHTML = '';
    this.style = {};
  }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
}
const els = {};
const el = (id) => els[id] || (els[id] = new FakeEl());

global.document = { getElementById: (id) => el(id) };
global.window = { advancedValues: { generate: {} } };
global.updatePromptChips = () => {};

vm.runInThisContext(src, { filename: 'state.js+generate.js' });

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

// Selects a family + variability state and runs the sync exactly like the
// toolbar (onModelFamilyChange) and the advanced modal do.
function sync(family, variability) {
  el('genModelFamily').value = family;
  window.advancedValues.generate.variability = !!variability;
  syncBaseModelSelect();
  syncVariabilitySteps();
  return el('genSteps');
}

// ── 👣 locked steps ───────────────────────────────────────────────────────

test('qwen21 locks the stepper at 8', () => {
  const steps = sync('qwen21', false);
  assert.strictEqual(steps.value, '8');
  assert.strictEqual(steps.disabled, true);
  assert.ok(/sigma schedule/.test(steps.title));
});

test('qwen21 + Increase randomness locks it at 9', () => {
  const steps = sync('qwen21', true);
  assert.strictEqual(steps.value, '9');
  assert.strictEqual(steps.disabled, true);
});

test('other families keep the stepper editable', () => {
  for (const [family, steps, varSteps] of [
    ['krea2', 8, 9],
    ['zimage', 9, 10],
    ['flux2', 6, 7],
  ]) {
    const input = sync(family, false);
    assert.strictEqual(input.value, String(steps), family);
    assert.strictEqual(input.disabled, false, family);
    assert.strictEqual(input.title, '', family);
    // The variability budget still applies per family.
    assert.strictEqual(sync(family, true).value, String(varSteps), family);
  }
});

test('switching back from qwen21 re-enables the stepper', () => {
  assert.strictEqual(sync('qwen21', false).disabled, true);
  const input = sync('krea2', false);
  assert.strictEqual(input.disabled, false);
  assert.strictEqual(input.value, '8');
});

test('a locked stepper ignores the +/- buttons', () => {
  const input = sync('qwen21', false);
  stepSteps(1);
  assert.strictEqual(input.value, '8');
  stepSteps(-1);
  assert.strictEqual(input.value, '8');
  onStepsInput(); // also a no-op while locked
  assert.strictEqual(input.value, '8');
});

// ── base model (checkpoint) select ────────────────────────────────────────

test('qwen21 exposes both checkpoints, defaulting to the turbo one', () => {
  sync('qwen21', false);
  const sel = el('genBaseModel');
  assert.notStrictEqual(sel.style.display, 'none');
  assert.ok(sel.innerHTML.includes('Qwen Image 2.1'));
  assert.ok(sel.innerHTML.includes('Uncensored Omni'));
  assert.strictEqual(sel.value, 'Qwen Image 2.1');
  assert.strictEqual(toolbarValues.genBaseModel, 'Qwen Image 2.1');
});

test('single-checkpoint families hide the select', () => {
  toolbarValues.genBaseModel = '';
  for (const family of ['krea2', 'zimage', 'flux2']) {
    sync(family, false);
    const sel = el('genBaseModel');
    assert.strictEqual(sel.style.display, 'none', family);
    assert.strictEqual(sel.innerHTML, '', family);
    // Nothing is sent: the backend uses the family default checkpoint.
    assert.strictEqual(sel.value, '', family);
  }
});

test('the chosen checkpoint survives a family round-trip', () => {
  sync('qwen21', false);
  el('genBaseModel').value = 'Uncensored Omni';
  onBaseModelChange();
  assert.strictEqual(toolbarValues.genBaseModel, 'Uncensored Omni');
  // Coming back from another family keeps the user's pick.
  sync('krea2', false);
  sync('qwen21', false);
  assert.strictEqual(el('genBaseModel').value, 'Uncensored Omni');
});

test('a checkpoint from another family falls back to the default', () => {
  toolbarValues.genBaseModel = 'Krea 2'; // e.g. a stale persisted value
  sync('qwen21', false);
  assert.strictEqual(el('genBaseModel').value, 'Qwen Image 2.1');
});

let failed = 0;
for (const [name, fn] of tests) {
  try {
    fn();
    console.log(`ok - ${name}`);
  } catch (err) {
    failed += 1;
    console.error(`FAIL - ${name}\n${err.stack}`);
  }
}
console.log(`${tests.length - failed}/${tests.length} passed`);
process.exit(failed ? 1 : 0);

// Unit tests for the fixed-step lock of the Generate tab (Qwen Image 2.1).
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

// Minimal input stand-in: like the DOM, `value` is always a string, and the
// element is created on first lookup (the real pane ships with the inputs).
class FakeInput {
  constructor() { this._value = ''; this.disabled = false; this.title = ''; }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
}
const els = {};
const el = (id) => els[id] || (els[id] = new FakeInput());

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
  syncVariabilitySteps();
  return el('genSteps');
}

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

test('Uncensored Omni is locked the same way', () => {
  assert.strictEqual(sync('qwen21_omni', false).value, '8');
  assert.strictEqual(sync('qwen21_omni', false).disabled, true);
  assert.strictEqual(sync('qwen21_omni', true).value, '9');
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

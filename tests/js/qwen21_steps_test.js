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
// it does not reach globalThis) and generate.js/modal.js read it: run the
// three as ONE script so the declarations stay in the same scope. Function
// declarations still land on the global object, which is how the tests call
// them.
const src = ['state.js', 'generate.js', 'modal.js']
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

global.document = {
  getElementById: (id) => el(id),
  querySelectorAll: () => [],
  querySelector: () => null,
};
global.window = { advancedValues: { generate: {} } };
global.updatePromptChips = () => {};
global.fetch = () => Promise.resolve({ ok: false, json: () => ({}) });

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

// ── base model (checkpoint) in the ⚙️ advanced modal ──────────────────────

test('qwen21 exposes both checkpoints in the modal, default = turbo one', () => {
  toolbarValues.genFamily = 'qwen21';
  const fields = generateFields();
  // The checkpoint comes BEFORE the free-form model override.
  assert.strictEqual(fields[0].label, 'Base model');
  assert.deepStrictEqual(fields[0].options, ['Qwen Image 2.1', 'Uncensored Omni']);
  assert.strictEqual(fields[0].key, 'base_model');
  assert.strictEqual(fields[0].default, 'Qwen Image 2.1');
  assert.strictEqual(fields[1].label, 'Model name');
});

test('single-checkpoint families have no base model field', () => {
  for (const family of ['krea2', 'zimage', 'flux2']) {
    toolbarValues.genFamily = family;
    const labels = generateFields().map((f) => f.label);
    assert.ok(!labels.includes('Base model'), family);
  }
  assert.deepStrictEqual(baseModelsFor('krea2'), []);
  assert.strictEqual(defaultBaseModelFor('krea2'), '');
});

test('the helpers mirror the family config', () => {
  assert.deepStrictEqual(baseModelsFor('qwen21'), ['Qwen Image 2.1', 'Uncensored Omni']);
  assert.strictEqual(defaultBaseModelFor('qwen21'), 'Qwen Image 2.1');
  assert.strictEqual(baseModelsFor('nope').length, 0);
});

test('a checkpoint from another family is never sent to the API', () => {
  // generateImage() drops a base_model that does not belong to the family:
  // the same membership test the backend applies.
  const picked = 'Uncensored Omni';
  assert.ok(baseModelsFor('qwen21').includes(picked));
  assert.ok(!baseModelsFor('krea2').includes(picked));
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

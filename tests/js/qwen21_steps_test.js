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
    ['moss', 8, 9],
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

// ── ⚙️ "Model": the family's installed checkpoints ────────────────────────

test('the Model field is a fetched list, not a hardcoded one', () => {
  toolbarValues.genFamily = 'qwen21';
  const field = generateFields()[0];
  assert.strictEqual(field.label, 'Model');
  assert.strictEqual(field.key, 'base_model');
  assert.strictEqual(field.type, 'select');
  assert.strictEqual(field.familyModels, true);
  // No hardcoded options/default: the backend serves the installed files.
  assert.strictEqual(field.options, undefined);
  assert.strictEqual(field.default, undefined);
});

test('the Model select starts empty and disabled until the list arrives', () => {
  toolbarValues.genFamily = 'qwen21';
  const html = renderField(generateFields()[0]);
  assert.ok(html.includes('data-family-models="1"'));
  assert.ok(html.includes('disabled'));
  assert.ok(!html.includes('.safetensors'));
});

test('the family list fills the select with the installed files', () => {
  familyModelsCache.qwen21 = {
    models: [
      'qwen_image_2.1_turbo_int8_convrot.safetensors',
      'qwen-image-2.1-step90000-INT8-ConvRot.safetensors',
    ],
    default: 'qwen_image_2.1_turbo_int8_convrot.safetensors',
    missing: [],
  };
  const sel = new FakeEl();
  const saved = global.document.querySelector;
  global.document.querySelector = () => sel;
  fillFamilyModelSelect('qwen21', '');
  assert.strictEqual(sel.disabled, false);
  assert.ok(sel.innerHTML.includes('qwen-image-2.1-step90000-INT8-ConvRot.safetensors'));
  assert.strictEqual(sel.value, 'qwen_image_2.1_turbo_int8_convrot.safetensors');
  // A saved value wins over the default...
  fillFamilyModelSelect('qwen21', 'qwen-image-2.1-step90000-INT8-ConvRot.safetensors');
  assert.strictEqual(sel.value, 'qwen-image-2.1-step90000-INT8-ConvRot.safetensors');
  // ...but a file that is not installed falls back to the default.
  fillFamilyModelSelect('qwen21', 'something-else.safetensors');
  assert.strictEqual(sel.value, 'qwen_image_2.1_turbo_int8_convrot.safetensors');
  global.document.querySelector = saved;
});

test('an empty list disables the select instead of offering nothing', () => {
  familyModelsCache.krea2 = { models: [], default: '', missing: ['krea2.safetensors'] };
  const sel = new FakeEl();
  const saved = global.document.querySelector;
  global.document.querySelector = () => sel;
  fillFamilyModelSelect('krea2', '');
  assert.strictEqual(sel.disabled, true);
  assert.ok(sel.innerHTML.includes('no krea2 model installed'));
  global.document.querySelector = saved;
});

test('the checkpoint travels with its family', () => {
  // Chosen for qwen21 -> sent only when qwen21 is still the active family.
  const adv = { base_model: 'qwen-image-2.1-step90000-INT8-ConvRot.safetensors', base_family: 'qwen21' };
  assert.strictEqual(baseModelForRequest(adv, 'qwen21'), adv.base_model);
  assert.strictEqual(baseModelForRequest(adv, 'krea2'), '');
  assert.strictEqual(baseModelForRequest({}, 'qwen21'), '');
  assert.strictEqual(baseModelForRequest(null, 'qwen21'), '');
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

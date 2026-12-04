// Unit tests for the Edit tab's model family switch (FLUX.2 Klein / Qwen 2.1).
// Run directly (`node tests/js/edit_family_test.js`) or via pytest
// (tests/test_edit_family_js.py), which skips without node.
//
// The Qwen edit graph fixes its 8-step sigma schedule, has no ColorMatch node
// and cannot outpaint, so those controls must be locked/disabled instead of
// accepted and silently ignored.

const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const DIR = path.join(__dirname, '..', '..', 'static', 'js');

// state.js declares FAMILY_DEFAULTS / EDIT_FAMILY_DEFAULTS as top-level
// `const`s (script-scoped, so they do not reach globalThis) and edit.js reads
// them: run both as ONE script. Function declarations still land on the global
// object, which is how the tests call them.
const src = ['state.js', 'edit.js']
  .map((f) => fs.readFileSync(path.join(DIR, f), 'utf8'))
  .join('\n;\n');

class FakeEl {
  constructor() {
    this._value = '';
    this.disabled = false;
    this.title = '';
    this.innerHTML = '';
    this.style = {};
    this.classList = { toggle: () => {}, add: () => {}, remove: () => {}, contains: () => false };
    this.dataset = {};
  }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
  closest() { return null; }
  querySelectorAll() { return []; }
}
const els = {};
const el = (id) => els[id] || (els[id] = new FakeEl());

global.document = {
  getElementById: (id) => el(id),
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener: () => {},
};
global.window = { advancedValues: { edit: {} }, addEventListener: () => {} };
global.updatePromptChips = () => {};
global.fetch = () => Promise.resolve({ ok: false, json: () => ({}) });

vm.runInThisContext(src, { filename: 'state.js+edit.js' });

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

function selectFamily(family) {
  el('editModelFamily').value = family;
  onEditFamilyChange();
}

// ── family switch ─────────────────────────────────────────────────────────

test('the Edit families are FLUX.2 Klein and Qwen Image 2.1', () => {
  assert.deepStrictEqual(Object.keys(EDIT_FAMILY_DEFAULTS), ['flux2', 'qwen21']);
  assert.strictEqual(EDIT_FAMILY_DEFAULTS.flux2.label, 'FLUX.2 Klein');
  assert.strictEqual(EDIT_FAMILY_DEFAULTS.qwen21.label, 'Qwen Image 2.1');
});

test('qwen21 pins the steps at 8 and locks the stepper', () => {
  selectFamily('qwen21');
  assert.strictEqual(toolbarValues.editFamily, 'qwen21');
  const steps = el('editSteps');
  assert.strictEqual(steps.value, '8');
  assert.strictEqual(steps.disabled, true);
  assert.ok(/sigma schedule/.test(steps.title));
});

test('qwen21 disables ColorMatch and forces it to 0', () => {
  el('editColorMatch').value = '0.25';
  selectFamily('qwen21');
  const cm = el('editColorMatch');
  assert.strictEqual(cm.value, '0');
  assert.strictEqual(cm.disabled, true);
  assert.ok(/Not available/.test(cm.title));
});

test('qwen21 disables Outpaint (button + ⛶ chip)', () => {
  selectFamily('qwen21');
  assert.strictEqual(el('btnExtend').disabled, true);
  assert.ok(/not available/i.test(el('btnExtend').title));
  assert.strictEqual(el('chipExtend').disabled, true);
  assert.ok(/not available/i.test(el('chipExtend').title));
});

test('flux2 restores an editable steps stepper and the FLUX-only features', () => {
  selectFamily('qwen21');
  selectFamily('flux2');
  const steps = el('editSteps');
  assert.strictEqual(steps.disabled, false);
  assert.strictEqual(steps.value, '6');
  assert.strictEqual(steps.title, '');
  const cm = el('editColorMatch');
  assert.strictEqual(cm.disabled, false);
  assert.strictEqual(cm.title, '');
  assert.strictEqual(el('btnExtend').disabled, false);
  assert.strictEqual(el('btnExtend').title, 'Extend image');
  assert.strictEqual(el('chipExtend').disabled, false);
});

test('the locked stepper ignores the +/- handler', () => {
  selectFamily('qwen21');
  stepEditSteps(1);
  assert.strictEqual(el('editSteps').value, '8');
  stepEditSteps(-1);
  assert.strictEqual(el('editSteps').value, '8');
});

// ── checkpoint guard ──────────────────────────────────────────────────────

test('the checkpoint is only sent for the family it was chosen for', () => {
  const adv = { base_model: 'qwen-image-2.1-step90000-INT8-ConvRot.safetensors', base_family: 'qwen21' };
  assert.strictEqual(editBaseModelForRequest(adv, 'qwen21'), adv.base_model);
  assert.strictEqual(editBaseModelForRequest(adv, 'flux2'), '');
  assert.strictEqual(editBaseModelForRequest({}, 'qwen21'), '');
  assert.strictEqual(editBaseModelForRequest(null, 'flux2'), '');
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

// Unit tests for the MOSS-Image Generate controls: the 🎚️ CFG stepper (the
// only family whose guiders accept a value other than 1.0) and the split
// LoRA editors (step-distillation vs the rest, DMD2 by default).
// Run directly (`node tests/js/moss_ui_test.js`) or via pytest
// (tests/test_moss_ui_js.py), which skips without node.

const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const DIR = path.join(__dirname, '..', '..', 'static', 'js');
const src = ['state.js', 'generate.js', 'modal.js']
  .map((f) => fs.readFileSync(path.join(DIR, f), 'utf8'))
  .join('\n;\n');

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
global.showToast = () => {};
global.savePersistedState = () => {};
global.fetch = () => Promise.resolve({ ok: false, json: () => ({}) });

vm.runInThisContext(src, { filename: 'state.js+generate.js+modal.js' });

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

const MOSS_LORAS = [
  'moss/base-8-steps-dmd2-lora.safetensors',
  'moss/base-8-steps-dmd-lora.safetensors',
  'moss/Moss-RealismEnhancer-V1.safetensors',
  'flux2/other.safetensors',
];

// ── 🎚️ CFG ─────────────────────────────────────────────────────────────────
test('CFG is sent only for MOSS and is clamped to 0..8', () => {
  el('genCfg').value = '2.5';
  assert.strictEqual(cfgForRequest('moss'), 2.5);
  assert.strictEqual(cfgForRequest('krea2'), null);
  el('genCfg').value = '99';
  assert.strictEqual(cfgForRequest('moss'), 8);
  el('genCfg').value = '-1';
  assert.strictEqual(cfgForRequest('moss'), 0);
  el('genCfg').value = '';
  assert.strictEqual(cfgForRequest('moss'), 1);
});

test('CFG moves and snaps in 0.05 increments', () => {
  el('genCfg').value = '1.0';
  stepGenCfg(0.05);
  assert.strictEqual(el('genCfg').value, '1.05');
  stepGenCfg(0.05);
  assert.strictEqual(el('genCfg').value, '1.1');
  stepGenCfg(-0.05);
  assert.strictEqual(el('genCfg').value, '1.05');
  el('genCfg').value = '1.23';
  onGenCfgBlur();
  assert.strictEqual(el('genCfg').value, '1.25');
  assert.strictEqual(cfgForRequest('moss'), 1.25);
});

test('CFG display drops trailing zeros but keeps the 0.05 step', () => {
  assert.strictEqual(formatGenCfg(1), '1.0');
  assert.strictEqual(formatGenCfg(1.05), '1.05');
  assert.strictEqual(formatGenCfg(1.1), '1.1');
  assert.strictEqual(formatGenCfg(1.15), '1.15');
  assert.strictEqual(formatGenCfg(2), '2.0');
  assert.strictEqual(formatGenCfg(0), '0.0');
});

test('the CFG row is visible only for MOSS', () => {
  el('genModelFamily').value = 'moss';
  syncGenerateCfgVisibility();
  assert.strictEqual(el('genCfgRow').style.display, 'flex');
  el('genModelFamily').value = 'qwen21';
  syncGenerateCfgVisibility();
  assert.strictEqual(el('genCfgRow').style.display, 'none');
});

// ── LoRA split ──────────────────────────────────────────────────────────────
test('MOSS exposes a single step-distillation editor and a regular one', () => {
  toolbarValues.genFamily = 'moss';
  const loras = generateFields().filter(f => f.type === 'lora');
  assert.deepStrictEqual(loras.map(f => f.path), ['step', 'main']);
  assert.strictEqual(loras[0].single, true);
  assert.strictEqual(loras[0].loraFilter, 'stepDistill');
  assert.strictEqual(loras[1].loraFilter, 'other');
  toolbarValues.genFamily = 'krea2';
  const other = generateFields().filter(f => f.type === 'lora');
  assert.deepStrictEqual(other.map(f => f.path), ['main']);
});

test('step and regular dropdowns list disjoint LoRA sets', () => {
  toolbarValues.genFamily = 'moss';
  currentModalTab = 'generate';
  loraNames = MOSS_LORAS;
  assert.deepStrictEqual(
    loraOptionsForContext('stepDistill').map(o => o.value),
    ['moss/base-8-steps-dmd2-lora.safetensors', 'moss/base-8-steps-dmd-lora.safetensors'],
  );
  assert.deepStrictEqual(
    loraOptionsForContext('other').map(o => o.value),
    ['moss/Moss-RealismEnhancer-V1.safetensors'],
  );
});

test('DMD2 is the first-open default; an explicit empty choice is kept', () => {
  toolbarValues.genFamily = 'moss';
  currentModalTab = 'generate';
  loraNames = MOSS_LORAS;
  loraSets = {};
  assert.strictEqual(splitMossLoraSets({}), true);
  assert.strictEqual(applyMossStepLoraDefault(), true);
  assert.strictEqual(loraSets.step[0].name, 'moss/base-8-steps-dmd2-lora.safetensors');
  assert.strictEqual(loraSets.step[0].strength, 1.0);

  loraSets = {};
  assert.strictEqual(splitMossLoraSets({ loraSets: { step: '[]', main: '[]' } }), false);
  assert.strictEqual(applyMossStepLoraDefault(), false);
  assert.deepStrictEqual(loraSets.step, []);
});

test('a legacy main set is migrated into the two editors', () => {
  loraSets = {};
  const legacy = JSON.stringify([
    { name: 'moss/sft-8-steps-dmd-lora.safetensors', strength: 1 },
    { name: 'moss/Moss-RealismEnhancer-V1.safetensors', strength: 0.8 },
  ]);
  assert.strictEqual(splitMossLoraSets({ lora: legacy }), true);
  assert.strictEqual(loraSets.step[0].name, 'moss/sft-8-steps-dmd-lora.safetensors');
  assert.strictEqual(loraSets.main[0].name, 'moss/Moss-RealismEnhancer-V1.safetensors');
  assert.strictEqual(loraSets.main[0].strength, 0.8);
});

test('the single step editor renders DMD2 selected with no remove button', () => {
  toolbarValues.genFamily = 'moss';
  currentModalTab = 'generate';
  loraNames = MOSS_LORAS;
  loraSets = { step: [{ name: MOSS_LORAS[0], strength: 1.0 }] };
  modalLoraSpecs = { step: { single: true, loraFilter: 'stepDistill' } };
  renderModalLoraRows('step');
  const html = el('loraRows-step').innerHTML;
  assert.ok(html.includes('value="moss/base-8-steps-dmd2-lora.safetensors" selected'));
  assert.ok(!html.includes('btn-remove-lora'));
});

test('save merges step + regular LoRAs into one lora_config array', () => {
  currentModalTab = 'generate';
  loraSets = {
    step: [{ name: MOSS_LORAS[0], strength: 1.0 }],
    main: [{ name: 'moss/Moss-RealismEnhancer-V1.safetensors', strength: 0.7 }],
  };
  const merged = JSON.parse(combineLoraSetsJson(['step', 'main']));
  assert.deepStrictEqual(merged.map(r => r.name), [
    'moss/base-8-steps-dmd2-lora.safetensors',
    'moss/Moss-RealismEnhancer-V1.safetensors',
  ]);
  assert.strictEqual(merged[1].strength, 0.7);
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

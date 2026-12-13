// Unit tests for model-scoped LoRA configs.
//
// LoRA files are grouped by model family/version on the ComfyUI host. A config
// saved for one model must never be shown or sent with another one: switching
// the Generate/Edit toolbar model drops the previous config, and both the
// editor and the request builders filter saved rows by the active model's
// directory (so older persisted configs are safe too).
//
// Run directly (`node tests/js/lora_model_scoping_test.js`) or via pytest
// (tests/test_lora_model_scoping_js.py), which skips without node.

const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const DIR = path.join(__dirname, '..', '..', 'static', 'js');
const src = ['state.js', 'generate.js', 'edit.js', 'modal.js']
  .map((f) => fs.readFileSync(path.join(DIR, f), 'utf8'))
  .join('\n;\n');

class FakeEl {
  constructor() {
    this._value = '';
    this.disabled = false;
    this.title = '';
    this.innerHTML = '';
    this.textContent = '';
    this.style = {};
    this.selectedIndex = 0;
    this.options = [{ getAttribute: (name) => (name === 'data-w' ? '2' : name === 'data-h' ? '3' : null) }];
    this.classList = { toggle: () => {}, add: () => {}, remove: () => {}, contains: () => false };
    this.dataset = {};
  }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
  getAttribute() { return null; }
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
global.window = { advancedValues: { generate: {}, edit: {} }, addEventListener: () => {} };
global.updatePromptChips = () => {};
global.showToast = () => {};
global.savePersistedState = () => {};
global.fetch = () => Promise.resolve({ ok: false, json: () => ({}) });

vm.runInThisContext(src, { filename: 'state.js+generate.js+edit.js+modal.js' });

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

// ── directory helpers ──────────────────────────────────────────────────────

test('a saved LoRA name resolves to its normalized directory', () => {
  assert.strictEqual(loraDirOfName('flux2/foo.safetensors'), 'flux2');
  assert.strictEqual(loraDirOfName('flux2\\foo.safetensors'), 'flux2');
  assert.strictEqual(loraDirOfName('flux2\\sub\\foo.safetensors'), 'flux2/sub');
  assert.strictEqual(loraDirOfName('./moss/foo.safetensors'), 'moss');
  assert.strictEqual(loraDirOfName('foo.safetensors'), '');
  assert.strictEqual(loraDirOfName(''), '');
  assert.strictEqual(loraDirOfName(null), '');
});

test('only rows under the active model directory survive', () => {
  const rows = [
    { name: 'zit/a.safetensors', strength: 0.8 },
    { name: 'flux2\\b.safetensors', strength: 1.0 },
    { name: 'flux2/sub/c.safetensors', strength: 0.5 },
    { name: '   ', strength: 1.0 },
    { name: '', strength: 1.0 },
  ];
  assert.deepStrictEqual(
    loraRowsForDir(rows, 'flux2').map(r => r.name),
    ['flux2\\b.safetensors'],
  );
  assert.deepStrictEqual(loraRowsForDir(rows, 'zit').map(r => r.name), ['zit/a.safetensors']);
  assert.deepStrictEqual(loraRowsForDir(rows, 'moss'), []);
});

test('a saved lora_config is filtered before it reaches the request', () => {
  const json = JSON.stringify([
    { name: 'zit/a.safetensors', strength: 1 },
    { name: 'moss/b.safetensors', strength: 0.6 },
  ]);
  assert.deepStrictEqual(JSON.parse(loraConfigForDir(json, 'moss')), [
    { name: 'moss/b.safetensors', strength: 0.6 },
  ]);
  assert.strictEqual(loraConfigForDir(json, 'flux2'), '[]');
  assert.strictEqual(loraConfigForDir('not json', 'moss'), '[]');
  assert.strictEqual(loraConfigForDir('', 'moss'), '[]');
});

test('clearing a tool LoRA config keeps its other advanced values', () => {
  window.advancedValues.generate = {
    lora: '[{"name":"zit/a.safetensors","strength":1}]',
    loraSets: { main: '[...]', step: '[...]' },
    variability: true,
    base_model: 'x.safetensors',
  };
  clearToolLoras('generate');
  assert.ok(!('lora' in window.advancedValues.generate));
  assert.ok(!('loraSets' in window.advancedValues.generate));
  assert.strictEqual(window.advancedValues.generate.variability, true);
  assert.strictEqual(window.advancedValues.generate.base_model, 'x.safetensors');
});

// ── toolbar model switch ───────────────────────────────────────────────────

test('Generate drops the previous family LoRAs on a real model change', () => {
  toolbarValues.genFamily = 'krea2';
  window.advancedValues.generate = {
    lora: '[{"name":"krea2/a.safetensors","strength":1}]',
    loraSets: { main: '[...]' },
    variability: true,
  };
  el('genModelFamily').value = 'krea2';
  onModelFamilyChange(); // same family: keep
  assert.ok(window.advancedValues.generate.lora);

  el('genModelFamily').value = 'flux2';
  onModelFamilyChange(); // changed: drop
  assert.ok(!('lora' in window.advancedValues.generate));
  assert.ok(!('loraSets' in window.advancedValues.generate));
  assert.strictEqual(window.advancedValues.generate.variability, true);
  assert.strictEqual(toolbarValues.genFamily, 'flux2');
});

test('Edit drops the previous family LoRAs on a real model change', () => {
  toolbarValues.editFamily = 'flux2';
  window.advancedValues.edit = {
    lora: '[{"name":"flux2/a.safetensors","strength":1}]',
    loraSets: { main: '[...]' },
    base_model: 'flux.safetensors',
    base_family: 'flux2',
  };
  el('editModelFamily').value = 'flux2';
  onEditFamilyChange(); // same family: keep
  assert.ok(window.advancedValues.edit.lora);

  el('editModelFamily').value = 'qwen21';
  onEditFamilyChange(); // changed: drop
  assert.ok(!('lora' in window.advancedValues.edit));
  assert.ok(!('loraSets' in window.advancedValues.edit));
  assert.strictEqual(window.advancedValues.edit.base_model, 'flux.safetensors');
  assert.strictEqual(toolbarValues.editFamily, 'qwen21');
});

// ── editor render ──────────────────────────────────────────────────────────

test('opening the editor prunes rows from the previous model', () => {
  currentModalTab = 'generate';
  toolbarValues.genFamily = 'moss';
  loraSets = {
    main: [
      { name: 'flux2/old.safetensors', strength: 1.0 },
      { name: 'moss/keep.safetensors', strength: 0.7 },
    ],
    step: [
      { name: 'qwen21/old-step.safetensors', strength: 1.0 },
      { name: 'moss/base-8-steps-dmd2-lora.safetensors', strength: 1.0 },
    ],
  };
  pruneModelScopedLoras(['main', 'step']);
  assert.deepStrictEqual(loraSets.main.map(r => r.name), ['moss/keep.safetensors']);
  assert.deepStrictEqual(loraSets.step.map(r => r.name), ['moss/base-8-steps-dmd2-lora.safetensors']);

  currentModalTab = 'edit';
  toolbarValues.editFamily = 'qwen21';
  loraSets = {
    main: [
      { name: 'flux2/old.safetensors', strength: 1.0 },
      { name: 'qwen21/keep.safetensors', strength: 1.0 },
    ],
  };
  pruneModelScopedLoras(['main']);
  assert.deepStrictEqual(loraSets.main.map(r => r.name), ['qwen21/keep.safetensors']);
});

test('the strict dropdown uses the same directory mapping as the requests', () => {
  currentModalTab = 'edit';
  toolbarValues.editFamily = 'qwen21';
  loraNames = ['flux2/a.safetensors', 'qwen21/b.safetensors'];
  assert.deepStrictEqual(loraOptionsForContext().map(o => o.value), ['qwen21/b.safetensors']);

  currentModalTab = 'generate';
  toolbarValues.genFamily = 'zimage';
  loraNames = ['zit/a.safetensors', 'flux2/b.safetensors'];
  assert.deepStrictEqual(loraOptionsForContext().map(o => o.value), ['zit/a.safetensors']);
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

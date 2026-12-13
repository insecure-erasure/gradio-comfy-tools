// ── Advanced params modal (⚙️) ────────────
// Single modal, content rendered dynamically per active tab. Values persist
// per tab for the session in window.advancedValues; the mapped keys feed the
// backend calls (lora / model / diffusion).
//
// The Video tab renders differently depending on the Wan version:
//   wan21: one diffusion model dropdown + one LoRA editor
//   wan22: two vertical SECTIONS (HIGH / LOW), each with a diffusion model
//          dropdown + a LoRA editor, separated visually; the negative
//          prompt spans the full width at the bottom. Labels inside a
//          section do NOT repeat the path (the section header says it).

let currentModalTab = null;

// No override layers or per-tool base URLs: overrides (admin vs user) do not
// apply to the app (single-user), and the ComfyUI server / media base URLs
// are global settings in the 🎨 dropdown, not per tool.
const modalConfigs = {
  generate: {
    title: 'Generate Image',
    // Rebuilt by generateFields() (the Model list depends on the family).
    fields: [
      { label: 'Model', type: 'select', key: 'base_model' },
      { label: 'LoRA config', type: 'lora', path: 'main' },
    ]
  },
  edit: {
    title: 'Edit Image',
    // Rebuilt by editFields() (the Model list depends on the family).
    fields: [
      { label: 'Model', type: 'select', key: 'base_model' },
      { label: 'LoRA config', type: 'lora', path: 'main' },
    ]
  },
  face_swap: {
    title: 'Face Swap',
    // Empty on purpose: no advanced fields yet (the head-swap LoRA is
    // resolved against the server at runtime and the prompt is the OPTIONAL
    // extra text in the bottom bar — appended after the built-in head_swap
    // instructions). A future version may add controls here — the modal
    // shell and save plumbing already work with fields: [].
    fields: [],
  },
  upscale: {
    title: 'Upscale',
    // No advanced fields: resolution/blend/color stay as workflow defaults
    // and the media base URL is a global setting.
    fields: [],
  },
  video: {
    title: 'Generate Video',
    // Rendered dynamically per Wan version (see videoFields()).
    fields: [],
  }
};

// Fields for the Video tab, based on the currently selected Wan version.
// The negative prompt goes at the bottom of the modal (after the LoRAs).
function videoFields() {
  const wan22 = toolbarValues.vidVersion === 'wan22';
  if (wan22) {
    // Two vertical sections (HIGH then LOW), each holding its own diffusion
    // model + LoRA editor; the section header carries the path, so the
    // inner labels stay plain ("Diffusion model" / "LoRA config").
    return [
      { type: 'section', path: 'high', title: 'HIGH', fields: [
        { label: 'Diffusion model', type: 'select', path: 'high', key: 'diffusionHigh' },
        { label: 'LoRA config', type: 'lora', path: 'high' },
      ]},
      { type: 'section', path: 'low', title: 'LOW', fields: [
        { label: 'Diffusion model', type: 'select', path: 'low', key: 'diffusionLow' },
        { label: 'LoRA config', type: 'lora', path: 'low' },
      ]},
      { label: 'Negative prompt', type: 'textarea', key: 'negative' },
    ];
  }
  return [
    { label: 'Diffusion model', type: 'select', path: 'main', key: 'diffusion' },
    { label: 'LoRA config', type: 'lora', path: 'main' },
    { label: 'Negative prompt (extra)', type: 'textarea', key: 'negative' },
  ];
}

// Fields for the Generate tab. The "Increase randomness" toggle only makes
// sense for the families whose variability technique is supported
// (VARIABILITY_FAMILIES: Z-Image Turbo, Krea 2, FLUX.2, Qwen Image 2.1, MOSS
// Image); for the rest the option is hidden entirely.
function generateFields() {
  const family = toolbarValues.genFamily;
  const defaults = FAMILY_DEFAULTS[family] || {};
  // MODEL: the family's checkpoints that are actually INSTALLED on the server
  // (fetched, see fillFamilyModelSelect). For Qwen the chosen file also picks
  // the graph's Custom Combo branch (UNET + sigma source) server-side.
  const fields = [
    { label: 'Model', type: 'select', key: 'base_model', familyModels: true },
  ];
  // MOSS-Image also exposes its TEXT ENCODER selector (the graph's Custom
  // Combo): one more dropdown right below the checkpoint. The list is fixed
  // by the family (and refreshed from the family API when it arrives).
  if (defaults.textEncoders && defaults.textEncoders.length) {
    fields.push({
      label: 'Text encoder', type: 'select', key: 'text_encoder',
      textEncoderModels: true,
      options: defaults.textEncoders,
      default: defaults.defaultTextEncoder,
    });
  }
  // MOSS-Image: step-distillation LoRAs (DMD2 and friends) go in their own
  // SINGLE-select control so one of them can be loaded on its own (DMD2 by
  // default); everything else stays in the usual multi-row LoRA editor.
  // Both are merged into the same `lora_config` array on save — the workflow
  // loader already accepts any number of slots, so the graph is unchanged.
  if (toolbarValues.genFamily === 'moss') {
    fields.push({
      label: 'Step-distillation LoRA', type: 'lora', path: 'step',
      loraFilter: 'stepDistill', single: true,
    });
    fields.push({ label: 'LoRA config', type: 'lora', path: 'main', loraFilter: 'other' });
  } else {
    fields.push({ label: 'LoRA config', type: 'lora', path: 'main' });
  }
  if (VARIABILITY_FAMILIES.includes(toolbarValues.genFamily)) {
    fields.push({ label: 'Increase randomness', type: 'checkbox', key: 'variability', onchange: 'onVariabilityToggle(this)' });
    fields.push({ type: 'text', key: 'initial_conditioning', placeholder: 'initial conditioning', disabled: true });
  }
  return fields;
}

// Enables the "Initial conditioning" input only while "Increase randomness" is
// checked (it feeds the dit_var workflow's initial conditioning node).
function onVariabilityToggle(cb) {
  const input = document.querySelector('#modalBody input[data-key="initial_conditioning"]');
  if (input) input.disabled = !cb.checked;
}

// Fields for the Edit tab: the family's checkpoints (same list source as
// Generate) + the LoRA editor.
function editFields() {
  return [
    { label: 'Model', type: 'select', key: 'base_model', familyModels: true },
    { label: 'LoRA config', type: 'lora', path: 'main' },
  ];
}

function openAdvancedModal() {
  openModal(currentTab);
}

// Flatten modal fields, descending into section groups (the wan22 HIGH/LOW
// sections hold their own selects + LoRA editors). Loops that need to see
// every field (populate/save) use this so section-nested fields are treated
// exactly like top-level ones.
function flattenFields(fields) {
  const out = [];
  (fields || []).forEach(f => {
    if (f.type === 'section') out.push(...flattenFields(f.fields));
    else out.push(f);
  });
  return out;
}

// HTML for a single modal field. Every field that maps to a store key
// carries data-key (used for prefill and save); generate/edit fields keep
// the label-based fallback (no data-key) for backward compatibility.
function renderField(f) {
  if (f.type === 'select' && f.familyModels) {
    // "Model": the checkpoints of the family picked in the toolbar. The list is
    // fetched from /api/diffusion-models?family=... (the family's declared
    // files ∩ what ComfyUI has installed), so the markup starts empty and is
    // filled by fillFamilyModelSelect().
    return `<div class="field field-row-label" data-key="${f.key || ''}"><label>${f.label}</label>`
      + `<select class="modal-model-select" data-key="${f.key || ''}" data-family-models="1" disabled>`
      + `<option value="">…</option></select>`
      + `</div>`;
  }
  if (f.type === 'select' && f.textEncoderModels) {
    // MOSS-Image text encoder: a family-scoped list. The markup starts with
    // the family's mirror (so it works before the API answers) and
    // fillTextEncoderSelect() refreshes it from /api/diffusion-models?family=.
    const opts = (f.options || []).map(name =>
      `<option value="${esc(name)}"${name === f.default ? ' selected' : ''}>${esc(name)}</option>`
    ).join('');
    return `<div class="field field-row-label" data-key="${f.key || ''}"><label>${f.label}</label>`
      + `<select class="modal-model-select" data-key="${f.key || ''}" data-text-encoders="1">`
      + `${opts}</select></div>`;
  }
  if (f.type === 'select') {
    // Model/diffusion dropdown, populated from ComfyUI /models/diffusion_models
    // — or, when the field carries `options`, from that static list (a family's
    // base models). Label sits BESIDE the dropdown (row) to save vertical space.
    let opts;
    if (f.options) {
      opts = f.options.map((name, i) => {
        // The family default is pre-selected; a saved value overrides it below.
        const isDefault = (f.default
          ? name === f.default
          : i === 0);
        return `<option value="${esc(name)}"${isDefault ? ' selected' : ''}>${esc(name)}</option>`;
      }).join('');
    } else {
      opts = diffusionModels.map(m =>
        `<option value="${esc(m)}">${esc(m)}</option>`
      ).join('');
    }
    return `<div class="field field-row-label" data-key="${f.key || ''}"><label>${f.label}</label>`
      + `<select class="modal-model-select" data-key="${f.key || ''}" data-path="${f.path || 'main'}">`
      + `${f.options ? '' : '<option value="">— default —</option>'}${opts}</select>`
      + `</div>`;
  }
  if (f.type === 'lora') {
    const path = f.path || 'main';
    const addBtn = f.single ? '' :
      `<button class="btn btn-secondary btn-add-lora" id="btnAddLora-${path}" onclick="addModalLoraRow('${path}')">＋ Add LoRA</button>`;
    return `<div class="field" data-key="${f.key || ''}"><label>${f.label}</label>`
      + `<div id="loraRows-${path}" class="lora-editor"></div>`
      + `${addBtn}</div>`;
  }
  if (f.type === 'checkbox') {
    return `<div class="field field-row-label" data-key="${f.key || ''}"><label>${f.label}</label>`
      + `<input type="checkbox" data-key="${f.key || ''}"${f.onchange ? ` onchange="${f.onchange}"` : ''}></div>`;
  }
  if (f.type === 'textarea') {
    return `<div class="field" data-key="${f.key || ''}"><label>${f.label}</label>`
      + `<textarea data-key="${f.key || ''}" placeholder="${f.placeholder || ''}"></textarea></div>`;
  }
  return `<div class="field" data-key="${f.key || ''}">`
    + (f.label ? `<label>${f.label}</label>` : '')
    + `<input type="text" data-key="${f.key || ''}" placeholder="${f.placeholder || ''}"${f.disabled ? ' disabled' : ''}></div>`;
}

function openModal(tab) {
  currentModalTab = tab;
  let cfg = modalConfigs[tab];
  if (tab === 'video') {
    cfg = { ...cfg, fields: videoFields() };
  } else if (tab === 'generate') {
    cfg = { ...cfg, fields: generateFields() };
  } else if (tab === 'edit') {
    cfg = { ...cfg, fields: editFields() };
  }
  const backdrop = document.getElementById('modalBackdrop');
  const modalBox = document.getElementById('modalBox');
  // Wan 2.2 (dual path) modal is wider; other tabs keep the default width
  modalBox.classList.toggle('modal-wide', tab === 'video' && toolbarValues.vidVersion === 'wan22');

  document.getElementById('modalTitle').innerHTML = `⚙️ Advanced — ${cfg.title}`;

  let html = '';
  cfg.fields.forEach(f => {
    if (f.type === 'section') {
      // Vertical section (wan22 HIGH/LOW): a titled box holding its own
      // fields; sections stack top-to-bottom and act as separators.
      html += `<div class="lora-section" data-section="${f.path}">`
        + `<div class="lora-section-title">${f.title}</div>`
        + f.fields.map(renderField).join('')
        + `</div>`;
    } else {
      html += renderField(f);
    }
  });

  document.getElementById('modalBody').innerHTML = html;

  // Saved state: for video, use the per-version store (wan21/wan22); for
  // other tabs, the tab's own object.
  const saved = (window.advancedValues && window.advancedValues[tab]) || {};
  const store = (tab === 'video')
    ? (saved[toolbarValues.vidVersion] || {})
    : saved;

  // Pre-fill plain text/textarea values (data-key wins; label fallback for
  // legacy fields without a key)
  document.querySelectorAll('#modalBody .field input, #modalBody .field textarea').forEach(f => {
    let key = f.getAttribute('data-key');
    if (!key) {
      const label = f.previousElementSibling?.textContent;
      key = label === 'Model name' ? 'model'
        : label === 'Diffusion model' ? 'diffusion'
        : label === 'Negative prompt' ? 'negative'
        : null;
    }
    if (key && store[key] !== undefined) {
      if (f.type === 'checkbox') f.checked = !!store[key];
      else f.value = store[key];
    }
  });

  // The variability toggle gates its "Initial conditioning" input.
  const vcb = document.querySelector('#modalBody input[data-key="variability"]');
  if (vcb) onVariabilityToggle(vcb);

  // Pre-select model dropdowns from saved values (data-key carries the
  // store key: model / diffusion / diffusionHigh / diffusionLow; the
  // wan22 high/low values live inside the assembled store.diffusion JSON)
  document.querySelectorAll('#modalBody .modal-model-select').forEach(sel => {
    const key = sel.getAttribute('data-key') || 'diffusion';
    let filename = '';
    if (key === 'diffusionHigh' || key === 'diffusionLow') {
      // wan22: assembled JSON {high, low}
      let d = store.diffusion;
      if (d) {
        try { d = JSON.parse(d); filename = (d && d[key === 'diffusionHigh' ? 'high' : 'low']) || ''; }
        catch (e) { filename = ''; }
      }
    } else if (key === 'diffusion' && store.diffusion) {
      // wan21: JSON {model: ...}; fall back to a plain filename
      try { filename = JSON.parse(store.diffusion).model || ''; } catch (e) { filename = store.diffusion; }
    } else {
      filename = store[key] || '';
    }
    if (filename && [...sel.options].some(o => o.value === filename)) sel.value = filename;
  });

  // Populate each embedded LoRA editor from saved JSON (descends into the
  // wan22 HIGH/LOW sections — their LoRA editors live inside sections).
  // MOSS-Image splits the saved set: the step-distillation LoRA in its own
  // single row, every other LoRA in the regular editor.
  const loraFields = flattenFields(cfg.fields).filter(f => f.type === 'lora');
  modalLoraSpecs = {};
  loraFields.forEach(f => { modalLoraSpecs[f.path || 'main'] = f; });
  const loraPaths = loraFields.map(f => f.path || 'main');
  const mossSplit = tab === 'generate' && toolbarValues.genFamily === 'moss';
  let mossStepDefaultPending = false;
  if (mossSplit) {
    mossStepDefaultPending = splitMossLoraSets(store);
    pruneModelScopedLoras(loraPaths);
    if (mossStepDefaultPending) applyMossStepLoraDefault();
    loraPaths.forEach(path => renderModalLoraRows(path));
  } else {
    loraFields.forEach(f => {
      const path = f.path || 'main';
      loraSets[path] = parseLoraJson(store.loraSets ? store.loraSets[path] : store.lora);
    });
    pruneModelScopedLoras(loraPaths);
    loraPaths.forEach(path => renderModalLoraRows(path));
  }
  if (loraNames.length === 0) fetchLoras().then(() => {
    if (mossSplit && mossStepDefaultPending) applyMossStepLoraDefault();
    loraFields.forEach(f => renderModalLoraRows(f.path || 'main'));
  });
  // Generate: the "Model" select lists the family's installed checkpoints
  // (cached per family; toolbars switch families, so re-check each open).
  // MOSS-Image also gets its Text encoder select filled from the same payload.
  if (tab === 'generate' || tab === 'edit') {
    const family = tab === 'generate' ? toolbarValues.genFamily : toolbarValues.editFamily;
    const saved = (store.base_family === family) ? (store.base_model || '') : '';
    if (familyModelsCache[family]) {
      fillFamilyModelSelect(family, saved);
      if (tab === 'generate') fillTextEncoderSelect(family, store.text_encoder || '');
    } else {
      fetchFamilyModels(family).then(() => {
        fillFamilyModelSelect(family, saved);
        if (tab === 'generate') fillTextEncoderSelect(family, store.text_encoder || '');
      });
    }
  }
  // Load diffusion models for the dropdowns (cached)
  if (diffusionModels.length === 0) fetchDiffusionModels();

  backdrop.classList.add('show');
}

function closeModal() {
  document.getElementById('modalBackdrop').classList.remove('show');
  currentModalTab = null;
}

function saveAdvanced() {
  // Collect values per store key: data-key wins (fields inside the wan22
  // sections carry an explicit key), label fallback for legacy fields.
  const fields = document.querySelectorAll('#modalBody .field input, #modalBody .field textarea, #modalBody .modal-model-select');
  const values = {};
  fields.forEach(f => {
    const key = f.getAttribute('data-key') || f.previousElementSibling?.textContent || 'field';
    values[key] = f.type === 'checkbox' ? f.checked : f.value;
  });
  if (!window.advancedValues) window.advancedValues = {};

  let cfg = modalConfigs[currentModalTab];
  if (currentModalTab === 'video') cfg = { ...cfg, fields: videoFields() };
  else if (currentModalTab === 'generate') cfg = { ...cfg, fields: generateFields() };
  else if (currentModalTab === 'edit') cfg = { ...cfg, fields: editFields() };

  // Start from the previously saved state so switching wan21 <-> wan22 keeps
  // the other version's configuration.
  const prev = window.advancedValues[currentModalTab] || {};
  const mapped = Object.assign({}, prev);

  // For video, save into the per-version store (wan21/wan22) so switching
  // versions restores each one's own config (LoRAs are not cross-compatible).
  if (currentModalTab === 'video') {
    const version = toolbarValues.vidVersion; // 'wan21' | 'wan22'
    const store = Object.assign({}, prev[version] || {});
    const processField = (f) => {
      if (f.type === 'lora') {
        const path = f.path || 'main';
        if (!store.loraSets) store.loraSets = {};
        store.loraSets[path] = loraSetsToJson(path);
      } else if (f.type === 'select') {
        const key = f.key || (f.label === 'Diffusion model' ? 'diffusion' : null);
        if (key) {
          store[key] = key === 'diffusion'
            ? diffusionSelectToJson(values[key] || '', f.path || 'main')
            : (values[key] || '');
        }
      } else if (f.type === 'textarea') {
        if (f.key === 'negative' || f.label === 'Negative prompt') {
          store.negative = values[f.key || 'Negative prompt'] || '';
        }
      }
    };
    (cfg.fields || []).forEach(f => {
      if (f.type === 'section') f.fields.forEach(processField);
      else processField(f);
    });
    // assemble final diffusion per version
    if (version === 'wan22') {
      store.diffusion = JSON.stringify({
        high: store.diffusionHigh || '',
        low: store.diffusionLow || '',
      });
      delete store.diffusionHigh;
      delete store.diffusionLow;
    }
    mapped[version] = store;
  } else {
    const isMossGenerate = currentModalTab === 'generate' &&
      toolbarValues.genFamily === 'moss';
    const loraPaths = [];
    (cfg.fields || []).forEach(f => {
      const label = f.label;
      if (f.type === 'lora') {
        const path = f.path || 'main';
        if (!mapped.loraSets) mapped.loraSets = {};
        mapped.loraSets[path] = loraSetsToJson(path);
        loraPaths.push(path);
        // MOSS has two editors (step + main) that merge into one array below;
        // every other tab still has a single set the backend reads as-is.
        if (!isMossGenerate) mapped.lora = mapped.loraSets[path];
      } else if (f.type === 'select') {
        // Model: the checkpoint of the family ('' = the backend default).
        if (f.key) mapped[f.key] = values[f.key] || '';
      } else if (f.type === 'textarea') {
        if (label === 'Negative prompt') mapped.negative = values['negative'] || values[label] || '';
      } else if (f.type === 'checkbox') {
        if (f.key) mapped[f.key] = !!values[f.key];
      } else if (f.key) {
        // Plain text inputs (e.g. initial_conditioning) map straight through.
        mapped[f.key] = values[f.key];
      }
    });
    // One `lora_config` array for the Power Lora Loader: the step-distillation
    // LoRA first, then the regular ones (the graph loader doesn't change).
    if (isMossGenerate && loraPaths.length) {
      mapped.lora = combineLoraSetsJson(loraPaths);
    }
  }

  if (currentModalTab === 'generate' || currentModalTab === 'edit') {
    // The checkpoint is meaningful only together with its family: store both so
    // a pick made for another family is never sent (the tools check it).
    const sel = document.querySelector('#modalBody select[data-family-models="1"]');
    const family = currentModalTab === 'generate'
      ? toolbarValues.genFamily : toolbarValues.editFamily;
    if (sel && !sel.disabled && sel.value) {
      mapped.base_model = sel.value;
      mapped.base_family = family;
    } else {
      delete mapped.base_model;
      delete mapped.base_family;
    }
    // The old free-form file override is gone from these tabs.
    delete mapped.model;
  }
  window.advancedValues[currentModalTab] = mapped;
  // Generate: the variability toggle changes the effective step budget and
  // resolution rounding, so refresh those derived fields when it flips.
  if (currentModalTab === 'generate') {
    if (!!prev.variability !== !!mapped.variability && typeof syncVariabilitySteps === 'function') {
      syncVariabilitySteps();
    }
    if (typeof recalcResolution === 'function') recalcResolution();
  }
  savePersistedState();
  showToast('Advanced parameters saved');
  closeModal();
}

// Convert a selected diffusion model filename into the JSON shape the backend
// expects: wan21 -> {"model": "..."}; wan22 high/low are stored separately and
// assembled on save.
function diffusionSelectToJson(filename, path) {
  if (!filename) return '';
  if (currentModalTab === 'video' && toolbarValues.vidVersion === 'wan22') {
    return filename; // assembled later into {high, low}
  }
  return JSON.stringify({ model: filename });
}

// ── Embedded LoRA config editor (🧩) ───────
// Lives directly inside the ⚙️ advanced modal: one editor per "path"
// (main for image tools / wan21, high+low for wan22). Each editor has rows of
// (LoRA dropdown + strength stepper ±0.01 with hold-to-accelerate, up to 4
// rows). The JSON is derived
// on save and stored in advancedValues.loraSets[path] (plus .lora for the
// single-set image tools, which the backend reads).

let loraNames = [];           // fetched from {COMFYUI_BASE_URL}/models/loras
let loraSets = {};            // { main: [...], step: [...], high: [...], low: [...] } rows
let loraNamesLoaded = false;  // true once the fetch resolved (for tests/UX)
let diffusionModels = [];     // fetched from {COMFYUI_BASE_URL}/models/diffusion_models
let diffusionLoaded = false;  // true once the fetch resolved
let modalLoraSpecs = {};      // path -> { single, loraFilter } of the OPEN modal
let mossStepDefaultEligible = false;  // no saved `step` key: DMD2 may be the default

// MOSS-Image step-distillation LoRAs. They are the ones whose basename says
// so (DMD / DMD2, "...-steps-...", "distill"); everything else is a regular
// LoRA and goes in the other editor. DMD2 is selected by default the first
// time the modal is opened (an explicitly saved empty choice is respected).
const MOSS_STEP_LORA_PATH = 'step';
const MOSS_STEP_LORA_FILTER = 'stepDistill';
const MOSS_OTHER_LORA_FILTER = 'other';
const MOSS_STEP_LORA_MARKERS = ['dmd', 'distill', 'steps'];
const MOSS_STEP_LORA_DEFAULT_MARKER = 'dmd2';

// LoRA strength bounds, mirroring LORA_STRENGTH_MIN/MAX in tools/_common.py.
// ComfyUI accepts any number, but ±10 is beyond anything meaningful and is
// almost always a typo. Every write path clamps to this range so the API is
// never asked for an out-of-bounds value (which it rejects).
const LORA_STRENGTH_MIN = -10;
const LORA_STRENGTH_MAX = 10;

function clampLoraStrength(n) {
  return Math.min(LORA_STRENGTH_MAX, Math.max(LORA_STRENGTH_MIN, n));
}

function isMossStepLoraName(name) {
  const base = purePath(name).name.toLowerCase();
  return MOSS_STEP_LORA_MARKERS.some(marker => base.includes(marker));
}

function isDefaultMossStepLora(name) {
  return purePath(name).name.toLowerCase().includes(MOSS_STEP_LORA_DEFAULT_MARKER);
}

// Split a saved Generate/MOSS set into the single step-distillation slot and
// the regular LoRA rows. Stores written before the split only have `main`, so
// legacy step LoRAs are migrated there; the returned flag tells the caller
// that `step` was never saved and may therefore receive the DMD2 default.
function splitMossLoraSets(store) {
  const saved = store || {};
  const sets = saved.loraSets || {};
  const hasStep = Object.prototype.hasOwnProperty.call(sets, 'step');
  const hasMain = Object.prototype.hasOwnProperty.call(sets, 'main');
  let mainRows = parseLoraJson(hasMain ? sets.main : saved.lora);
  let stepRows = hasStep ? parseLoraJson(sets.step) : [];
  if (!hasStep) {
    stepRows = mainRows.filter(r => isMossStepLoraName(r.name));
    mainRows = mainRows.filter(r => !isMossStepLoraName(r.name));
  }
  loraSets.main = mainRows;
  loraSets[MOSS_STEP_LORA_PATH] = stepRows.slice(0, 1);
  mossStepDefaultEligible = !hasStep;
  return mossStepDefaultEligible;
}

// First-open default: DMD2 when the server has it, otherwise the first
// step-distillation LoRA available. Never overrides an explicitly saved
// empty choice (that is what `mossStepDefaultEligible` tracks).
function applyMossStepLoraDefault() {
  if (!mossStepDefaultEligible) return false;
  if (currentModalTab !== 'generate' || toolbarValues.genFamily !== 'moss') return false;
  // An empty placeholder row (rendered before the LoRA list arrives) does not
  // count as a choice: the default still replaces it.
  const stepRows = loraSets[MOSS_STEP_LORA_PATH] || [];
  if (stepRows.some(r => String(r.name || '').trim() !== '')) return false;
  const opts = loraOptionsForContext(MOSS_STEP_LORA_FILTER);
  if (!opts.length) return false;
  const chosen = opts.find(o => isDefaultMossStepLora(o.value)) || opts[0];
  loraSets[MOSS_STEP_LORA_PATH] = [{ name: chosen.value, strength: 1.0 }];
  mossStepDefaultEligible = false;
  return true;
}

function fetchDiffusionModels() {
  return fetch('/api/diffusion-models')
    .then(r => {
      if (!r.ok) return r.json().then(j => { throw new Error(j.detail || 'HTTP ' + r.status); });
      return r.json();
    })
    .then(j => {
      diffusionModels = j.models || [];
      diffusionLoaded = true;
      window.diffusionLoaded = true;
      // Repopulate the open modal's generic diffusion selects (keep the
      // current value). Family checkpoints and text encoders have their own
      // scoped lists and must never be overwritten with the raw model list.
      document.querySelectorAll('#modalBody .modal-model-select:not([data-family-models]):not([data-text-encoders])').forEach(sel => {
        const prev = sel.value;
        const opts = diffusionModels.map(m =>
          `<option value="${esc(m)}">${esc(m)}</option>`
        ).join('');
        sel.innerHTML = `<option value="">— default —</option>${opts}`;
        if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
      });
    })
    .catch(e => { diffusionModels = []; diffusionLoaded = true; window.diffusionLoaded = true; showToast('❌ Could not load diffusion models: ' + e.message); });
}

// Checkpoints per family: {models, default, missing} from the backend, which
// filters the family's DECLARED files by what ComfyUI actually has (exact
// filename membership — never a pattern match).
let familyModelsCache = {};

function fetchFamilyModels(family) {
  return fetch(`/api/diffusion-models?family=${encodeURIComponent(family)}`)
    .then(r => {
      if (!r.ok) return r.json().then(j => { throw new Error(j.detail || 'HTTP ' + r.status); });
      return r.json();
    })
    .then(j => { familyModelsCache[family] = j; return j; })
    .catch(e => {
      familyModelsCache[family] = { models: [], default: '', missing: [], error: e.message };
      showToast('❌ Could not load the models of ' + family + ': ' + e.message);
      return familyModelsCache[family];
    });
}

// Fill the ⚙️ "Model" select of the Generate tab. `saved` is the previously
// chosen file; when it is not installed (or belongs to another family) the
// family default wins.
function fillFamilyModelSelect(family, saved) {
  const sel = document.querySelector('#modalBody select[data-family-models="1"]');
  if (!sel) return;
  const data = familyModelsCache[family] || {};
  const models = data.models || [];
  if (!models.length) {
    sel.innerHTML = '<option value="">⚠ no ' + esc(family) + ' model installed</option>';
    sel.disabled = true;
    return;
  }
  sel.innerHTML = models.map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join('');
  sel.disabled = false;
  const want = models.includes(saved || '') ? saved
    : (models.includes(data.default) ? data.default : models[0]);
  sel.value = want;
  if ((data.missing || []).length) {
    showToast('⚠ Not installed on ComfyUI: ' + data.missing.join(', '));
  }
}

// Fill the MOSS-Image ⚙️ "Text encoder" select. The family API returns the
// pair of names with the default when the graph exposes a selector; fall back
// to the frontend mirror if the request failed. An encoder saved for another
// family is ignored (the current family's default wins).
function fillTextEncoderSelect(family, saved) {
  const sel = document.querySelector('#modalBody select[data-text-encoders="1"]');
  if (!sel) return;
  const defaults = (FAMILY_DEFAULTS[family] || {});
  const data = familyModelsCache[family] || {};
  const names = (data.text_encoders || []).map(e => e.name);
  const fallback = defaults.textEncoders || [];
  const options = names.length ? names : fallback;
  if (!options.length) {
    sel.innerHTML = '<option value="">⚠ no text encoder available</option>';
    sel.disabled = true;
    return;
  }
  sel.innerHTML = options.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
  sel.disabled = false;
  const familyDefault = data.default_text_encoder || defaults.defaultTextEncoder || '';
  const want = options.includes(saved || '') ? saved
    : (options.includes(familyDefault) ? familyDefault : options[0]);
  sel.value = want;
}

function parseLoraJson(json) {
  let parsed = [];
  try { parsed = JSON.parse(json || '[]'); } catch (e) { parsed = []; }
  return (Array.isArray(parsed) ? parsed : [])
    .map(r => {
      // parseFloat + isFinite instead of `|| 1.0`: a saved strength of 0 is
      // valid (and so are fractional/negative values) and must round-trip
      // unchanged — `0 || 1.0` would silently rewrite 0 to 1.0. Missing or
      // non-numeric strength still falls back to the default 1.0; any
      // out-of-range saved value is clamped to ±10.
      const s = (typeof r === 'object' && r !== null) ? parseFloat(r.strength) : NaN;
      return {
        name: typeof r === 'string' ? r : (r.name || ''),
        strength: Number.isFinite(s) ? clampLoraStrength(s) : 1.0,
      };
    })
    // Empty/whitespace names mean "no LoRA loaded" — by default there is
    // never a LoRA unless the user saved one (bogus empty rows, e.g. from
    // the Windows-path bug, are dropped instead of showing as loaded).
    .filter(r => String(r.name).trim() !== '');
}

function loraSetsToJson(path) {
  const rows = loraSets[path] || [];
  // video high/low sets carry their path; main set has no path
  const withPath = currentModalTab === 'video' && (path === 'high' || path === 'low');
  // Drop empty-name rows so a default/blank LoRA is never persisted.
  const valid = rows.filter(r => String(r.name).trim() !== '');
  return JSON.stringify(valid.map(r => ({
    name: r.name,
    strength: r.strength,
    ...(withPath ? { path } : {}),
  })), null, 2);
}

// Merge several editor sets (MOSS step + main) into the single array the
// backend's `lora_config` expects. Empty rows are already dropped per set.
function combineLoraSetsJson(paths) {
  const all = [];
  (paths || []).forEach(path => {
    try { all.push(...JSON.parse(loraSetsToJson(path))); } catch (e) { /* empty set */ }
  });
  return JSON.stringify(all, null, 2);
}

function fetchLoras() {
  return fetch('/api/loras')
    .then(r => {
      if (!r.ok) return r.json().then(j => { throw new Error(j.detail || 'HTTP ' + r.status); });
      return r.json();
    })
    .then(j => { loraNames = j.loras || []; loraNamesLoaded = true; window.loraNamesLoaded = true; })
    .catch(e => { loraNames = []; loraNamesLoaded = true; window.loraNamesLoaded = true; showToast('❌ Could not load LoRAs: ' + e.message); });
}

function renderModalLoraRows(path) {
  const container = document.getElementById(`loraRows-${path}`);
  if (!container) return;
  const spec = modalLoraSpecs[path] || {};
  const single = !!spec.single;
  const maxRows = single ? 1 : 4;
  let rows = (loraSets[path] || []).slice(0, maxRows);
  if (single && rows.length === 0) rows = [{ name: '', strength: 1.0 }];
  // LoRA options filtered by the current model context AND by the editor:
  // MOSS-Image keeps step-distillation LoRAs out of the regular list.
  const opts = loraOptionsForContext(spec.loraFilter);
  // Separator-agnostic matching (dual-boot: a saved name may use / while
  // the server returns \, or vice versa).
  const norm = s => String(s).replace(/[\\/]+/g, '/');
  let html = '';
  if (rows.length === 0) {
    html = '<p class="lora-empty">No LoRAs configured. Click “＋ Add LoRA”.</p>';
  }
  rows.forEach((row, i) => {
    // Pick the option value to preselect: exact match wins, otherwise the
    // separator-normalized match (so a saved Linux-style name restores on
    // Windows and vice versa).
    let sel = '';
    if (opts.some(o => o.value === row.name)) {
      sel = row.name;
    } else {
      const n = norm(row.name);
      const m = opts.find(o => norm(o.value) === n);
      sel = m ? m.value : '';
    }
    let options;
    if (single) {
      // A single-select control always offers "none" so the LoRA can be
      // removed without deleting the row, and preserves a saved value whose
      // file is gone (never silently falling back to another LoRA).
      const missing = (row.name && !sel)
        ? `<option value="${esc(row.name)}" selected>— not available: ${esc(purePath(row.name).name)} —</option>`
        : '';
      const noneSelected = sel ? '' : ' selected';
      options = missing
        + `<option value=""${noneSelected}>— none —</option>`
        + opts.map(o =>
          `<option value="${esc(o.value)}"${o.value === sel ? ' selected' : ''}>${esc(o.label)}</option>`
        ).join('');
    } else if (!sel) {
      // Saved LoRA is no longer in the list (file removed / renamed): show
      // a clearly non-matching placeholder so it never silently becomes a
      // different LoRA; if the user saves as-is the empty name is dropped.
      options = `<option value="">— not available —</option>`
        + opts.map(o => `<option value="${esc(o.value)}">${esc(o.label)}</option>`).join('');
    } else {
      options = opts.map(o =>
        `<option value="${esc(o.value)}"${o.value === sel ? ' selected' : ''}>${esc(o.label)}</option>`
      ).join('');
    }
    const removeBtn = single ? '' :
      `<button class="btn-remove-lora" onclick="removeLoraRow('${path}', ${i})" title="Remove">✕</button>`;
    html += `<div class="lora-row" data-i="${i}">
      <select class="lora-select" onchange="updateLoraRow('${path}', ${i}, 'name', this.value)">
        ${options}
      </select>
      <div class="stepper lora-strength">
        <button class="stepper-btn" onpointerdown="startLoraStep('${path}', ${i}, -0.01, event)" onpointerup="stopLoraStep()" onpointerleave="stopLoraStep()" onpointercancel="stopLoraStep()" title="Decrease">−</button>
        <input type="number" inputmode="decimal" step="0.01" min="-10" max="10" value="${row.strength.toFixed(2)}" class="lora-strength-input" oninput="sanitizeLoraStrength('${path}', ${i}, this.value)" onblur="normalizeLoraStrength('${path}', ${i}, this)">
        <button class="stepper-btn" onpointerdown="startLoraStep('${path}', ${i}, 0.01, event)" onpointerup="stopLoraStep()" onpointerleave="stopLoraStep()" onpointercancel="stopLoraStep()" title="Increase">+</button>
      </div>
      ${removeBtn}
    </div>`;
  });
  container.innerHTML = html;
  const addBtn = document.getElementById(`btnAddLora-${path}`);
  if (addBtn) addBtn.disabled = rows.length >= maxRows;
}

// Directory prefix that groups LoRAs per model family/version on the server
// (zit/, flux2/, krea2/, qwen21/, wan21/, wan22/). Returns the dir for the
// current tab + active model, or null when no filtering applies.
// LoRA names available for the current context — STRICTLY FILTERED to the
// compatible ones. ComfyUI returns subfolder paths with the OS separator
// (/ on Linux/macOS, \ on Windows — the user runs dual-boot), so paths are
// normalized with a PurePosixPath shim (treats both separators as one,
// exposes .name/.parts/.dirname) — no manual string splitting. Only LoRAs
// whose directory matches the current model context are shown (`zit/`,
// `krea2/`, `flux2/`, `qwen21/`, `wan21/`, `wan22/`); everything else is
// EXCLUDED —
// injecting a LoRA trained for another model family into a workflow would
// silently produce garbage, so incompatible LoRAs never even appear in the
// dropdown. The label shows the name without the dir (all are in the same
// dir); the FULL name as returned by ComfyUI is kept as the value so the
// backend passes it through unchanged.
//
// Tiny PurePosixPath shim for RELATIVE paths (pathlib is not available in
// the browser): normalizes both separators to '/', and exposes .name /
// .parent / .parts. Relative-path specific (no drive/root handling) —
// exactly what the model paths are.
function purePath(str) {
  const s = String(str);
  const clean = s.replace(/[\\/]+/g, '/').replace(/^\.\//, '');
  const parts = clean.split('/').filter(Boolean);
  return {
    parts,
    name: parts[parts.length - 1] || '',
    parent: parts.slice(0, -1).join('/'),
    toString: () => clean,
  };
}

function loraDirForContext() {
  switch (currentModalTab) {
    case 'generate':
      // Qwen Image 2.1 keeps its checkpoints (incl. the Omni one) in qwen21/;
      // MOSS-Image's LoRAs live in moss/. The mapping itself lives in state.js
      // so the request builders apply the same model scoping.
      return loraDirForGenerate(toolbarValues.genFamily);
    case 'edit':
      return loraDirForEdit(toolbarValues.editFamily);
    case 'video':
      return toolbarValues.vidVersion; // wan21 | wan22
    default:
      return null;
  }
}

// Drop rows left over from another model before the editor renders. Their
// files are not in the current context's directory, so the strict dropdown
// filter could only show "— not available —" placeholders for them. A row
// whose directory DOES match but whose file is gone is kept on purpose (the
// placeholder tells the user the saved LoRA disappeared, instead of silently
// loading a different one).
function pruneModelScopedLoras(paths) {
  const dir = loraDirForContext();
  if (!dir) return;
  (paths || []).forEach(path => {
    const rows = loraSets[path] || [];
    const kept = loraRowsForDir(rows, dir);
    if (kept.length !== rows.length) loraSets[path] = kept;
  });
}

function loraOptionsForContext(filter = null) {
  const dir = loraDirForContext();
  const items = loraNames.map(n => {
    const p = purePath(n);
    return { value: n, label: p.name, dir: loraDirOfName(n) };
  });
  if (!dir) return items.map(({ value, label }) => ({ value, label }));
  const target = dir.toLowerCase();
  // Strict: only the LoRAs under the model's directory are compatible.
  let compatible = items.filter(i => i.dir === target);
  if (filter === MOSS_STEP_LORA_FILTER) {
    compatible = compatible.filter(i => isMossStepLoraName(i.value));
  } else if (filter === MOSS_OTHER_LORA_FILTER) {
    compatible = compatible.filter(i => !isMossStepLoraName(i.value));
  }
  return compatible.map(({ value, label }) => ({ value, label }));
}

function esc(s) {
  return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function addModalLoraRow(path) {
  const rows = loraSets[path] || [];
  const spec = modalLoraSpecs[path] || {};
  const maxRows = spec.single ? 1 : 4;
  if (rows.length >= maxRows) return;
  const first = loraOptionsForContext(spec.loraFilter)[0]?.value || '';
  // Never add a row with an empty name ("a LoRA loaded" that is none) —
  // only when the server actually has LoRAs to pick from.
  if (!first) return showToast('No LoRAs available on the server');
  rows.push({ name: first, strength: 1.0 });
  loraSets[path] = rows;
  renderModalLoraRows(path);
}

function removeLoraRow(path, i) {
  const rows = loraSets[path] || [];
  rows.splice(i, 1);
  loraSets[path] = rows;
  renderModalLoraRows(path);
}

function updateLoraRow(path, i, key, val) {
  const rows = ensureLoraRow(path, i);
  if (key === 'strength') {
    const n = Number.parseFloat(val);
    rows[i].strength = Number.isFinite(n) ? clampLoraStrength(n) : 1.0;
  } else rows[i].name = val;
}

// Materialize the row being edited. The single MOSS step row is rendered even
// when the saved set is empty, so a strength edit can arrive before the first
// name selection — it must not crash (and later name choices must stick).
function ensureLoraRow(path, i) {
  const rows = loraSets[path] || [];
  while (rows.length <= i) rows.push({ name: '', strength: 1.0 });
  loraSets[path] = rows;
  return rows;
}

// Keep the strength field numeric and in sync with the model. type=number
// already blocks junk, and the value is parsed as-is; crucially we do NOT
// re-render while typing — rebuilding the row would wipe a partial value
// the user is composing ('-', '-0.', '1.') before it becomes a full
// number (and made typing a negative impossible: '-' -> NaN -> re-render
// -> '0.00'). Partials keep the last valid strength in the model; the
// field normalizes (re-render) on blur.
function sanitizeLoraStrength(path, i, raw) {
  const rows = ensureLoraRow(path, i);
  const n = Number.parseFloat(raw);
  if (Number.isFinite(n)) rows[i].strength = clampLoraStrength(n);  // ignore partials like '-'
}

// Called when the field loses focus: snap the display to the model's
// canonical form (toFixed(2)) so junk/partials never linger in the box.
function normalizeLoraStrength(path, i, el) {
  const rows = ensureLoraRow(path, i);
  const n = Number.parseFloat(el.value);
  if (Number.isFinite(n)) rows[i].strength = clampLoraStrength(n);
  renderModalLoraRows(path);
}

function stepLoraStrength(path, i, delta) {
  const rows = ensureLoraRow(path, i);
  rows[i].strength = clampLoraStrength(Math.round((rows[i].strength + delta) * 100) / 100);
  renderModalLoraRows(path);
}

// ── LoRA strength hold-to-repeat (acceleration) ──
// Press-and-hold a stepper button to repeat the step, accelerating: after
// ~400ms of hold the repeat kicks in at ~80ms/step and speeds up to ~25ms,
// while the step grows 0.01 -> 0.05 -> 0.1 (so reaching a negative value
// from 1.0 takes ~1.5s instead of 100 clicks). A plain click still applies
// exactly one step. The document-level pointerup/pointercancel/blur guards
// stop the repeat even if the button is re-rendered mid-hold (each step
// rebuilds the row) or the pointer is released outside it.
let _loraStepCfg = null;       // {path, i, delta, ticks} of the active hold
let _loraStepTimer = null;     // delay before the repeat starts (400ms)
let _loraStepInterval = null;  // the accelerating repeat
let _loraDocBound = false;

function _loraRepeat() {
  const c = _loraStepCfg;
  if (!c) { stopLoraStep(); return; }
  c.ticks++;
  // Scale: 0.01 for the first ticks, then 0.05, then 0.1.
  const scale = c.ticks < 8 ? 1 : c.ticks < 20 ? 5 : 10;
  stepLoraStrength(c.path, c.i, c.delta * scale);
  // Interval: 80ms -> 25ms (floor), so the later big steps come faster.
  const ms = Math.max(25, 80 - c.ticks * 2);
  clearInterval(_loraStepInterval);
  _loraStepInterval = setInterval(_loraRepeat, ms);
}

function _ensureLoraStopBound() {
  if (_loraDocBound) return;
  _loraDocBound = true;
  document.addEventListener('pointerup', stopLoraStep);
  document.addEventListener('pointercancel', stopLoraStep);
  window.addEventListener('blur', stopLoraStep);
}

function startLoraStep(path, i, delta, ev) {
  if (ev) ev.preventDefault();  // no text selection / focus steal on hold
  _ensureLoraStopBound();
  stopLoraStep();               // clear any stale repeat from a previous hold
  stepLoraStrength(path, i, delta);  // instant first step (plain-click feel)
  _loraStepCfg = { path, i, delta, ticks: 0 };
  _loraStepTimer = setTimeout(() => {
    _loraStepInterval = setInterval(_loraRepeat, 80);
  }, 400);
}

function stopLoraStep() {
  if (_loraStepTimer) { clearTimeout(_loraStepTimer); _loraStepTimer = null; }
  if (_loraStepInterval) { clearInterval(_loraStepInterval); _loraStepInterval = null; }
  _loraStepCfg = null;
}

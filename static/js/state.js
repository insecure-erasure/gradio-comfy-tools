// ── Global state ──────────────────────────
// Shared across modules: plain <script> tags share the global scope, so
// top-level `let`/`function` declarations are visible to every module that
// loads after this one (see load order in templates/index.html).

// Populated from GET /api/settings on startup (media base, for result URLs).
let baseUrl = '';

// The last generation's output URL — persists across tab switches so 🔗 can
// fill the Edit/Upscale/Video source field (chaining).
let lastGeneratedUrl = null;

// Last source value LOADED/USED per single-source tool. Persisted in
// localStorage and restored on startup; also used as a fallback when the
// input is empty (page reload / background-tab discard). Kept separate from
// sourceHistory: generated results are added to the history, but that must
// not replace the source that the user actually loaded.
let lastSourceByTab = { edit: '', upscale: '', video: '' };

// Per-tab recent SOURCE images (newest first) shown by the 🕘 button in each
// source pane: Edit/Upscale/Video hold [{ value, ts }]; Face swap holds
// [{ base, face, ts }] — pairs, or base-only entries for generated images
// (face === ''). Restoring one reloads the field + preview so a previous run
// can be retried after its result replaced the source preview. Every
// generated IMAGE result is also added automatically (see
// rememberGeneratedImage in source.js). Persisted in localStorage and capped.
const SOURCE_HISTORY_MAX = 8;
let sourceHistory = { edit: [], upscale: [], video: [], face_swap: [] };

// Active tab id ('generate' | 'edit' | 'face_swap' | 'upscale' | 'video').
let currentTab = 'generate';

// Toolbar selections persist across tab switches (the toolbar is rebuilt
// on every switch, so we keep the values here, outside the DOM).
let toolbarValues = {
  genFamily: 'krea2',
  editFamily: 'flux2',
  vidVersion: 'wan21',
};

// Per-family defaults for the Generate tab. Single frontend source for the
// toolbar labels, auto steps, resolution grid and variability step budgets;
// mirrors FAMILY_CONFIGS in tools/generate.py (keep in sync).
// The toolbar dropdown picks the FAMILY. Its checkpoints are NOT listed here:
// they are the ones the family declares in the backend AND the server actually
// has, fetched from /api/diffusion-models?family=<family> (exact filename
// membership, no name guessing) to fill the ⚙️ "Model" dropdown.
const FAMILY_DEFAULTS = {
  krea2:  { label: 'Krea 2',        steps: 8,  vae: 16, varSteps: 9  },
  flux2:  { label: 'FLUX.2 Klein',  steps: 6,  vae: 16, varSteps: 7  },
  zimage: { label: 'Z-Image Turbo', steps: 9,  vae: 16, varSteps: 10 },
  // Qwen Image 2.1: ONE family with two checkpoints. The graph's `Custom
  // Combo` switches checkpoint AND sigma source, so the backend maps the
  // chosen name to that index (see FAMILY_CONFIGS["qwen21"]["base_models"]).
  // `fixedSteps` pins the count: the sigma schedule (a fixed ManualSigmas
  // list for the turbo checkpoint, computed sigmas for Omni) overrides
  // whatever the stepper sends, so the UI locks it instead of lying about
  // it. 8 normally, 9 with "Increase randomness" (the graph derives base+1).
  qwen21: {
    label: 'Qwen Image 2.1', steps: 8, vae: 16, varSteps: 9, fixedSteps: true,
  },
  // MOSS-Image: several checkpoints and a selectable TEXT ENCODER. The graph
  // exposes a Custom Combo (Qwen 3.5 9B / 4B) + TwoWaySwitch; the advanced
  // modal renders it as its own dropdown. Its graph also carries the
  // two-stage "Increase randomness" path, so the step budget grows by one
  // (8 normally, 9 with the toggle — the graph derives base+1). It is also
  // the only family with a real CFG guider, so the 👣 chip exposes 🎚️ CFG.
  moss: {
    label: 'MOSS Image', steps: 8, vae: 16, varSteps: 9,
    configurableCfg: true,
    textEncoders: ['Qwen 3.5 9B', 'Qwen 3.5 4B'],
    defaultTextEncoder: 'Qwen 3.5 4B',
  },
};

// ── Model-scoped LoRA configuration ───────
// LoRA files are grouped per model family/version on the ComfyUI host
// (`zit/`, `krea2/`, `flux2/`, `qwen21/`, `moss/`, `wan21/`, `wan22/`). A
// LoRA trained for one model cannot be applied to another: the editor hides
// the incompatible ones, so a config left over from the previous model would
// only show empty "— not available —" rows (and could still reach the API).
// Everything that reads/writes a LoRA config goes through these helpers so the
// active model decides which rows are valid.
function loraDirForGenerate(family) {
  return family === 'zimage' ? 'zit'
    : family === 'krea2' ? 'krea2'
    : family === 'qwen21' ? 'qwen21'
    : family === 'moss' ? 'moss'
    : 'flux2'; // flux2 default
}

function loraDirForEdit(family) {
  return family === 'qwen21' ? 'qwen21' : 'flux2';
}

// Directory part of a saved LoRA name, normalized (both separators, no
// leading ./) and lowercased. Mirrors the PurePosixPath shim in modal.js.
function loraDirOfName(name) {
  const clean = String(name == null ? '' : name)
    .replace(/[\\/]+/g, '/').replace(/^\.\//, '');
  const parts = clean.split('/').filter(Boolean);
  parts.pop();
  return parts.join('/').toLowerCase();
}

// Keep only the rows whose file lives in `dir` (the model's LoRA directory).
// Empty/blank names are dropped as well — same contract as parseLoraJson.
function loraRowsForDir(rows, dir) {
  const target = String(dir || '').toLowerCase();
  return (Array.isArray(rows) ? rows : []).filter(r => {
    const name = (r && typeof r === 'object') ? r.name : r;
    if (String(name == null ? '' : name).trim() === '') return false;
    return loraDirOfName(name) === target;
  });
}

// Filter a saved `lora_config` JSON string to the active model's directory.
// Used by the Generate/Edit request builders: a config persisted for another
// model can never be sent along with the new one.
function loraConfigForDir(json, dir) {
  let parsed = [];
  try { parsed = JSON.parse(json || '[]'); } catch (e) { parsed = []; }
  return JSON.stringify(loraRowsForDir(parsed, dir));
}

// Drop the LoRA configuration of a tool when its model changes. The other
// advanced values (variability, negative prompt, checkpoint, ...) stay.
function clearToolLoras(tab) {
  const store = window.advancedValues && window.advancedValues[tab];
  if (!store) return;
  delete store.lora;
  delete store.loraSets;
}

// Families of the Edit tab. Only the labels and the per-family step policy
// live here: the checkpoints of each family come from the API
// (/api/diffusion-models?family=...), exactly like in Generate.
// `fixedSteps` pins the step count the workflow's sigma schedule imposes
// (Qwen Image 2.1: 8 steps) and locks the stepper; ColorMatch and the
// Outpaint/Extend button are FLUX.2-only for now.
const EDIT_FAMILY_DEFAULTS = {
  flux2:  { label: 'FLUX.2 Klein',   steps: 6, fixedSteps: false },
  qwen21: { label: 'Qwen Image 2.1', steps: 8, fixedSteps: true },
};

// Bounds of the Generate 👣 Steps stepper; mirrors MIN_STEPS / MAX_STEPS in
// tools/generate.py (the backend rejects anything outside the range, so the
// clamping here is only a UI guard — a value the user can pick must reach the
// workflow unchanged).
const MIN_GEN_STEPS = 1;
const MAX_GEN_STEPS = 50;

// Families whose two-stage "Increase randomness" workflow is supported.
const VARIABILITY_STEPS = Object.fromEntries(
  Object.entries(FAMILY_DEFAULTS)
    .filter(([, d]) => d.varSteps > 0)
    .map(([key, d]) => [key, d.varSteps])
);
const VARIABILITY_FAMILIES = Object.keys(VARIABILITY_STEPS);

// Per-tab prompt text — each tab (generate/edit/video/face_swap) has its
// OWN textarea element (#promptInput<Cap>), so values never mix;
// promptsByTab mirrors them for localStorage persistence (storage.js).
// Face swap's prompt is OPTIONAL (appended after the workflow's built-in
// head_swap instructions), so it has its own key like the others.
let promptsByTab = {
  generate: '',
  edit: '',
  video: '',
  face_swap: '',
};

// The textarea of the ACTIVE tab (the only visible one). Falls back to any
// .prompt-input when currentTab has none (defensive).
// Last focused prompt field (main or Wan 2.1 fragment). The 🪄/✕ overlay
// buttons steal focus when clicked, so activePromptInput() cannot rely only
// on document.activeElement.
let lastPromptInput = null;
if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
  document.addEventListener('focusin', (e) => {
    const t = e.target;
    if (t && t.classList && (t.classList.contains('prompt-input') || t.classList.contains('prompt-extra-input'))) {
      lastPromptInput = t;
    }
  });
}

function activePromptInput() {
  // Wan 2.1 splits the video prompt into P1-P4. Refine/clear act on the
  // focused fragment field (or the last one focused before clicking the
  // overlay button); otherwise the main P1 field is active.
  if (currentTab === 'video') {
    const focused = document.activeElement;
    if (focused && focused.classList && focused.classList.contains('prompt-extra-input')) {
      return focused;
    }
    if (lastPromptInput && lastPromptInput.classList &&
        lastPromptInput.classList.contains('prompt-extra-input') &&
        !lastPromptInput.hidden) {
      return lastPromptInput;
    }
  }
  const id = { generate: 'promptInputGenerate', edit: 'promptInputEdit', video: 'promptInputVideo', face_swap: 'promptInputFaceSwap' }[currentTab];
  const el = id ? document.getElementById(id) : null;
  return el || document.querySelector('.prompt-input.active') || document.querySelector('.prompt-input');
}

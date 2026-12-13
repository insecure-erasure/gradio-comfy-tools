// ── Generate tab 🖼️ ────────────────────────
// POST /api/generate -> show result image + set result URL (chaining).

function generateImage() {
  const familyEl = document.getElementById('genModelFamily');
  const family = (familyEl && familyEl.options[familyEl.selectedIndex]?.getAttribute('data-key')) || 'zimage';
  const ar = document.getElementById('genAspectRatio')?.value || '2:3';
  const mp = document.getElementById('genMegapixel')?.value || 1;
  const steps = document.getElementById('genSteps')?.value || 9;
  const seedEl = document.getElementById('genSeed');
  const randomEl = document.getElementById('genSeedRandom');
  let seed;
  try {
    // Seeds are decimal strings: uint64 stays exact (see seed.js).
    seed = (randomEl && randomEl.checked)
      ? randomSeedValue(SEED_MAX.generate)
      : parseSeedInput(seedEl?.value, SEED_MAX.generate);
  } catch (err) {
    return showToast(err.message);
  }
  setSeedValue('generate', seed);
  const prompt = activePromptInput()?.value || '';
  // Advanced modal (⚙️): LoRA config + optional model override
  const adv = (window.advancedValues && window.advancedValues.generate) || {};
  // Only the LoRAs trained for this family are valid. Filter at request time
  // too: a stored config from another model (older session, family switched
  // before this guard existed) must never be injected into the workflow.
  const loraConfig = loraConfigForDir(adv.lora || '[]', loraDirForGenerate(family));
  // Checkpoint of the family, chosen in ⚙️ ("Model").
  const baseModel = baseModelForRequest(adv, family);
  // Text encoder, for the families whose graph exposes a selector (MOSS).
  const textEncoder = textEncoderForRequest(adv, family);
  // CFG, for the families whose guidance is not pinned at 1.0 (MOSS).
  const cfg = cfgForRequest(family);
  // "Increase randomness" only applies to the families whose workflow can be
  // split into two stages (VARIABILITY_FAMILIES, from FAMILY_DEFAULTS).
  const variability = !!adv.variability && VARIABILITY_FAMILIES.includes(family);
  const initialConditioning = variability ? (adv.initial_conditioning || '') : '';

  if (!prompt.trim()) return showToast('Please write a prompt first');

  const btn = document.getElementById('btnGenerate') || document.querySelector('#btnCol .btn-generate');
  const pane = document.getElementById('genOutputPane');
  const spinner = document.getElementById('genSpinner');
  if (btn) btn.disabled = true;
  pane.classList.add('busy');
  spinner.classList.add('show');
  showToast('Workflow submitted to ComfyUI...');
  startProgressPolling();
  setGeneratingUi(true, 'btnGenerate');

  // Shared finalize (normal fetch OR focus-recovery of a lost job).
  function finalizeGenerate(res) {
    applyResolvedSeed('generate', res.seed);
    showResult('genOutputPane', res, false);
    // Generated history: the result joins the lightbox gallery with its
    // generation prompt; session-scoped, survives the pane.
    addGeneratedEntry(res, prompt);
    lastGeneratedUrl = res.url;
    rememberGeneratedImage(res.url); // 🕘 source history (all source tabs)
    stopProgressPolling(); // captures the total duration BEFORE the hint is painted
    syncResultUrl('generate', { url: res.url });
    showToast('✨ Generated');
    if (btn) btn.disabled = false;
    pane.classList.remove('busy');
    spinner.classList.remove('show');
    setGeneratingUi(false);
  }
  registerRecoverHandler(finalizeGenerate);

  api('/api/generate', {
    family, prompt, aspect_ratio: ar, megapixel: parseFloat(mp),
    steps: parseInt(steps), seed, lora_config: loraConfig,
    base_model: baseModel, text_encoder: textEncoder,
    variability, initial_conditioning: initialConditioning,
    cfg,
  }).then(res => {
    finalizeGenerate(res);
  }).catch(err => {
    const isAbort = err && err.name === 'AbortError';
    if (!userCancelled && err && err.isHttp && err.status === 408) {
      // The backend's own wait timed out (a long job) — ComfyUI may
      // still be running and the WS listener records the result on
      // completion; enter recovery like a lost fetch.
      recoverPending = true;
      return;
    }
    if (!userCancelled && err && err.isHttp) {
      // The backend answered with a REAL failure (e.g. ComfyUI OOM /
      // validation error / unreachable) — the job is dead, nothing
      // will finish: terminal. .finally releases the UI.
      syncResultUrl('w+', null);
      showToast('❌ ' + (err.message || 'Generation failed'));
      return;
    }
    if (isAbort && !userCancelled) {
      recoverPending = true; // job still running — resolve on completion
      return;
    }
    if (!userCancelled) {
      // Transport error — the backend still polls ComfyUI and records the
      // result on completion; enter recovery (see video.js catch).
      recoverPending = true;
      showToast('⚠️ Connection lost — waiting for the result…');
      return;
    }
    syncResultUrl('w+', null);
    showToast('❌ ' + (isAbort ? (userCancelled ? 'Cancelled' : 'Timed out — try again') : (err.message || err)));
  }).finally(() => {
    userCancelled = false;
    if (!recoverPending) {
      stopProgressPolling();
      if (btn) btn.disabled = false;
      pane.classList.remove('busy');
      spinner.classList.remove('show');
      setGeneratingUi(false);
    }
  });
}

// ── Steppers ──────────────────────────────
function stepMp(delta) {
  const input = document.getElementById('genMegapixel');
  const val = parseFloat(input.value) + delta;
  const clamped = Math.round(Math.min(2, Math.max(0.1, val)) * 10) / 10;
  input.value = clamped;
  onModelFamilyChange();
  updatePromptChips();
}

// 🎚️ CFG: only the families whose workflow exposes a real guider value
// (MOSS) render the control. 0 is a valid value (no guidance); the bounds
// mirror tools/generate.py MIN_CFG / MAX_CFG and the face-swap stepper.
const MIN_GEN_CFG = 0;
const MAX_GEN_CFG = 8;
// MOSS CFG moves in 0.05 steps (the buttons and the number input share it).
const GEN_CFG_STEP = 0.05;
const GEN_CFG_UNITS = 1 / GEN_CFG_STEP; // 20

function _clampGenCfg(n) {
  if (!Number.isFinite(n)) return 1;
  const snapped = Math.round(n * GEN_CFG_UNITS) / GEN_CFG_UNITS;
  return Math.min(MAX_GEN_CFG, Math.max(MIN_GEN_CFG, snapped));
}

// Human-readable CFG: one decimal for values on the 0.1 grid, two only when
// the 0.05 step needs it (1.0, 1.05, 1.1, 1.15, 2.0) — no trailing zeros.
function formatGenCfg(n) {
  const v = _clampGenCfg(n);
  const tenths = Math.round(v * 10);
  return Math.abs(v * 10 - tenths) < 1e-9 ? v.toFixed(1) : v.toFixed(2);
}

function stepGenCfg(d) {
  const input = document.getElementById('genCfg');
  const current = parseFloat(input.value);
  input.value = formatGenCfg((Number.isFinite(current) ? current : 1) + d);
  updatePromptChips();
}
function onGenCfgInput() {
  // Do not rewrite the field while typing: type=number reports partial
  // decimals ("1.") as empty, and writing a value back would eat the dot.
  // The value is snapped/formatted on blur and clamped again on submit.
  updatePromptChips();
}
function onGenCfgBlur() {
  const input = document.getElementById('genCfg');
  const n = parseFloat(input.value);
  input.value = formatGenCfg(Number.isFinite(n) ? n : 1);
  updatePromptChips();
}

function stepSteps(delta) {
  const input = document.getElementById('genSteps');
  if (input.disabled) return; // fixed-step family (Qwen Image 2.1)
  const val = parseInt(input.value) + delta;
  const clamped = Math.min(MAX_GEN_STEPS, Math.max(MIN_GEN_STEPS, val));
  input.value = clamped;
  updatePromptChips();
}
function onStepsInput() {
  const input = document.getElementById('genSteps');
  if (input.disabled) return; // fixed-step family (Qwen Image 2.1)
  const v = parseInt(input.value);
  if (isNaN(v) || v < MIN_GEN_STEPS) input.value = MIN_GEN_STEPS;
  if (v > MAX_GEN_STEPS) input.value = MAX_GEN_STEPS;
  updatePromptChips();
}

// ── Seed + random toggle ──────────────────
function stepGenSeed(d) {
  const input = document.getElementById('genSeed');
  setSeedValue('generate', stepSeedInput(input.value, d, SEED_MAX.generate));
  updatePromptChips();
}
function onGenSeedInput() {
  const input = document.getElementById('genSeed');
  document.getElementById('genSeedRandom').checked = false;
  input.disabled = false;
  updatePromptChips();
}
function onSeedRandomToggle() {
  document.getElementById('genSeed').disabled = document.getElementById('genSeedRandom').checked;
  updatePromptChips();
}

// ── Model family -> auto steps + W/H calc ──
function onModelFamilyChange() {
  const sel = document.getElementById('genModelFamily');
  const previousFamily = toolbarValues.genFamily;
  toolbarValues.genFamily = sel.value;  // persist across tab switches

  // LoRA configs are model-scoped: when the toolbar "Model" (family) really
  // changes, drop the previous family's rows. Keeping them only left the
  // editor with empty "— not available —" placeholders (the new family's
  // dropdown excludes them) and risked sending an incompatible LoRA.
  if (previousFamily !== sel.value) clearToolLoras('generate');

  // "Increase randomness" is not available for every family: drop it when
  // the family changes away so a stale true can never reach the backend.
  if (!VARIABILITY_FAMILIES.includes(sel.value) && window.advancedValues?.generate) {
    window.advancedValues.generate.variability = false;
  }

  // Update steps input (variability mode has its own per-family default)
  syncVariabilitySteps();
  syncGenerateCfgVisibility();
  updatePromptChips();

  // Show/hide custom ratio fields (dead code in the mockup — kept for parity)
  const arSel = document.getElementById('genAspectRatio');
  const arOpt = arSel.options[arSel.selectedIndex];
  const customRow = document.getElementById('genCustomRatio');
  if (arOpt.getAttribute('data-w') === '0') {
    customRow.style.display = 'flex';
  } else {
    customRow.style.display = 'none';
  }

  // Update megapixel input
  const mpInput = document.getElementById('genMegapixel');
  const mp = parseFloat(mpInput.value);
  if (isNaN(mp) || mp < 0.1) mpInput.value = 0.1;
  if (mp > 2) mpInput.value = 2;

  recalcResolution();
}

// ── Checkpoint of the family (⚙️ "Model") ──
// A family may group several checkpoints that share the text encoder, VAE and
// technique (Qwen Image 2.1: the turbo checkpoint and Uncensored Omni). The
// list is served by the backend (family config ∩ what ComfyUI has installed).
// The choice is only honoured for the family it was made for: a file left over
// from another family must never reach the API (which would reject it).
function baseModelForRequest(adv, family) {
  return (adv && adv.base_family === family) ? (adv.base_model || '') : '';
}

// Text encoder choice for the families whose graph exposes a selector
// (MOSS-Image). Families with a single encoder never send it, so a stale
// choice from another family cannot reach the API.
function textEncoderForRequest(adv, family) {
  const defaults = FAMILY_DEFAULTS[family] || {};
  if (!defaults.textEncoders || !defaults.textEncoders.length) return '';
  return (adv && adv.text_encoder) || '';
}

// CFG for the families whose workflow exposes a guidance control (MOSS).
// The other families stay at their workflow's fixed 1.0; returning null
// means "do not send it" and keeps the backend default untouched.
function cfgForRequest(family) {
  const defaults = FAMILY_DEFAULTS[family] || {};
  if (!defaults.configurableCfg) return null;
  const input = document.getElementById('genCfg');
  return _clampGenCfg(parseFloat(input?.value));
}

// Show the 🎚️ CFG row only for the families that honour it. The value is
// kept across family switches; cfgForRequest never sends it for the rest.
function syncGenerateCfgVisibility() {
  const sel = document.getElementById('genModelFamily');
  const defaults = FAMILY_DEFAULTS[(sel && sel.value) || toolbarValues.genFamily] || {};
  const row = document.getElementById('genCfgRow');
  if (row) row.style.display = defaults.configurableCfg ? 'flex' : 'none';
}

// Steps default for the active family, taking the variability workflow's own
// budget into account (Z-Image 10 in variability mode, Krea 2 9). Called on
// family changes and when the advanced modal flips the checkbox.
//
// Families flagged `fixedSteps` (Qwen Image 2.1 / Omni) get the stepper
// LOCKED at their pinned count: the workflow's sigma schedule overrides it
// server-side, so letting the user spin the number would only misreport what
// actually runs.
function syncVariabilitySteps() {
  const sel = document.getElementById('genModelFamily');
  if (!sel) return;
  const defaults = FAMILY_DEFAULTS[sel.value] || {};
  const adv = (window.advancedValues && window.advancedValues.generate) || {};
  const on = !!adv.variability && VARIABILITY_FAMILIES.includes(sel.value);
  const fallback = parseInt(defaults.steps) || 8;
  const steps = on ? (parseInt(defaults.varSteps) || fallback) : fallback;
  const input = document.getElementById('genSteps');
  if (input) {
    input.value = steps;
    input.disabled = !!defaults.fixedSteps;
    input.title = defaults.fixedSteps
      ? 'Fixed by the model\'s sigma schedule (8 steps, 9 with Increase randomness)'
      : '';
  }
}

function recalcResolution() {
  const sel = document.getElementById('genModelFamily');
  const defaults = FAMILY_DEFAULTS[sel.value] || {};
  const vaeScale = parseInt(defaults.vae) || 16;

  const arSel = document.getElementById('genAspectRatio');
  const arOpt = arSel.options[arSel.selectedIndex];

  let wRatio, hRatio;
  if (arOpt.getAttribute('data-w') === '0') {
    // Custom ratio — read from the custom inputs
    const customInputs = document.querySelectorAll('#genCustomRatio input');
    wRatio = parseInt(customInputs[0]?.value) || 16;
    hRatio = parseInt(customInputs[1]?.value) || 9;
  } else {
    wRatio = parseInt(arOpt.getAttribute('data-w'));
    hRatio = parseInt(arOpt.getAttribute('data-h'));
  }

  const mp = parseFloat(document.getElementById('genMegapixel').value);
  const totalPixels = mp * 1_000_000;

  // w = sqrt(totalPixels * wRatio / hRatio)
  const rawW = Math.sqrt(totalPixels * wRatio / hRatio);
  const rawH = rawW * hRatio / wRatio;

  // Round to nearest multiple of vae_scale_factor
  const w = Math.max(vaeScale, Math.round(rawW / vaeScale) * vaeScale);
  const h = Math.max(vaeScale, Math.round(rawH / vaeScale) * vaeScale);

  document.getElementById('genWidth').textContent = w;
  document.getElementById('genHeight').textContent = h;
  updatePromptChips();
}

// ── ↺ Reset ───────────────────────────────
function resetGenerate() {
  // If a generation is running, cancel the backend job and stop the live
  // preview/progress polling so the reset leaves a clean pane: the
  // placeholder is recreated below and nothing (preview or result)
  // reappears over it.
  cancelIfRunning();

  const family = document.getElementById('genModelFamily');
  if (family) family.selectedIndex = 0;
  const ar = document.getElementById('genAspectRatio');
  if (ar) ar.selectedIndex = 0;
  document.getElementById('genMegapixel').value = '1';
  document.getElementById('genSteps').value = '9';
  const cfgInput = document.getElementById('genCfg');
  if (cfgInput) cfgInput.value = '1.0';
  setSeedValue('generate', '0');
  document.getElementById('genSeedRandom').checked = true;
  document.getElementById('genSeed').disabled = true;
  onModelFamilyChange(); // auto-steps + recalc W/H

  // Clear output and restore the placeholder
  const pane = document.getElementById('genOutputPane');
  clearPane('genOutputPane');
  syncResultUrl('generate', null); // no image shown — no URL hint
  const ph = document.createElement('div');
  ph.className = 'output-placeholder';
  ph.innerHTML = '<div class="icon">🖼️</div><p>Your generated image<br>will appear here</p>' +
                 '<p style="font-size:.75rem;margin-top:6px;">Click to open lightbox</p>';
  pane.insertBefore(ph, pane.firstChild);
  showToast('Generate parameters reset');
}

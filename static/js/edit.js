// ── Edit tab 🖍️ ───────────────────────────
// POST /api/edit (mode: edit | restore | extend | crop | adjust) -> before/after compare slider.

// ── Extend padding controls ────────────────
// The padding/feathering controls live in the ⛶ chip popover. A plain click
// changes one pixel; holding the stepper accelerates through powers of two.
const EDIT_PAD_IDS = {
  top: 'editPadTop', bottom: 'editPadBottom', left: 'editPadLeft', right: 'editPadRight',
};
const EDIT_PAD_MAX = 1024;
const EDIT_FEATHER_ID = 'editFeather';
const EDIT_FEATHER_MAX = 256;
const EDIT_PAD_STEP_SIZES = [1, 2, 4, 8, 16, 32, 64];
const EDIT_FEATHER_STEP_SIZES = [1, 2, 4, 8, 16];
// ColorMatch strength (0 = off, 1 = full): the Edit tab uses one value for
// Edit / Restore / Extend.
const EDIT_COLOR_MATCH_ID = 'editColorMatch';
const EDIT_COLOR_MATCH_DEFAULT = 0.25;
// Extend's default: a softer match than a full transfer (1.0) preserves the
// source palette without pulling the new canvas too aggressively toward it.
const EDIT_EXTEND_COLOR_MATCH_DEFAULT = 0.5;

// Live Extend preview. The dashed frame is the FINAL canvas (centered in
// the pane) and the source image sits at its REAL padding offset inside it,
// so asymmetric padding is visible. The frame/guide are static markup in
// tab_edit.html (#editExtendPreview). It is persistent while Edit has a
// source and any padding: closing the ⛶ popover / portrait prompt modal
// must NOT hide it (the user needs to see the result after applying).
// `bottom` leaves room for the source URL field + 📁/🔗 buttons.
const EXTEND_PREVIEW_SAFE = { left: 12, right: 12, top: 12, bottom: 92 };
let _extendPreviewRaf = 0;

let _editStepCfg = null;
let _editStepTimer = null;
let _editStepInterval = null;
let _editStepGuarded = false;

function getEditPadValue(field) {
  const el = document.getElementById(EDIT_PAD_IDS[field]);
  const n = parseInt(el?.value, 10);
  return Number.isFinite(n) ? Math.min(EDIT_PAD_MAX, Math.max(0, n)) : 0;
}

function getEditFeatherValue() {
  const el = document.getElementById(EDIT_FEATHER_ID);
  const n = parseInt(el?.value, 10);
  return Number.isFinite(n) ? Math.min(EDIT_FEATHER_MAX, Math.max(0, n)) : 0;
}

function _setEditStepValue(field, value) {
  const isFeather = field === 'feather';
  const id = isFeather ? EDIT_FEATHER_ID : EDIT_PAD_IDS[field];
  const max = isFeather ? EDIT_FEATHER_MAX : EDIT_PAD_MAX;
  const el = document.getElementById(id);
  if (!el) return;
  el.value = String(Math.min(max, Math.max(0, Math.trunc(value))));
  if (!isFeather) _autoSetExtendColorMatch();
  updatePromptChips();
}

function _stepEditValue(field, delta) {
  const current = field === 'feather' ? getEditFeatherValue() : getEditPadValue(field);
  _setEditStepValue(field, current + delta);
}

function _editRepeat() {
  const c = _editStepCfg;
  if (!c) { stopEditPadStep(); return; }
  c.ticks++;
  const stage = Math.min(Math.floor((c.ticks - 1) / 8), c.stepSizes.length - 1);
  _stepEditValue(c.field, c.delta * c.stepSizes[stage]);
  const ms = Math.max(25, 80 - c.ticks * 2);
  clearInterval(_editStepInterval);
  _editStepInterval = setInterval(_editRepeat, ms);
}

function _ensureEditStepGuards() {
  if (_editStepGuarded) return;
  _editStepGuarded = true;
  document.addEventListener('pointerup', stopEditPadStep);
  document.addEventListener('pointercancel', stopEditPadStep);
  window.addEventListener('blur', stopEditPadStep);
}

function _startEditStep(field, delta, stepSizes, ev) {
  if (ev) ev.preventDefault(); // no text selection / focus steal on hold
  _ensureEditStepGuards();
  stopEditPadStep();
  _stepEditValue(field, delta); // instant first step (plain click = 1 px)
  _editStepCfg = { field, delta, stepSizes, ticks: 0 };
  _editStepTimer = setTimeout(() => {
    _editStepInterval = setInterval(_editRepeat, 80);
  }, 400);
}

function startEditPadStep(field, delta, ev) {
  _startEditStep(field, delta, EDIT_PAD_STEP_SIZES, ev);
}

function startEditFeatherStep(delta, ev) {
  _startEditStep('feather', delta, EDIT_FEATHER_STEP_SIZES, ev);
}

function stopEditPadStep() {
  if (_editStepTimer) { clearTimeout(_editStepTimer); _editStepTimer = null; }
  if (_editStepInterval) { clearInterval(_editStepInterval); _editStepInterval = null; }
  _editStepCfg = null;
}

function onEditPadInput(field) {
  const id = EDIT_PAD_IDS[field];
  const el = document.getElementById(id);
  if (!el) return;
  const n = parseInt(el.value, 10);
  el.value = String(Number.isFinite(n) ? Math.min(EDIT_PAD_MAX, Math.max(0, n)) : 0);
  _autoSetExtendColorMatch();
  updatePromptChips();
}

function onEditFeatherInput() {
  const el = document.getElementById(EDIT_FEATHER_ID);
  if (!el) return;
  const n = parseInt(el.value, 10);
  el.value = String(Number.isFinite(n) ? Math.min(EDIT_FEATHER_MAX, Math.max(0, n)) : 0);
  updatePromptChips();
}

function readEditExtendParams() {
  return {
    left: getEditPadValue('left'),
    top: getEditPadValue('top'),
    right: getEditPadValue('right'),
    bottom: getEditPadValue('bottom'),
    feathering: getEditFeatherValue(),
  };
}

// ⛶ popover footer: values are live, so Apply just closes the popover and,
// in portrait, the fullscreen prompt modal — revealing the persistent
// preview over the output pane. Reset restores the extend defaults (all
// padding to 0, feathering to 40); the global ↺ reset does the same for the
// whole Edit tab.
function applyEditExtend() {
  if (typeof closeChipPopover === 'function') closeChipPopover();
  if (typeof closePromptModal === 'function') closePromptModal();
  updateEditExtendPreview();
}

function resetEditExtend() {
  Object.values(EDIT_PAD_IDS).forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '0';
  });
  const feather = document.getElementById(EDIT_FEATHER_ID);
  if (feather) feather.value = '40';
  updatePromptChips();
  if (typeof savePersistedState === 'function') savePersistedState();
}

// Mirror ImageScaleToTotalPixels (ComfyUI counts a "megapixel" as 1024²).
function scaleToTotalPixels(width, height, megapixels) {
  const total = megapixels * 1024 * 1024;
  const scale = Math.sqrt(total / (width * height));
  return [Math.round(width * scale), Math.round(height * scale)];
}

function estimateExtendOutputDims(source, params) {
  const [workWidth, workHeight] = scaleToTotalPixels(source.width, source.height, 1.5);
  const paddedWidth = workWidth + params.left + params.right;
  const paddedHeight = workHeight + params.top + params.bottom;

  if (source.width * source.height > 1000000) {
    // The workflow restores the source density on the extended canvas.
    const outWidth = Math.min(16384, Math.max(1, Math.trunc(source.width * paddedWidth / workWidth)));
    const outHeight = Math.min(16384, Math.max(1, Math.trunc(source.height * paddedHeight / workHeight)));
    return [outWidth, outHeight];
  }

  // Below 1 MP the workflow keeps the ~1 MP decoded output; Flux2's empty
  // latent rounds the working dimensions down to a multiple of 16.
  const [scaledWidth, scaledHeight] = scaleToTotalPixels(paddedWidth, paddedHeight, 1.0);
  return [
    Math.max(16, Math.floor(scaledWidth / 16) * 16),
    Math.max(16, Math.floor(scaledHeight / 16) * 16),
  ];
}

function updateEditExtendInfo() {
  const sourceEl = document.getElementById('editExtendSourceDims');
  const outputEl = document.getElementById('editExtendOutputDims');
  const source = typeof getSourceDimensions === 'function' ? getSourceDimensions('edit') : null;
  if (sourceEl) sourceEl.textContent = source ? `${source.width} × ${source.height}` : '—';
  if (outputEl) {
    if (!source) {
      outputEl.textContent = '—';
    } else {
      const [outWidth, outHeight] = estimateExtendOutputDims(source, readEditExtendParams());
      outputEl.textContent = `${outWidth} × ${outHeight}`;
    }
  }
  // The live frame follows the same controls + source dimensions.
  updateEditExtendPreview();
}

// ── Live Extend preview ────────────────────
// Geometry of the dashed frame drawn over the source preview whenever Edit
// has a source image and at least one padding edge. Padding is expressed in
// pixels of the 1.5 MP WORKING
// canvas (the workflow scales the source before padding it), so it must be
// converted to source-image pixels: pad_src = pad_work * src / work.
function _extendPreviewGeometry(pane) {
  const img = pane.querySelector('img.source-preview');
  if (!img || !img.naturalWidth || !img.naturalHeight) return null;

  const params = readEditExtendParams();
  if (!(params.left || params.top || params.right || params.bottom)) return null;

  const srcW = img.naturalWidth;
  const srcH = img.naturalHeight;
  const [workW, workH] = scaleToTotalPixels(srcW, srcH, 1.5);

  // x and y are converted independently (the workflow's source-density
  // restore uses the same original/pre-pad ratio per axis).
  const pl = params.left * srcW / workW;
  const pr = params.right * srcW / workW;
  const pt = params.top * srcH / workH;
  const pb = params.bottom * srcH / workH;

  const extW = srcW + pl + pr;
  const extH = srcH + pt + pb;

  const safe = EXTEND_PREVIEW_SAFE;
  const availW = pane.clientWidth - safe.left - safe.right;
  const availH = pane.clientHeight - safe.top - safe.bottom;
  if (availW <= 0 || availH <= 0) return null;

  // Fit the EXTENDED canvas in the free area (the source shrinks with it),
  // so even the maximum padding stays fully visible.
  const scale = Math.min(availW / extW, availH / extH);
  if (!(scale > 0)) return null;

  const frameW = extW * scale;
  const frameH = extH * scale;

  return {
    img,
    frameLeft: safe.left + (availW - frameW) / 2,
    frameTop: safe.top + (availH - frameH) / 2,
    frameW,
    frameH,
    // Strategy B: the source's real offset inside the frame.
    srcLeft: pl * scale,
    srcTop: pt * scale,
    srcW: srcW * scale,
    srcH: srcH * scale,
  };
}

function clearEditExtendPreview() {
  const pane = document.getElementById('editOutputPane');
  const box = document.getElementById('editExtendPreview');
  if (box) box.style.display = 'none';
  if (!pane) return;
  pane.classList.remove('extend-previewing');
  pane.querySelectorAll('img.source-preview[data-extend-preview]').forEach(img => {
    img.style.position = '';
    img.style.width = '';
    img.style.height = '';
    img.style.left = '';
    img.style.top = '';
    img.style.margin = '';
    delete img.dataset.extendPreview;
  });
}

function updateEditExtendPreview() {
  const pane = document.getElementById('editOutputPane');
  const box = document.getElementById('editExtendPreview');
  if (!pane || !box) return;

  // Persistent on the Edit tab: the padding controls live inside the ⛶
  // popover, which in portrait is itself inside the fullscreen prompt modal.
  // Tying the frame to the popover made it disappear as soon as the modal
  // was closed (the only way to see the output pane on a phone). Keep it
  // alive while the source and padding exist; clear only when the geometry
  // no longer applies (no source, all edges 0, result/source changes).
  const active = currentTab === 'edit';
  const geom = active ? _extendPreviewGeometry(pane) : null;
  if (!geom) { clearEditExtendPreview(); return; }

  box.style.display = 'block';
  box.style.left = geom.frameLeft + 'px';
  box.style.top = geom.frameTop + 'px';
  box.style.width = geom.frameW + 'px';
  box.style.height = geom.frameH + 'px';

  const guide = document.getElementById('editExtendPreviewSource');
  if (guide) {
    guide.style.left = geom.srcLeft + 'px';
    guide.style.top = geom.srcTop + 'px';
    guide.style.width = geom.srcW + 'px';
    guide.style.height = geom.srcH + 'px';
  }

  // Reposition the actual preview image inside the frame. Absolute so it no
  // longer participates in the pane's flex centering; clearing restores it.
  Object.assign(geom.img.style, {
    position: 'absolute',
    width: geom.srcW + 'px',
    height: geom.srcH + 'px',
    left: (geom.frameLeft + geom.srcLeft) + 'px',
    top: (geom.frameTop + geom.srcTop) + 'px',
    margin: '0',
  });
  geom.img.dataset.extendPreview = '1';
  pane.classList.add('extend-previewing');
}

// Keep the frame in sync on window resize / rotation / relayout. rAF
// coalesces the rapid updates from the accelerated steppers.
function scheduleEditExtendPreview() {
  if (_extendPreviewRaf) return;
  _extendPreviewRaf = requestAnimationFrame(() => {
    _extendPreviewRaf = 0;
    updateEditExtendPreview();
  });
}

window.addEventListener('resize', scheduleEditExtendPreview);
if (typeof ResizeObserver === 'function') {
  const _editPane = document.getElementById('editOutputPane');
  if (_editPane) new ResizeObserver(scheduleEditExtendPreview).observe(_editPane);
}

// Edit's compare presentation in the NORMAL view is ALWAYS the
// Original | Result toggle (never the draggable slider) — the shared
// implementation lives in static/js/pane-compare.js. This wrapper keeps the
// historical name used by the rest of edit.js (recovery paths).
function configureEditExtendToggle(enabled, resultLabel) {
  configurePaneCompare('edit', enabled, resultLabel);
}

// The checkpoint chosen in ⚙️ is only meaningful for the family it was chosen
// for: a file left over from another family would be rejected by the API.
function editBaseModelForRequest(adv, family) {
  return (adv && adv.base_family === family) ? (adv.base_model || '') : '';
}

// ── Model family (FLUX.2 Klein / Qwen Image 2.1) ──
// The Qwen edit graph fixes its sigma schedule (8 steps), has no ColorMatch
// node and cannot outpaint yet, so those controls are locked/disabled instead
// of being accepted and silently ignored.
function onEditFamilyChange() {
  const sel = document.getElementById('editModelFamily');
  if (!sel) return;
  const previousFamily = toolbarValues.editFamily;
  toolbarValues.editFamily = sel.value;
  // LoRAs are scoped to the model family (`flux2/` vs `qwen21/`): a config
  // from the previous family would show empty "— not available —" rows and
  // could still be sent. Drop it on a real change; other advanced values stay.
  if (previousFamily !== sel.value) clearToolLoras('edit');
  const defaults = EDIT_FAMILY_DEFAULTS[sel.value] || {};
  const qwen = !!(defaults.fixedSteps);

  // Steps: pinned by the schedule for Qwen, editable for FLUX.2.
  const steps = document.getElementById('editSteps');
  if (steps) {
    if (qwen) {
      steps.value = String(defaults.steps || 8);
      steps.disabled = true;
      steps.title = 'Fixed by the model\'s sigma schedule (8 steps)';
    } else {
      steps.disabled = false;
      steps.title = '';
      if (qwen === false && parseInt(steps.value, 10) === 8) {
        steps.value = String(defaults.steps || 6);
      }
    }
    _setStepperDisabled(steps);
  }

  // ColorMatch: FLUX.2 node only. Forced to 0 so the chip cannot show a
  // strength that will not be applied.
  const cm = document.getElementById(EDIT_COLOR_MATCH_ID);
  if (cm) {
    if (qwen) _setEditColorMatchValue(0);
    cm.disabled = qwen;
    cm.title = qwen ? 'Not available for Qwen Image 2.1' : '';
    _setStepperDisabled(cm);
  }

  applyEditFamilyControls();
  updatePromptChips();
}

// Outpaint (🧩 Extend + the ⛶ chip) is not available for the Qwen family.
// Kept separate from onEditFamilyChange() because renderPromptChips() rebuilds
// the chip buttons on every tab switch and must re-apply the state.
function applyEditFamilyControls() {
  const defaults = EDIT_FAMILY_DEFAULTS[toolbarValues.editFamily] || {};
  const qwen = !!(defaults && defaults.fixedSteps);
  const extBtn = document.getElementById('btnExtend');
  if (extBtn) {
    extBtn.disabled = qwen;
    extBtn.title = qwen ? 'Outpaint is not available for Qwen Image 2.1' : 'Extend image';
  }
  const extChip = document.getElementById('chipExtend');
  if (extChip) {
    extChip.disabled = qwen;
    extChip.title = qwen
      ? 'Outpaint is not available for Qwen Image 2.1'
      : 'Extend canvas (padding and feathering)';
    extChip.classList.toggle('is-disabled', qwen);
  }
}

// Disable the −/+ buttons of a stepper whose input is locked (they are
// pointer-driven, so `input.disabled` alone does not stop them).
function _setStepperDisabled(input) {
  const box = input && input.closest ? input.closest('.stepper') : null;
  if (!box) return;
  box.querySelectorAll('button').forEach(b => { b.disabled = !!input.disabled; });
}

function generateEdit(forceMode) {
  const src = getSourceUrl('edit');
  if (!src) return showToast('No source image — paste a URL or use 🔗/📁');
  rememberSourceHistory('edit', src);
  const mode = forceMode || 'edit';
  // Restore does not use ColorMatch for now: make the control reflect the
  // actual run (0) so the chip cannot show a misleading strength.
  if (mode === 'restore') _setEditColorMatchValue(0);
  const extendParams = mode === 'extend' ? readEditExtendParams() : null;
  if (extendParams && !(extendParams.left || extendParams.top || extendParams.right || extendParams.bottom)) {
    return showToast('Set at least one edge to extend');
  }
  const steps = parseInt(document.getElementById('editSteps')?.value) || 6;
  const seedEl = document.getElementById('editSeed');
  const randomEl = document.getElementById('editSeedRandom');
  let seed;
  try {
    // Seeds are decimal strings: uint64 stays exact (see seed.js).
    seed = (randomEl && randomEl.checked)
      ? randomSeedValue(SEED_MAX.edit)
      : parseSeedInput(seedEl?.value, SEED_MAX.edit);
  } catch (err) {
    return showToast(err.message);
  }
  setSeedValue('edit', seed);
  const prompt = activePromptInput()?.value || '';
  // Advanced modal (⚙️): LoRA config + checkpoint of the family
  const adv = (window.advancedValues && window.advancedValues.edit) || {};
  const family = toolbarValues.editFamily || 'flux2';
  // Only LoRAs under the active family's directory are compatible; filter at
  // request time so a config left over from another model is never injected.
  const loraConfig = loraConfigForDir(adv.lora || '[]', loraDirForEdit(family));
  const baseModel = editBaseModelForRequest(adv, family);

  const triggerId = mode === 'restore' ? 'btnRestore' : mode === 'extend' ? 'btnExtend' : 'btnEdit';
  const pane = document.getElementById('editOutputPane');
  const spinner = document.getElementById('editSpinner');
  const btn = document.getElementById(triggerId) || document.querySelector('#btnCol .btn-generate');
  if (btn) btn.disabled = true;
  pane.classList.add('busy');
  spinner.classList.add('show');
  setGenerating(pane, true);
  const modeLabel = mode === 'restore' ? 'Restore' : mode === 'extend' ? 'Extend' : 'Edit';
  showToast(modeLabel + ' submitted to ComfyUI...');
  startProgressPolling({ mode, source: src });
  setGeneratingUi(true, triggerId);

  // Shared finalize (normal fetch OR focus-recovery of a lost job).
  function finalizeEdit(res) {
    applyResolvedSeed('edit', res.seed);
    // Compare slider: source (before) vs edited (after) — this IS the result.
    const beforeEl = document.getElementById('editBefore');
    const afterEl = document.getElementById('editAfter');
    const cmp = document.getElementById('editCompare');
    if (beforeEl && afterEl) {
      // The AFTER label follows the mode (Edit / Restore / Extend).
      const afterLabel = document.getElementById('editCompareAfterLabel');
      if (afterLabel) afterLabel.textContent = mode === 'restore' ? 'Restored' : mode === 'extend' ? 'Extended' : 'Edited';
      // Resolve the source through the SAME-ORIGIN proxy (/media) — the
      // pane cannot load the ComfyUI host URL directly (CORS/host
      // validation). beforeProxyUrl handles external URLs, /media/..,
      // {base}/view?.. and bare temp filenames.
      const beforeSrc = beforeProxyUrl(src);
      beforeEl.src = beforeSrc;
      afterEl.src = res.display;
      cmp.style.setProperty('--p', '50%');
      cmp.style.display = '';
      // The NORMAL view is always the toggle (one image at a time); only
      // the fullscreen gallery varies its presentation per kind.
      configureEditExtendToggle(true, mode === 'restore' ? 'Restored' : mode === 'extend' ? 'Extended' : 'Edited');
      // Gallery marker: the edited/restored result joins the compare
      // gallery (identity = AFTER image); kind is the actual mode.
      cmp.dataset.gallery = '1';
      cmp.dataset.kind = mode; // 'edit' | 'restore' | 'extend'
      cmp.dataset.prompt = prompt;
      // Compare gallery: register the comparison in the session registry.
      addCompareEntry({
        src: res.display,
        before: beforeSrc,
        prompt,
        kind: mode, // 'edit' | 'restore' | 'extend'
        tab: 'edit',
      });
      // Generated history: an edit/restore APPENDS a new entry — the
      // original generation stays in the gallery (the edited image is a new
      // image). The edit/restore text is the bottom caption; if the source
      // was a gallery image, its prompt becomes the badge hover hint.
      appendTransformedEntry(res, prompt, mode === 'restore' ? 'restored' : mode === 'extend' ? 'extended' : 'edited', src);
    }
    // Hide any plain result image; the compare slider is the display. The
    // live Extend frame goes with the source preview (the static overlay
    // would otherwise stay floating over the result).
    clearEditExtendPreview();
    pane.querySelectorAll('.result-img, .output-placeholder, .source-preview, .source-dimensions').forEach(el => el.remove());
    lastGeneratedUrl = res.url;
    rememberGeneratedImage(res.url); // 🕘 source history (all source tabs)
    stopProgressPolling(); // captures the total duration BEFORE the hint is painted
    syncResultUrl('edit', { url: res.url });
    showToast(mode === 'restore' ? '✨ Restored' : mode === 'extend' ? '✨ Extended' : '✨ Edited');
    if (btn) btn.disabled = false;
    pane.classList.remove('busy');
    spinner.classList.remove('show');
    setGenerating(pane, false);
    setGeneratingUi(false);
  }
  registerRecoverHandler(finalizeEdit);

  const payload = {
    image: src, mode, family, base_model: baseModel, prompt, steps, seed,
    lora_config: loraConfig,
    // ColorMatch is FLUX.2-only: the Qwen graph has no node for it.
    color_match: family === 'flux2' ? getEditColorMatchValue() : 0,
  };
  if (extendParams) Object.assign(payload, extendParams);
  api('/api/edit', payload).then(res => {
    finalizeEdit(res);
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
      setGenerating(pane, false);
      setGeneratingUi(false);
    }
  });
}

// ── Canvas tools (Crop / Adjust) ────────────
// Neither is a generation action: their triggers live on the output pane
// and open a shared editor (inline on desktop, fullscreen on the stacked
// layout). The target is the image currently being shown: the active
// compare side, or the source preview/field.
function _editBackendValue(value) {
  value = (value || '').trim();
  if (!value) return '';
  // The editor/pane uses the same-origin /media proxy; the workflow loader
  // needs a ComfyUI filename or an absolute URL.
  if (/^\/media\//.test(value) && typeof fullComfyUrl === 'function') {
    return fullComfyUrl({ src: value });
  }
  return value;
}

function _editImageTarget() {
  const pane = document.getElementById('editOutputPane');
  if (!pane) return null;

  const compare = document.getElementById('editCompare');
  const compareVisible = !!(compare && compare.style.display !== 'none');
  const entry = typeof paneCurrentEntry === 'function' ? paneCurrentEntry('edit') : null;
  if (compareVisible) {
    const showOriginal = compare.classList.contains('show-original');
    let value = '';
    let display = '';
    if (entry) {
      value = showOriginal ? (entry.before || entry.src) : (entry.url || entry.src);
      display = showOriginal ? (entry.before || entry.src) : entry.src;
    } else {
      // DOM fallback for a restored slider whose registry entry is gone.
      const img = document.getElementById(showOriginal ? 'editBefore' : 'editAfter');
      value = (img && img.getAttribute('src')) || '';
      display = value;
    }
    if (!value) return null;
    return {
      image: _editBackendValue(value),
      proxy: display || (typeof proxiedSrc === 'function' ? proxiedSrc(value) : value),
      label: showOriginal ? 'Original' : 'Result',
    };
  }

  const src = getSourceUrl('edit');
  if (src) {
    return {
      image: _editBackendValue(src),
      proxy: typeof proxiedSrc === 'function' ? proxiedSrc(src) : src,
      label: 'Source',
    };
  }

  // Fallback for a DOM result whose registry entry is missing (e.g. a
  // restored slider whose compare entry was dropped).
  const result = pane.querySelector('img.result-img');
  const value = (result && (result.currentSrc || result.src)) || lastGeneratedUrl || '';
  if (value) {
    return {
      image: _editBackendValue(value),
      proxy: value,
      label: 'Result',
    };
  }
  return null;
}

function openEditCrop() {
  if (typeof cropEditorIsOpen === 'function' && cropEditorIsOpen()) return;
  if (typeof adjustEditorIsOpen === 'function' && adjustEditorIsOpen()) return;
  const pane = document.getElementById('editOutputPane');
  if (pane && pane.classList.contains('generating')) {
    return showToast('Wait for the current job to finish');
  }
  const target = _editImageTarget();
  if (!target) return showToast('Load an image first');
  if (typeof openCropEditor !== 'function') return;
  openCropEditor({
    image: target.image,
    proxy: target.proxy,
    onApply: payload => submitCrop(target, payload),
  });
}

function submitCrop(target, payload) {
  const pane = document.getElementById('editOutputPane');
  const spinner = document.getElementById('editSpinner');
  const btn = document.getElementById('editCropBtn');
  if (pane) pane.classList.add('busy');
  if (spinner) spinner.classList.add('show');
  if (btn) btn.disabled = true;
  setGenerating(pane, true);
  setGeneratingUi(true, null);
  showToast('Cropping…');
  startProgressPolling({ mode: 'crop', source: target.image });

  function finalizeCrop(res) {
    if (!res || !res.display) return;
    const beforeEl = document.getElementById('editBefore');
    const afterEl = document.getElementById('editAfter');
    const cmp = document.getElementById('editCompare');
    if (beforeEl && afterEl && cmp) {
      const afterLabel = document.getElementById('editCompareAfterLabel');
      if (afterLabel) afterLabel.textContent = 'Cropped';
      beforeEl.src = target.proxy;
      afterEl.src = res.display;
      cmp.style.setProperty('--p', '50%');
      cmp.style.display = '';
      configureEditExtendToggle(true, 'Cropped');
      cmp.dataset.gallery = '1';
      cmp.dataset.kind = 'crop';
      cmp.dataset.prompt = '';
      addCompareEntry({
        src: res.display,
        before: target.proxy,
        prompt: '',
        kind: 'crop',
        tab: 'edit',
      });
      appendTransformedEntry(res, '', 'cropped', target.image);
    }
    clearEditExtendPreview();
    if (pane) {
      pane.querySelectorAll('.result-img, .output-placeholder, .source-preview, .source-dimensions')
        .forEach(el => el.remove());
    }
    lastGeneratedUrl = res.url;
    rememberGeneratedImage(res.url);
    stopProgressPolling();
    if (typeof syncResultUrl === 'function') syncResultUrl('edit', { url: res.url });
    showToast('✨ Cropped');
    if (btn) btn.disabled = false;
    if (pane) pane.classList.remove('busy');
    if (spinner) spinner.classList.remove('show');
    setGenerating(pane, false);
    setGeneratingUi(false);
  }
  registerRecoverHandler(finalizeCrop);

  api('/api/edit', {
    mode: 'crop',
    image: target.image,
    x: payload.x,
    y: payload.y,
    width: payload.width,
    height: payload.height,
  }).then(res => {
    finalizeCrop(res);
  }).catch(err => {
    const isAbort = err && err.name === 'AbortError';
    if (!userCancelled && err && err.isHttp && err.status === 408) {
      // The backend timed out waiting, but ComfyUI may still finish; the
      // WS listener records it and the recovery path attaches it.
      recoverPending = true;
      return;
    }
    if (!userCancelled && err && err.isHttp) {
      syncResultUrl('edit', null);
      showToast('❌ ' + (err.message || 'Crop failed'));
      return;
    }
    if (isAbort && !userCancelled) {
      recoverPending = true;
      return;
    }
    if (!userCancelled) {
      recoverPending = true;
      showToast('⚠️ Connection lost — waiting for the result…');
      return;
    }
    syncResultUrl('edit', null);
    showToast('❌ ' + (isAbort ? (userCancelled ? 'Cancelled' : 'Timed out — try again') : (err.message || err)));
  }).finally(() => {
    userCancelled = false;
    if (!recoverPending) {
      stopProgressPolling();
      if (btn) btn.disabled = false;
      if (pane) pane.classList.remove('busy');
      if (spinner) spinner.classList.remove('show');
      setGenerating(pane, false);
      setGeneratingUi(false);
    }
  });
}

function openEditAdjust() {
  if (typeof adjustEditorIsOpen === 'function' && adjustEditorIsOpen()) return;
  if (typeof cropEditorIsOpen === 'function' && cropEditorIsOpen()) return;
  const pane = document.getElementById('editOutputPane');
  if (pane && pane.classList.contains('generating')) {
    return showToast('Wait for the current job to finish');
  }
  const target = _editImageTarget();
  if (!target) return showToast('Load an image first');
  if (typeof openAdjustEditor !== 'function') return;
  openAdjustEditor({
    image: target.image,
    proxy: target.proxy,
    onApply: payload => submitAdjust(target, payload),
  });
}

function submitAdjust(target, payload) {
  const pane = document.getElementById('editOutputPane');
  const spinner = document.getElementById('editSpinner');
  const btn = document.getElementById('editAdjustBtn');
  if (pane) pane.classList.add('busy');
  if (spinner) spinner.classList.add('show');
  if (btn) btn.disabled = true;
  setGenerating(pane, true);
  setGeneratingUi(true, null);
  showToast('Adjusting…');
  startProgressPolling({ mode: 'adjust', source: target.image });

  function finalizeAdjust(res) {
    if (!res || !res.display) return;
    const beforeEl = document.getElementById('editBefore');
    const afterEl = document.getElementById('editAfter');
    const cmp = document.getElementById('editCompare');
    if (beforeEl && afterEl && cmp) {
      const afterLabel = document.getElementById('editCompareAfterLabel');
      if (afterLabel) afterLabel.textContent = 'Adjusted';
      beforeEl.src = target.proxy;
      afterEl.src = res.display;
      cmp.style.setProperty('--p', '50%');
      cmp.style.display = '';
      configureEditExtendToggle(true, 'Adjusted');
      cmp.dataset.gallery = '1';
      cmp.dataset.kind = 'adjust';
      cmp.dataset.prompt = '';
      addCompareEntry({
        src: res.display,
        before: target.proxy,
        prompt: '',
        kind: 'adjust',
        tab: 'edit',
      });
      appendTransformedEntry(res, '', 'adjusted', target.image);
    }
    clearEditExtendPreview();
    if (pane) {
      pane.querySelectorAll('.result-img, .output-placeholder, .source-preview, .source-dimensions')
        .forEach(el => el.remove());
    }
    lastGeneratedUrl = res.url;
    rememberGeneratedImage(res.url);
    stopProgressPolling();
    if (typeof syncResultUrl === 'function') syncResultUrl('edit', { url: res.url });
    showToast('✨ Adjusted');
    if (btn) btn.disabled = false;
    if (pane) pane.classList.remove('busy');
    if (spinner) spinner.classList.remove('show');
    setGenerating(pane, false);
    setGeneratingUi(false);
  }
  registerRecoverHandler(finalizeAdjust);

  api('/api/edit', {
    mode: 'adjust',
    image: target.image,
    brightness: payload.brightness,
    contrast: payload.contrast,
    saturation: payload.saturation,
  }).then(res => {
    finalizeAdjust(res);
  }).catch(err => {
    const isAbort = err && err.name === 'AbortError';
    if (!userCancelled && err && err.isHttp && err.status === 408) {
      recoverPending = true;
      return;
    }
    if (!userCancelled && err && err.isHttp) {
      syncResultUrl('edit', null);
      showToast('❌ ' + (err.message || 'Adjust failed'));
      return;
    }
    if (isAbort && !userCancelled) {
      recoverPending = true;
      return;
    }
    if (!userCancelled) {
      recoverPending = true;
      showToast('⚠️ Connection lost — waiting for the result…');
      return;
    }
    syncResultUrl('edit', null);
    showToast('❌ ' + (isAbort ? (userCancelled ? 'Cancelled' : 'Timed out — try again') : (err.message || err)));
  }).finally(() => {
    userCancelled = false;
    if (!recoverPending) {
      stopProgressPolling();
      if (btn) btn.disabled = false;
      if (pane) pane.classList.remove('busy');
      if (spinner) spinner.classList.remove('show');
      setGenerating(pane, false);
      setGeneratingUi(false);
    }
  });
}

// ── Steppers + seed ───────────────────────
function stepEditSteps(d) {
  const input = document.getElementById('editSteps');
  if (!input || input.disabled) return; // fixed-step family (Qwen Image 2.1)
  input.value = Math.min(15, Math.max(1, parseInt(input.value) + d));
  updatePromptChips();
}
function onEditStepsInput() {
  const input = document.getElementById('editSteps');
  const v = parseInt(input.value);
  if (isNaN(v) || v < 1) input.value = 1;
  if (v > 15) input.value = 15;
  updatePromptChips();
}
function stepEditSeed(d) {
  const input = document.getElementById('editSeed');
  setSeedValue('edit', stepSeedInput(input.value, d, SEED_MAX.edit));
  updatePromptChips();
}
function onEditSeedInput() {
  const input = document.getElementById('editSeed');
  document.getElementById('editSeedRandom').checked = false;
  input.disabled = false;
  updatePromptChips();
}
function onEditSeedRandomToggle() {
  document.getElementById('editSeed').disabled = document.getElementById('editSeedRandom').checked;
  updatePromptChips();
}

// ── Color match strength ───────────────────
// 0 = no ColorMatch (source palette ignored), 1 = full transfer. The UI
// sends it to edit/restore/extend; 0 is a no-op in the workflow.
function _editColorMatchNumber(el, fallback = 0) {
  const n = parseFloat(el ? el.value : '');
  return Number.isFinite(n) ? Math.min(1, Math.max(0, Math.round(n * 100) / 100)) : fallback;
}

function getEditColorMatchValue() {
  return _editColorMatchNumber(document.getElementById(EDIT_COLOR_MATCH_ID), 0);
}

function _applyEditColorMatchStep(d) {
  const el = document.getElementById(EDIT_COLOR_MATCH_ID);
  if (!el) return;
  const next = Math.min(1, Math.max(0, Math.round((_editColorMatchNumber(el) + d) * 100) / 100));
  el.value = String(next);
  updatePromptChips();
}

// ── ColorMatch hold-to-repeat (acceleration) ──
// Same feel as the LoRA strength stepper: a plain click applies one 0.01
// step; after ~400 ms the repeat kicks in at ~80 ms/step and speeds up to
// ~25 ms, while the step grows 0.01 -> 0.05 -> 0.1. Persist only when the
// hold ends (not on every accelerated tick).
let _editColorStepCfg = null;
let _editColorStepTimer = null;
let _editColorStepInterval = null;
let _editColorStepGuarded = false;

function _editColorRepeat() {
  const c = _editColorStepCfg;
  if (!c) { stopEditColorMatchStep(); return; }
  c.ticks++;
  const scale = c.ticks < 8 ? 1 : c.ticks < 20 ? 5 : 10;
  _applyEditColorMatchStep(c.delta * scale);
  const ms = Math.max(25, 80 - c.ticks * 2);
  clearInterval(_editColorStepInterval);
  _editColorStepInterval = setInterval(_editColorRepeat, ms);
}

function _ensureEditColorStepGuards() {
  if (_editColorStepGuarded) return;
  _editColorStepGuarded = true;
  document.addEventListener('pointerup', stopEditColorMatchStep);
  document.addEventListener('pointercancel', stopEditColorMatchStep);
  window.addEventListener('blur', stopEditColorMatchStep);
}

function startEditColorMatchStep(delta, ev) {
  if (ev) ev.preventDefault(); // no text selection / focus steal on hold
  _ensureEditColorStepGuards();
  stopEditColorMatchStep();
  _applyEditColorMatchStep(delta); // instant first step (plain click)
  _editColorStepCfg = { delta, ticks: 0 };
  _editColorStepTimer = setTimeout(() => {
    _editColorStepInterval = setInterval(_editColorRepeat, 80);
  }, 400);
}

function stopEditColorMatchStep() {
  const had = !!_editColorStepCfg;
  if (_editColorStepTimer) { clearTimeout(_editColorStepTimer); _editColorStepTimer = null; }
  if (_editColorStepInterval) { clearInterval(_editColorStepInterval); _editColorStepInterval = null; }
  _editColorStepCfg = null;
  if (had && typeof savePersistedState === 'function') savePersistedState();
}

function onEditColorMatchInput() {
  const el = document.getElementById(EDIT_COLOR_MATCH_ID);
  if (!el) return;
  const n = parseFloat(el.value);
  // Keep a valid typed value untouched (so "0." mid-typing is not
  // rewritten); only clamp out-of-range numbers. An empty field is allowed
  // while editing and reads as 0 in the payload.
  if (el.value !== '' && Number.isFinite(n) && n >= 0 && n <= 1) {
    updatePromptChips();
    return;
  }
  if (el.value !== '') {
    el.value = String(Math.min(1, Math.max(0, Number.isFinite(n) ? n : 0)));
  }
  updatePromptChips();
}

// Change the ColorMatch strength programmatically (used by the Restore
// action and by the Extend padding auto-set).
function _setEditColorMatchValue(value) {
  const el = document.getElementById(EDIT_COLOR_MATCH_ID);
  if (!el) return;
  const n = parseFloat(value);
  const clamped = Number.isFinite(n) ? Math.min(1, Math.max(0, Math.round(n * 100) / 100)) : 0;
  if (parseFloat(el.value) === clamped) return;
  el.value = String(clamped);
  updatePromptChips();
  if (typeof savePersistedState === 'function') savePersistedState();
}

// Extending benefits from source-color matching: any padding change with at
// least one edge > 0 sets the ColorMatch strength to Extend's default (0.5).
// (Feathering is not a canvas dimension and does not trigger this.)
function _autoSetExtendColorMatch() {
  const anyPad = ['left', 'right', 'top', 'bottom']
    .some(field => getEditPadValue(field) > 0);
  if (anyPad) _setEditColorMatchValue(EDIT_EXTEND_COLOR_MATCH_DEFAULT);
}

// ── ↺ Reset ───────────────────────────────
function resetEdit() {
  // Cancel a running job + stop live preview/progress polling first, so the
  // cleared pane stays clean (nothing reappears over the placeholder).
  cancelIfRunning();
  stopEditPadStep();
  document.getElementById('editSteps').value = '6';
  setSeedValue('edit', '0');
  document.getElementById('editSeedRandom').checked = true;
  document.getElementById('editSeed').disabled = true;
  Object.values(EDIT_PAD_IDS).forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '0';
  });
  const feather = document.getElementById(EDIT_FEATHER_ID);
  if (feather) feather.value = '40';
  const colorMatch = document.getElementById(EDIT_COLOR_MATCH_ID);
  if (colorMatch) colorMatch.value = String(EDIT_COLOR_MATCH_DEFAULT);
  // Model family back to its default (FLUX.2 Klein) and its controls unlocked.
  const familySel = document.getElementById('editModelFamily');
  if (familySel) familySel.selectedIndex = 0;
  onEditFamilyChange();
  clearPane('editOutputPane');
  syncResultUrl('edit', null); // no image shown — no URL hint
  updatePromptChips();
  showToast('Edit parameters reset');
}

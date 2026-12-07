// ── Video tab 🎬 ──────────────────────────
// POST /api/video -> real <video> player from /media proxy.
//
// Wan 2.1 is a chained flow: the selected duration (5/10/15/20 s) maps to
// 1/2/3/4 fragments and therefore to 1/2/3/4 prompt fields. Frames per
// fragment, steps, crossfade and through-black are sent to the backend,
// which injects them into the simplified 4-segment workflow.

const VIDEO_DURATION_PROMPTS = { 5: 1, 10: 2, 15: 3, 20: 4 };

function videoIsMulti() {
  const sel = document.getElementById('videoModelVersion');
  return (sel ? sel.value : toolbarValues.vidVersion) === 'wan21';
}

function videoDurationValue() {
  const el = document.getElementById('videoDuration');
  const v = parseInt(el && el.value, 10);
  return VIDEO_DURATION_PROMPTS[v] ? v : 5;
}

function videoPromptCount() {
  return videoIsMulti() ? VIDEO_DURATION_PROMPTS[videoDurationValue()] : 1;
}

// P1-P4 textareas (P1 is the shared per-tab prompt field).
function videoPromptInputs() {
  return ['promptInputVideo', 'promptInputVideo2', 'promptInputVideo3', 'promptInputVideo4']
    .map(id => document.getElementById(id))
    .filter(Boolean);
}

// The fields the current duration actually needs. Used by the action-button
// validation and by generateVideo().
function videoRequiredPromptInputs() {
  return videoPromptInputs().slice(0, videoPromptCount());
}

// Show/hide the extra fragment prompts and the Wan 2.1-only controls.
function syncVideoPromptFields() {
  const isMulti = videoIsMulti();
  const count = videoPromptCount();
  const wrap = document.querySelector('.prompt-input-wrap');
  // The stacked layout only applies while the Video tab owns the prompt
  // wrap; on other tabs the same wrap holds their single prompt field.
  if (wrap) wrap.classList.toggle('video-multi', currentTab === 'video' && isMulti && count > 1);

  const isVideoTab = currentTab === 'video';
  const extra = document.getElementById('videoExtraPrompts');
  if (extra) {
    const show = isVideoTab && isMulti && count > 1;
    extra.hidden = !show;
    extra.classList.toggle('show', show);
    // Equal-height fragment fields: P1 keeps flex 1, the extra wrapper gets
    // one flex unit per extra field (2 fragments -> 1, 4 -> 3).
    extra.style.flex = String(Math.max(1, count - 1));
  }
  ['promptInputVideo2', 'promptInputVideo3', 'promptInputVideo4'].forEach((id, idx) => {
    const el = document.getElementById(id);
    if (el) el.hidden = !isVideoTab || !isMulti || (idx + 2) > count;
  });

  const p1 = document.getElementById('promptInputVideo');
  if (p1) {
    p1.placeholder = isMulti
      ? 'Fragment 1 — describe the motion...'
      : 'Describe the motion and action (e.g., "a cat walking slowly through a field of flowers, gentle breeze")...';
  }

  const durationRow = document.getElementById('videoDurationRow');
  const crossfadeRow = document.getElementById('videoCrossfadeRow');
  const throughRow = document.getElementById('videoThroughBlackRow');
  const clipBlendRow = document.getElementById('videoClipBlendRow');
  const clipBlend = document.getElementById('videoClipBlend');
  const clipWeightRow = document.getElementById('videoClipWeightRow');
  if (durationRow) durationRow.hidden = !isMulti;
  if (crossfadeRow) crossfadeRow.hidden = !isMulti;
  if (throughRow) throughRow.hidden = !isMulti;
  if (clipBlendRow) clipBlendRow.hidden = !isMulti;
  if (clipWeightRow) clipWeightRow.hidden = !isMulti || !(clipBlend && clipBlend.checked);

  const framesLabel = document.getElementById('videoFramesLabel');
  if (framesLabel) {
    framesLabel.title = isMulti
      ? 'Frames per fragment (4n+1, 81–161)'
      : 'Frames (4n+1, 81–161)';
  }

  updateActionButtons();
  updatePromptChips();
}

function onVideoDurationChange() {
  syncVideoPromptFields();
  savePersistedState();
}

function onVideoClipBlendChange() {
  syncVideoPromptFields();
  savePersistedState();
}

function onVideoClipWeightInput() {
  const input = document.getElementById('videoClipWeight');
  if (!input) return;
  let v = parseFloat(input.value);
  if (!Number.isFinite(v)) v = 0.3;
  v = Math.min(1, Math.max(0, v));
  input.value = String(Math.round(v * 100) / 100);
  updatePromptChips();
  savePersistedState();
}

function stepVideoClipWeight(d) {
  const input = document.getElementById('videoClipWeight');
  if (!input) return;
  let v = parseFloat(input.value);
  if (!Number.isFinite(v)) v = 0.3;
  v = Math.min(1, Math.max(0, v + d));
  input.value = String(Math.round(v * 100) / 100);
  onVideoClipWeightInput();
}

function onVideoVersionChange() {
  const sel = document.getElementById('videoModelVersion');
  toolbarValues.vidVersion = sel ? sel.value : 'wan21';
  if (typeof closeChipPopover === 'function') closeChipPopover();
  // Force renderPromptChips() to rebuild the chips for the new version.
  const box = document.getElementById('promptChips');
  if (box) { box.dataset.rendered = ''; box.innerHTML = ''; }
  renderPromptChips();
  syncVideoPromptFields();
  savePersistedState();
}

function generateVideo() {
  const src = getSourceUrl('video');
  if (!src) return showToast('No source image — paste a URL or use 🔗/📁');
  rememberSourceHistory('video', src);
  const mv = document.getElementById('videoModelVersion')?.value || 'wan21';
  const isMulti = mv === 'wan21';
  const frames = parseInt(document.getElementById('videoFrames')?.value) || 81;
  const steps = parseInt(document.getElementById('videoSteps')?.value) || 4;
  const seedEl = document.getElementById('videoSeed');
  const randomEl = document.getElementById('videoSeedRandom');
  let seed;
  try {
    // Seeds are decimal strings: EasySeed stays exact (see seed.js).
    seed = (randomEl && randomEl.checked)
      ? randomSeedValue(SEED_MAX.video)
      : parseSeedInput(seedEl?.value, SEED_MAX.video);
  } catch (err) {
    return showToast(err.message);
  }
  setSeedValue('video', seed);

  // P1-P4. Wan 2.1 requires one non-empty prompt per fragment; Wan 2.2
  // keeps the single prompt.
  const prompts = (isMulti ? videoRequiredPromptInputs() : [document.getElementById('promptInputVideo')])
    .map(el => (el && el.value || '').trim());
  const missing = prompts.findIndex(p => !p);
  if (missing >= 0) return showToast(`Please write a prompt for fragment ${missing + 1}`);
  const prompt = prompts[0] || '';

  // Advanced modal (⚙️): negative prompt, diffusion model override + LoRA config.
  // Video stores per-version config (wan21/wan22) — read the active one.
  const adv = (window.advancedValues && window.advancedValues.video) || {};
  const vstore = adv[mv] || adv; // per-version store, fallback to flat
  const negative = vstore.negative || '';
  const diffusion = vstore.diffusion || '';
  // LoRAs: wan21 -> loraSets.main (no path); wan22 -> loraSets.high/low (with
  // path, the backend filters them per path). Fall back to adv.lora for older
  // sessions.
  const loraSets = vstore.loraSets || {};
  let loraConfig = adv.lora || '[]';
  if (loraSets.main) loraConfig = loraSets.main;
  else if (loraSets.high || loraSets.low) {
    loraConfig = JSON.stringify([
      ...(JSON.parse(loraSets.high || '[]')).map(r => ({ ...r, path: 'high' })),
      ...(JSON.parse(loraSets.low || '[]')).map(r => ({ ...r, path: 'low' })),
    ]);
  }

  const payload = {
    image: src,
    model_version: mv,
    prompt,
    negative_prompt: negative,
    frames,
    steps,
    seed,
    lora_config: loraConfig,
    diffusion,
  };
  if (isMulti) {
    payload.prompts = prompts;
    payload.duration = videoDurationValue();
    payload.crossfade = parseInt(document.getElementById('videoCrossfade')?.value) || 6;
    payload.seam_mode = document.getElementById('videoThroughBlack')?.checked ? 'black' : 'dissolve';
    const clipBlendEl = document.getElementById('videoClipBlend');
    const clipWeightEl = document.getElementById('videoClipWeight');
    const clipWeight = parseFloat(clipWeightEl?.value);
    payload.clip_blend = !!(clipBlendEl && clipBlendEl.checked);
    payload.clip_blend_weight = Number.isFinite(clipWeight)
      ? Math.min(1, Math.max(0, clipWeight))
      : 0.3;
  }

  const pane = document.getElementById('videoOutputPane');
  const spinner = document.getElementById('videoSpinner');
  const emptyPlayer = pane.querySelector('.video-empty-player');
  const btn = document.getElementById('btnVideo') || document.querySelector('#btnCol .btn-generate');
  if (btn) btn.disabled = true;
  pane.classList.add('busy');
  spinner.classList.add('show');
  setGenerating(pane, true);
  showToast('Video submitted to ComfyUI...');
  startProgressPolling({ source: src });
  setGeneratingUi(true, 'btnVideo');

  // Shared finalize: called with the finished result — from the normal
  // fetch OR from the recover handler when the fetch died in a background
  // tab (the backend kept running and finished the job).
  function finalizeVideo(res) {
    applyResolvedSeed('video', res.seed);
    // Remove the empty player from the DOM (not just hide it): it is a
    // flex block with width:100%, so leaving it (even display:none inline)
    // gets restored by stopProgressPolling and pushes the real <video> to
    // the side. showResult then fills the pane.
    if (emptyPlayer) emptyPlayer.remove();
    showResult('videoOutputPane', res, true);
    // If the user switched away while the video was generating, don't let
    // the autoplaying result keep consuming resources hidden behind another
    // tab — pause it (the ▶ button shows ▶; a click resumes). No-op if the
    // user is (back) on the Video tab.
    if (typeof currentTab !== 'undefined' && currentTab !== 'video') {
      pauseActiveVideo();
    }
    // Video gallery: mark the element + register the video in the session
    // registry (analogous to the generated images).
    const vid = document.getElementById('videoOutputPane').querySelector('.result-video');
    if (vid) vid.dataset.videoGallery = '1';
    // Store the SOURCE image (proxied) with the entry: the video gallery's
    // thumbnails show it as a poster (a video frame is never decoded).
    addGeneratedVideo(res, prompt, typeof beforeProxyUrl === 'function' ? beforeProxyUrl(src) : '');
    stopProgressPolling(); // captures the total duration BEFORE the hint is painted
    syncResultUrl('video', { url: res.url });
    showToast('🎬 Video ready');
    // Release the UI lock (the .finally below also runs, but after a
    // recovered result the fetch already settled — keep it idempotent).
    if (btn) btn.disabled = false;
    pane.classList.remove('busy');
    spinner.classList.remove('show');
    setGenerating(pane, false);
    setGeneratingUi(false);
  }
  // Let the focus-recovery machinery complete a lost job's result.
  registerRecoverHandler(finalizeVideo);

  // Wan 2.1 chained videos can run much longer than the old single clip.
  const timeoutMs = isMulti ? 3600000 : 1800000;
  api('/api/video', payload, timeoutMs).then(res => {
    finalizeVideo(res);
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
      // The fetch died (timeout / browser suspended the background tab) but
      // the backend job is still running — keep the UI in "generating" and
      // let the focus-recovery machinery resolve the result when it lands.
      // Do NOT clear the polling here (finalizeVideo or a later visibility
      // change will).
      recoverPending = true;
      return;
    }
    if (!userCancelled) {
      // A transport error (proxy reset, network blip, backend restart) is
      // NOT a job failure — the backend keeps polling ComfyUI and records
      // the result on completion. Enter recovery instead of giving up; the
      // UI stays locked until the result lands (or the safety net fires).
      recoverPending = true;
      showToast('⚠️ Connection lost — waiting for the result…');
      return;
    }
    syncResultUrl('w+', null);
    showToast('❌ ' + (isAbort ? (userCancelled ? 'Cancelled' : 'Timed out — try again') : (err.message || err)));
  }).finally(() => {
    userCancelled = false;
    // If the fetch aborted but the job is still running (recover pending),
    // keep the polling + lock so tryRecoverResult can complete the flow.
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

// ── Steppers + frames snap + seed ─────────
// Snap to the nearest 4n+1 (WAN temporal VAE stride), clamped to [81,161] —
// same logic as _snap_to_valid_frames in tools/video.py.
function snapVideoFrames(v) {
  v = Math.min(161, Math.max(81, v));
  let snapped = Math.floor((v - 1) / 4) * 4 + 1;
  if (v - snapped > 2) snapped += 4;
  return Math.min(snapped, 161);
}
function stepVideoFrames(d) { const input = document.getElementById('videoFrames'); input.value = snapVideoFrames(parseInt(input.value) + d); updatePromptChips(); }
function onVideoFramesInput() { const input = document.getElementById('videoFrames'); input.value = snapVideoFrames(parseInt(input.value)); updatePromptChips(); }
function stepVideoSteps(d) { const input = document.getElementById('videoSteps'); const val = Math.min(10, Math.max(4, parseInt(input.value) + d)); input.value = val; updatePromptChips(); }
function onVideoStepsInput() {
  const input = document.getElementById('videoSteps');
  const v = parseInt(input.value);
  if (isNaN(v) || v < 4) input.value = 4;
  if (v > 10) input.value = 10;
  updatePromptChips();
}
function stepVideoCrossfade(d) {
  const input = document.getElementById('videoCrossfade');
  const val = Math.min(16, Math.max(1, (parseInt(input.value, 10) || 6) + d));
  input.value = val;
  savePersistedState();
}
function onVideoCrossfadeInput() {
  const input = document.getElementById('videoCrossfade');
  const v = parseInt(input.value, 10);
  if (isNaN(v) || v < 1) input.value = 1;
  if (v > 16) input.value = 16;
  savePersistedState();
}
function stepVideoSeed(d) {
  const input = document.getElementById('videoSeed');
  setSeedValue('video', stepSeedInput(input.value, d, SEED_MAX.video));
  updatePromptChips();
}
function onVideoSeedInput() {
  const input = document.getElementById('videoSeed');
  document.getElementById('videoSeedRandom').checked = false;
  input.disabled = false;
  updatePromptChips();
}
function onVideoSeedRandomToggle() {
  document.getElementById('videoSeed').disabled = document.getElementById('videoSeedRandom').checked;
  updatePromptChips();
}

// ── ↺ Reset ───────────────────────────────
function resetVideo() {
  // Cancel a running job + stop live preview/progress polling first, so the
  // cleared pane stays clean.
  cancelIfRunning();
  const mv = document.getElementById('videoModelVersion');
  if (mv) mv.selectedIndex = 0; // Wan 2.1
  toolbarValues.vidVersion = 'wan21';
  document.getElementById('videoDuration').value = '5';
  document.getElementById('videoFrames').value = '81';
  const clipBlendReset = document.getElementById('videoClipBlend');
  if (clipBlendReset) clipBlendReset.checked = false;
  const clipWeightReset = document.getElementById('videoClipWeight');
  if (clipWeightReset) clipWeightReset.value = '0.3';
  document.getElementById('videoSteps').value = '4';
  document.getElementById('videoCrossfade').value = '6';
  document.getElementById('videoThroughBlack').checked = false;
  setSeedValue('video', '0');
  document.getElementById('videoSeedRandom').checked = true;
  document.getElementById('videoSeed').disabled = true;
  // Clear P1-P4 (P1 also lives in promptsByTab).
  document.getElementById('promptInputVideo').value = '';
  ['promptInputVideo2', 'promptInputVideo3', 'promptInputVideo4'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  if (promptsByTab) promptsByTab.video = '';
  // Clear the active version's advanced-modal config (negative, loras, model)
  if (window.advancedValues && window.advancedValues.video) {
    const version = mv ? mv.value : 'wan21';
    if (window.advancedValues.video[version]) {
      delete window.advancedValues.video[version];
    } else {
      window.advancedValues.video.negative = '';
    }
  }
  clearPane('videoOutputPane');
  syncResultUrl('video', null); // no image shown — no URL hint
  // Force the chips to rebuild for Wan 2.1 and re-sync the prompt fields.
  const box = document.getElementById('promptChips');
  if (box) { box.dataset.rendered = ''; box.innerHTML = ''; }
  renderPromptChips();
  syncVideoPromptFields();
  savePersistedState();
  showToast('Video parameters reset');
}

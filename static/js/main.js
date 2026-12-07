// ── Init + global event wiring ────────────
// Tooltip, compare-slider drag, keyboard shortcuts. Runs once on load.

// Initial calculations on page load
window.addEventListener('DOMContentLoaded', () => {
  restorePersistedState(); // set toolbarValues + advanced + theme (before toolbar paint)
  // Pour the persisted per-tab prompts into their own textareas (each tab
  // has an independent field — this only happens once at startup).
  document.querySelectorAll('.prompt-input').forEach(t => {
    if (promptsByTab && typeof promptsByTab[t.dataset.tab] === 'string') {
      t.value = promptsByTab[t.dataset.tab];
    }
  });
  applyTheme();            // paint the persisted theme (if any)
  renderToolbar('generate'); // paint the nav toolbar (restores persisted family)
  switchTab('generate');     // mount the action button (with catcher) for the active tab
  onModelFamilyChange();     // auto-steps + recalc for the family
  applyPersistedParams();    // re-apply persisted field values (they win over auto-steps)
  // ...except for fixed-step families (Qwen Image 2.1 / Omni): their 👣 input
  // is locked to the schedule's pinned count, so a stored value must not be
  // poured back into it.
  if (FAMILY_DEFAULTS[toolbarValues.genFamily]?.fixedSteps) syncVariabilitySteps();
  if (typeof refreshSeedAria === 'function') refreshSeedAria(); // persisted seed values may differ from aria-valuenow="0"
  initSourceFields();        // select-all on click for the source URL fields
  // The Video pane shows the real-but-disabled player when it has no video
  // (restoreActiveTabResult may replace it with the last generated video
  // right below — paneHasContent excludes the empty player).
  ensureEmptyVideoPlayer(document.getElementById('videoOutputPane'));
  relayoutPrompt();
  updateActionButtons();
  savePersistedState();      // normalize the stored shape after applying
  // Restore the ACTIVE tab's last result into its pane (lazy — the other
  // tabs restore when they become active).
  restoreActiveTabResult();
  // Validate persisted galleries against the server (async, non-blocking):
  // drop entries whose file no longer exists, then persist the pruned set.
  // This is the ONE existence check — live deletions arrive as push events.
  verifyStoredGalleries();
  // Subscribe to ComfyUI's cleanup announcements (/ws/events): the task POSTs
  // the filenames it deleted and this drops them from the galleries, the pane
  // and the 🕘 grid — no polling, nothing hidden before it is really gone.
  if (typeof initMediaEvents === 'function') initMediaEvents();
  // Restore lastGeneratedUrl for chaining (🔗) AFTER the media base is
  // loaded: fullComfyUrl() rebuilds the {base}/view URL from a /media src,
  // which requires baseUrl. Running it before loadSettings() resolved would
  // leave the source field with '/media/...' (→ backend 400, since that is
  // not a valid source).
  loadSettings().then(() => restoreLastGeneratedUrl());
  // Re-adopt a generation that was still running when this page loaded
  // (browser discarded/reloaded a backgrounded tab, or the user reloaded
  // mid-job): re-establish the running UI and resolve the result when the
  // backend finishes. Async + non-blocking.
  adoptRunningJob();
});

// Rebuild lastGeneratedUrl from the persisted galleries (the most recent
// IMAGE result — generate/edit/restore/upscale). Called after baseUrl is
// known so older entries that only carry the /media display src can be
// expanded to a full {base}/view URL. galleryVideos is deliberately NOT
// considered: the 🔗 chain feeds Edit/Upscale/Video, which all need an
// image source (img2img / img2vid), so a video must never be chainable. In
// a live session lastGeneratedUrl is set by the image generators; this only
// matters after a refresh.
function restoreLastGeneratedUrl() {
  const gen = window.galleryGenerated;
  const lastGen = gen && gen.length ? gen[gen.length - 1] : null;
  if (!lastGen) return;
  lastGeneratedUrl = lastGen.url
    || (typeof fullComfyUrl === 'function' ? fullComfyUrl(lastGen) : (lastGen.src || ''));
}

// Each tab has its OWN textarea (.prompt-input). Typing updates the action
// buttons (from the ACTIVE field) and keeps that tab's prompt + localStorage
// in sync — the tabs can never mix values, each field is independent.
document.querySelectorAll('.prompt-input').forEach(t => {
  t.addEventListener('input', () => {
    const tab = t.dataset.tab;
    if (tab && promptsByTab) promptsByTab[tab] = t.value;
    if (tab === currentTab) updateActionButtons();
    savePersistedState();
  });
});

// Wan 2.1 extra fragment prompts (P2-P4) are persisted as regular fields.
document.querySelectorAll('.prompt-extra-input').forEach(t => {
  t.addEventListener('input', () => {
    if (currentTab === 'video') updateActionButtons();
    savePersistedState();
  });
});

// Persist per-tab parameter fields whenever they change
Object.values(PERSIST_FIELDS).flat().forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener('change', savePersistedState);
});

// Relocate the prompt block when crossing the landscape/portrait breakpoint;
// also close the tabs dropdown and the prompt modal (both portrait-only) so
// they never stay open across the switch.
const layoutQuery = window.matchMedia('(min-width: 1024px)');
if (layoutQuery.addEventListener) {
  layoutQuery.addEventListener('change', () => { relayoutPrompt(); closeTabsDropdown(); closePromptModal(); });
} else if (layoutQuery.addListener) {
  layoutQuery.addListener(() => { relayoutPrompt(); closeTabsDropdown(); closePromptModal(); }); // legacy Safari
}

// ── Label tooltip ────────────────────────
const tooltip = document.getElementById('labelTooltip');
let tooltipTimeout;
document.addEventListener('mouseover', e => {
  const label = e.target.closest('.field-inline label[title]');
  if (label) {
    const rect = label.getBoundingClientRect();
    tooltip.textContent = label.getAttribute('title');
    tooltip.style.left = (rect.left + rect.width / 2) + 'px';
    tooltip.style.top = (rect.bottom + 4) + 'px';
    tooltip.style.transform = 'translateX(-50%)';
    tooltip.classList.add('show');
    clearTimeout(tooltipTimeout);
  }
});
document.addEventListener('mouseout', e => {
  if (e.target.closest('.field-inline label[title]')) {
    tooltipTimeout = setTimeout(() => tooltip.classList.remove('show'), 100);
  }
});

// ── Compare slider drag — sets --p (like the reference compare_images) ──
// DELEGATED on document: works for the pane sliders (edit/upscale/
// face_swap) AND the fullscreen gallery slider (#gallerySlider), which is
// inside the overlay (it exists in the DOM at load, but the delegation
// makes it robust to any slider created later — including future ones).
//
// The divider is confined to the area actually covered by the image: the
// slider fills its pane while the images use object-fit:contain, so when
// the pane aspect differs from the image's there are letterbox bars on the
// sides. Without clamping, the divider/handle could be dragged over the
// black bars (outside the image). The clamp maps the pointer position onto
// the image's displayed box (same contain math the CSS applies).
function setupCompareSlider(slider) {
  let dragging = false;
  let dragPointerId = null;
  // Fully end a drag: drop the flag AND release the pointer capture. A drag
  // that ends with the button released OUTSIDE the browser window can strand
  // the implicit capture (the page never receives pointerup) — Chromium then
  // keeps the pointer captured, and the OS cursor stops tracking/updating
  // over parts of the page until the next interaction (visible as a missing
  // cursor over the canvas, e.g. the letterbox around the image). Every exit
  // path (pointerup/pointercancel/lost capture/focus loss/any button-less
  // move) resets it.
  function endDrag() {
    dragging = false;
    if (dragPointerId !== null) {
      try { if (slider.hasPointerCapture && slider.hasPointerCapture(dragPointerId)) slider.releasePointerCapture(dragPointerId); } catch (e) {}
      dragPointerId = null;
    }
  }
  // The image's displayed horizontal span inside the slider, in viewport
  // x-coordinates. Returns null while the image is not loaded yet (no
  // natural size) — the drag then behaves as before (full width).
  function imageSpan() {
    const rect = slider.getBoundingClientRect();
    const W = rect.width, H = rect.height;
    if (!W || !H) return null;
    const img = slider.querySelector('img.side.after, img.side.before');
    const nw = img && img.naturalWidth, nh = img && img.naturalHeight;
    if (!nw || !nh) return null;
    const scale = Math.min(W / nw, H / nh);
    const dispW = nw * scale;
    const x0 = rect.left + (W - dispW) / 2;
    return { min: x0, max: x0 + dispW };
  }
  function setP(x) {
    const rect = slider.getBoundingClientRect();
    const span = imageSpan();
    let xc = x;
    if (span && span.max > span.min) {
      xc = Math.min(span.max, Math.max(span.min, x)); // clamp to the image box
    }
    const p = Math.min(100, Math.max(0, (xc - rect.left) / rect.width * 100));
    slider.style.setProperty('--p', p + '%');
  }
  const onBtn = e => e.target.closest && e.target.closest('.btn');
  slider.addEventListener('pointerdown', e => {
    if (onBtn(e)) return;
    if (slider.classList.contains('extend-toggle-mode')) return; // toggle mode — no slider
    dragging = true;
    dragPointerId = e.pointerId;
    try { slider.setPointerCapture(e.pointerId); } catch (e) {}
    setP(e.clientX);
    e.preventDefault();
  });
  slider.addEventListener('pointermove', e => {
    if (slider.classList.contains('extend-toggle-mode')) return; // toggle mode — no slider
    // e.buttons === 0: the button was already released somewhere the page
    // never saw (outside the window) — never drag without a pressed button.
    if ((dragging || e.pointerType === 'mouse') && !onBtn(e)) {
      if (dragging && e.buttons === 0) { endDrag(); return; }
      setP(e.clientX);
    }
  });
  slider.addEventListener('pointerup', endDrag);
  slider.addEventListener('pointercancel', endDrag);
  slider.addEventListener('lostpointercapture', () => { dragging = false; dragPointerId = null; });
  // Safety nets for a capture stranded by a release outside the window:
  // any pointerup anywhere in the page or any focus loss ends the drag.
  document.addEventListener('pointerup', () => { if (dragging) endDrag(); });
  window.addEventListener('blur', () => { if (dragging) endDrag(); });
}
document.querySelectorAll('.compare-slider').forEach(setupCompareSlider);

// ── Keyboard shortcuts ────────────────────
// Ctrl+1..5 switches tabs; Esc closes the modal.
document.addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey) {
    const map = { '1': 'generate', '2': 'edit', '3': 'face_swap', '4': 'upscale', '5': 'video' };
    if (map[e.key]) { e.preventDefault(); switchTab(map[e.key]); }
  }
  if (e.key === 'Escape') closeModal();
});

// ── Keyboard pane navigation ───────────────
// In the normal view ←/→ navigate the ACTIVE tool's result history exactly
// like the pane ‹ › buttons. The pane is focusable, but the shortcut also
// works without clicking it (the click on a result opens the lightbox, so
// requiring DOM focus there made the keys effectively unreachable).
// Never steal arrows from text fields/selects, and let overlays keep their
// own keyboard handling (notably the fullscreen gallery's ←/→).
const KEY_BLOCKED_OVERLAYS = '#galleryOverlay.show, #promptModal.show, #modalBackdrop.show, ' +
  '#chipPopover.show, #sourceHistoryPopover.show, .settings-dropdown.show, ' +
  '#tabsDropdownMenu.show, #cropOverlay.show, #adjustOverlay.show, ' +
  '#galleryInfoPanel.show';

document.addEventListener('keydown', e => {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest('input, textarea, select, [contenteditable="true"], [role="textbox"]')) return;
  if (document.querySelector(KEY_BLOCKED_OVERLAYS)) return;
  e.preventDefault();
  paneNav(currentTab, e.key === 'ArrowLeft' ? -1 : 1);
});

// ── ℹ️ Information in the NORMAL view (pane) ──
// `i` toggles the SAME shared panel as the fullscreen gallery, for the result
// currently shown in the active pane. Blocked while any overlay is open (the
// fullscreen gallery owns its own `i`) and while typing. Escape closes it;
// the panel also closes on a click outside the box (gallery.js).
document.addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (typeof galleryInfoPanel === 'undefined' || !galleryInfoPanel) return;
  const isInfoKey = String(e.key).toLowerCase() === 'i';
  if (!isInfoKey && e.key !== 'Escape') return;
  if (e.target.closest && e.target.closest('input, textarea, select, [contenteditable="true"], [role="textbox"]')) return;
  // The info panel is itself in KEY_BLOCKED_OVERLAYS (so ←/→/Delete do not act
  // behind it) — that pair of keys must still be able to close it, so the
  // guard skips the info entry.
  const otherOverlay = KEY_BLOCKED_OVERLAYS
    .split(',').map(s => s.trim())
    .filter(sel => sel !== '#galleryInfoPanel.show').join(', ');
  if (document.querySelector(otherOverlay)) return; // overlays keep their own keys
  const open = galleryInfoPanel.classList.contains('show');
  if (e.key === 'Escape') {
    if (!open) return;
    e.preventDefault();
    closeGalleryInfo();
    return;
  }
  e.preventDefault();
  if (open) closeGalleryInfo();
  else if (typeof paneShowInfo === 'function') paneShowInfo(currentTab);
});

// Delete removes the generation shown in the ACTIVE tool's pane, without a
// confirmation (same per-entry semantics as the fullscreen 🗑️). Text fields
// keep Delete for editing; overlays keep their own handling (the fullscreen
// gallery deletes its shown entry from its own keydown listener).
document.addEventListener('keydown', e => {
  // Only the Supr/Delete key. Backspace is deliberately NOT included.
  const del = e.key === 'Delete' || e.key === 'Del' || e.key === 'Supr'
    || e.code === 'Delete';
  if (!del) return;
  if (e.defaultPrevented) return; // an overlay (fullscreen gallery) already deleted it
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest('input, textarea, select, [contenteditable="true"], [role="textbox"]')) return;
  if (document.querySelector(KEY_BLOCKED_OVERLAYS)) return;
  e.preventDefault();
  if (typeof paneDeleteCurrent === 'function') paneDeleteCurrent();
});

// ── Gallery (B5): clicking a generated result opens the lightbox ──
// The ⛶ top-right buttons call openGenerateLightbox()/openCompareFullscreen()
// directly; this handles the click-on-the-image case (the lightbox positions
// on that image's entry in the generated history).
document.addEventListener('click', e => {
  const img = e.target.closest('.result-img');
  if (img) openGenerateLightbox(img);
});

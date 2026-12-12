// ── Tab switching ─────────────────────────
// Each tab's parameters persist (the DOM is never rebuilt); the copyable
// result URL row is cleared on switch, while the source fields and
// lastGeneratedUrl persist for chaining.

function switchTab(name) {
  // The crop editor owns the pane; switching tools must not leave it over a
  // different tab. The ℹ️ panel describes the result of ONE pane, so it is
  // closed too (its rows would otherwise show the previous tool's image).
  if (typeof closeCropEditor === 'function') closeCropEditor();
  if (typeof closeAdjustEditor === 'function') closeAdjustEditor();
  if (typeof closeGalleryInfo === 'function') closeGalleryInfo();
  // Leaving the Video tab pauses a playing video: hidden behind another tab
  // it would keep consuming resources (CPU/decoding) for nothing. No-op
  // when re-selecting Video itself (Ctrl+4 while already on Video).
  if (currentTab === 'video' && currentTab !== name) {
    pauseActiveVideo();
  }

  currentTab = name;

  // Remove the upscale-specific buttons (portrait pane btn / landscape overlay)
  const prevPaneBtn = document.getElementById('btnUpscalePane');
  if (prevPaneBtn) prevPaneBtn.remove();
  const prevOverlay = document.getElementById('btnUpscaleLandscape');
  if (prevOverlay) prevOverlay.remove();

  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  // Qualify with .tab-btn: the portrait tabs dropdown (tabs-dropdown-item)
  // sits BEFORE the inline tab buttons in the DOM, so a bare [data-tab=..]
  // selector would add .active to the HIDDEN dropdown item instead of the
  // visible tab button — leaving no accent on the selected tab in landscape.
  // The dropdown items get their highlight from updateTabsDropdown() (below),
  // which uses currentTab as the single source of truth.
  document.querySelector(`.tab-btn[data-tab="${name}"]`).classList.add('active');
  document.getElementById(`tab-${name}`).classList.add('active');

  // Update prompt bar. The .prompt-input-wrap holds one textarea per tab;
  // switchTab only toggles which field is visible (see the .active class).
  const bar = document.getElementById('bottomBar');
  const wrap = document.querySelector('.prompt-input-wrap');
  const btnCol = document.getElementById('btnCol');

  // Reset the result row (progress + timing) when switching tools. The
  // source image URL fields (Edit/Upscale/Video) keep their values and
  // lastGeneratedUrl persists for chaining (🔗 fills the source field).
  // While a generation runs the row is the GLOBAL live-progress display:
  // clearing it on every switch made the node message disappear until the
  // next pushed update. Keep its text/timing and let applyProgress own it.
  const jobRunning = typeof progressTimer !== 'undefined' && !!progressTimer;
  const rel = document.getElementById('resultUrl');
  if (rel) {
    if (!jobRunning) rel.textContent = '';
    rel.title = '';
    rel.classList.remove('clickable');
  }
  const rt = document.getElementById('resultTime');
  if (rt && !jobRunning) rt.textContent = '';
  const rcb = document.getElementById('resultCopyBox');
  if (rcb) { clearTimeout(_resultCopyTimer); rcb.classList.remove('show'); }
  currentResultUrl = '';

  switch (name) {
    case 'generate':
      bar.style.display = 'flex';
      wrap.style.display = '';
      btnCol.innerHTML = '<button class="btn-refine" onclick="refinePrompt()" title="Refine prompt" aria-label="Refine prompt">🪄</button><div class="btn-wrap"><button class="btn-generate" id="btnGenerate" onclick="generateImage()" title="Generate" data-requires-prompt>✨</button><button class="btn-catcher" onclick="showToast(\'Please write a prompt first\')" title="Write a prompt first"></button></div>';
      break;
    case 'edit':
      bar.style.display = 'flex';
      wrap.style.display = '';
      // 🪄 refines the prompt; 🩹 restore and 🧩 extend are always active
      // (no prompt); 🖌️ needs a prompt (has catcher). Order left→right
      // (landscape row) / top→bottom (portrait column): 🪄 · 🩹 · 🧩 · 🖌️
      // — matching the portrait prompt modal's action pills.
      btnCol.innerHTML = '<button class="btn-refine" onclick="refinePrompt()" title="Refine prompt" aria-label="Refine prompt">🪄</button><button class="btn-generate btn-restore" id="btnRestore" onclick="generateEdit(\'restore\')" title="Restore">🩹</button><button class="btn-generate btn-extend" id="btnExtend" onclick="generateEdit(\'extend\')" title="Extend image">🧩</button><div class="btn-wrap"><button class="btn-generate" id="btnEdit" onclick="generateEdit(\'edit\')" title="Edit" data-requires-prompt>🖌️</button><button class="btn-catcher" onclick="showToast(\'Please write a prompt first\')" title="Write a prompt first"></button></div>';
      break;
    case 'face_swap':
      // The prompt is OPTIONAL (the workflow appends it after its built-in
      // head_swap instructions): the single 🔄 action is always active (no
      // catcher, no 🪄 refine).
      bar.style.display = 'flex';
      wrap.style.display = '';
      btnCol.innerHTML = '<button class="btn-generate" id="btnFaceSwap" onclick="generateFaceSwap()" title="Swap faces">🔄</button>';
      break;
    case 'upscale':
      // Upscale has no prompt. In portrait, the bottom bar (prompt + action)
      // is hidden entirely and the 🔍 button moves into the params pane,
      // which only holds the seed — a compact special layout.
      wrap.style.display = 'none';
      if (window.matchMedia('(max-width: 1023px)').matches) {
        bar.style.display = 'none';
        btnCol.innerHTML = '';
        const pane = document.querySelector('#tab-upscale .params-pane');
        let btn = document.getElementById('btnUpscalePane');
        if (!btn) {
          btn = document.createElement('button');
          btn.id = 'btnUpscalePane';
          btn.className = 'btn-generate btn-upscale-pane';
          btn.textContent = '🔍';
          btn.title = 'Upscale';
          btn.onclick = generateUpscale;
          pane.appendChild(btn);
        }
      } else {
        bar.style.display = 'flex';
        btnCol.innerHTML = '<button class="btn-generate" id="btnUpscale" onclick="generateUpscale()" title="Upscale">🔍</button>';
      }
      break;
    case 'video':
      bar.style.display = 'flex';
      wrap.style.display = '';
      btnCol.innerHTML = '<button class="btn-refine" onclick="refinePrompt()" title="Refine prompt" aria-label="Refine prompt">🪄</button><div class="btn-wrap"><button class="btn-generate" id="btnVideo" onclick="generateVideo()" title="Video" data-requires-prompt>🎬</button><button class="btn-catcher" onclick="showToast(\'Please write a prompt first\')" title="Write a prompt first"></button></div>';
      break;
  }

  // Landscape: relocate the prompt block into this tab's params pane
  relayoutPrompt();

  // Show ONLY the active tab's textarea. Each tab owns its field and its
  // value — nothing is copied between tabs, so prompts can never mix.
  document.querySelectorAll('.prompt-input').forEach(t => {
    t.classList.toggle('active', t.dataset.tab === name);
  });

  // Per-tab toolbar in the nav (model dropdown + ⚙️ + ↺)
  renderToolbar(name);

  // Per-tab parameter chips overlaid on the prompt field (Generate: 📏 dims
  // + 👣 steps/seed — the other tabs keep their params-pane controls for now)
  renderPromptChips();
  // Keep the Wan 2.1 multi-prompt layout scoped to the Video tab: switching
  // away must hide the extra fragment fields and restore the single prompt
  // wrap used by the other tools.
  if (typeof syncVideoPromptFields === 'function') syncVideoPromptFields();
  // The modal's action buttons (🩹 restore show/hide, per-tab ✨ glyph) must
  // follow the new tab even when the modal is already open (openPromptModal
  // early-returns in that case).
  updatePromptModalActions();

  // Enable/disable the action button(s) based on the prompt state
  updateActionButtons();
  // A generation running while switching tabs keeps the lock: switchTab
  // rebuilt #btnCol with fresh (enabled) buttons, so re-assert it.
  if (genLockActive) applyGenerationLock();

  // Portrait: sync the tabs dropdown trigger (icon) with the new tab
  updateTabsDropdown();
  // Keyboard tab switches (Ctrl+1..4) go through switchTab too — close the
  // dropdown so it never stays open over the new tab.
  closeTabsDropdown();
  // A chip popover left open on the old tab must not survive the switch.
  closeChipPopover();
  // Same for the 🕘 source-history popover.
  if (typeof closeSourceHistory === 'function') closeSourceHistory();
  // Lazy-restore the incoming tab's last result (only if its pane is empty
  // — a live session wins over persisted state). Preflighted: a stored file
  // cleaned by ComfyUI is dropped before it is ever requested.
  if (typeof restoreTabResultChecked === 'function') restoreTabResultChecked(name);
  else restoreTabResult(name);
}

// Builds the per-tab toolbar (model dropdown + ⚙️ advanced + ↺ reset) in the
// nav bar, right-aligned. Upscale has no model dropdown (SeedVR2 is fixed).
function renderToolbar(tab) {
  const tb = document.getElementById('tabsToolbar');
  if (!tb) return;
  let html = '';
  if (tab === 'generate') {
    const familyOptions = Object.entries(FAMILY_DEFAULTS).map(([key, d]) =>
      `<option value="${key}" data-key="${key}">${d.label}</option>`
    ).join('');
    html += `<div class="toolbar-model"><label>Model</label>
      <select id="genModelFamily" onchange="onModelFamilyChange(); savePersistedState()">
        ${familyOptions}
      </select></div>
      <button class="btn-gear-inline" onclick="openAdvancedModal()" title="Advanced parameters">⚙️</button>
      <button class="btn-reset" onclick="resetGenerate()" title="Reset">↺</button>
      <button class="btn-reset btn-trash" onclick="trashCurrentTab()" title="Clear gallery">🗑️</button>`;
  } else if (tab === 'edit') {
    const editOptions = Object.entries(EDIT_FAMILY_DEFAULTS).map(([key, d]) =>
      `<option value="${key}" data-key="${key}">${d.label}</option>`
    ).join('');
    html += `<div class="toolbar-model"><label>Model</label>
      <select id="editModelFamily" onchange="onEditFamilyChange(); savePersistedState()">
        ${editOptions}
      </select></div>
      <button class="btn-gear-inline" onclick="openAdvancedModal()" title="Advanced parameters">⚙️</button>
      <button class="btn-reset" onclick="resetEdit()" title="Reset">↺</button>
      <button class="btn-reset btn-trash" onclick="trashCurrentTab()" title="Clear gallery">🗑️</button>`;
  } else if (tab === 'face_swap') {
    // No model dropdown (the head-swap LoRA is resolved against the server
    // at runtime); the ⚙️ advanced modal opens EMPTY for now (a future
    // version).
    html += `<button class="btn-gear-inline" onclick="openAdvancedModal()" title="Advanced parameters">⚙️</button>
      <button class="btn-reset" onclick="resetFaceSwap()" title="Reset">↺</button>
      <button class="btn-reset btn-trash" onclick="trashCurrentTab()" title="Clear gallery">🗑️</button>`;
  } else if (tab === 'upscale') {
    html += `<button class="btn-reset" onclick="resetUpscale()" title="Reset">↺</button>
      <button class="btn-reset btn-trash" onclick="trashCurrentTab()" title="Clear gallery">🗑️</button>`;
  } else if (tab === 'video') {
    html += `<div class="toolbar-model"><label>Model</label>
      <select id="videoModelVersion" onchange="onVideoVersionChange()">
        <option value="wan21" data-key="wan21">Wan 2.1</option>
        <option value="wan22" data-key="wan22">Wan 2.2</option>
      </select></div>
      <button class="btn-gear-inline" onclick="openAdvancedModal()" title="Advanced parameters">⚙️</button>
      <button class="btn-reset" onclick="resetVideo()" title="Reset">↺</button>
      <button class="btn-reset btn-trash" onclick="trashCurrentTab()" title="Clear gallery">🗑️</button>`;
  }
  tb.innerHTML = html;
  // restore persisted selections
  if (tab === 'generate' && document.getElementById('genModelFamily')) {
    document.getElementById('genModelFamily').value = toolbarValues.genFamily;
  }
  if (tab === 'edit' && document.getElementById('editModelFamily')) {
    document.getElementById('editModelFamily').value = toolbarValues.editFamily;
    // Locks/unlocks steps + ColorMatch and the 🧩 Extend button for the family.
    if (typeof onEditFamilyChange === 'function') onEditFamilyChange();
  }
  if (tab === 'video' && document.getElementById('videoModelVersion')) {
    document.getElementById('videoModelVersion').value = toolbarValues.vidVersion;
  }
}

// In landscape (≥1024px) the prompt block (textarea + action buttons) AND the
// result URL row live inside the active tab's params pane — the URL hint sits
// below the textarea — and the bottom bar is hidden entirely, gaining vertical
// space. Portrait: everything stays in the bottom bar as before. The block and
// URL row are single shared elements (same textarea, same value) — only their
// parent changes.
function relayoutPrompt() {
  const block = document.getElementById('promptBlock');
  const urlRow = document.getElementById('resultUrlRow');
  const bar = document.getElementById('bottomBar');
  if (!block || !bar) return;
  const landscape = window.matchMedia('(min-width: 1024px)').matches;
  if (landscape) {
    const pane = document.querySelector(`#tab-${currentTab} .params-pane`);
    if (pane) {
      if (currentTab === 'upscale') {
        // Upscale (landscape): no prompt bar and no prompt — the 🔍 button
        // sits at the bottom-right of the params pane, just above the result
        // URL row. The prompt block stays out (no textarea).
        ensureUpscaleButton();
        if (block && block.parentElement !== bar) bar.appendChild(block);
      } else {
        // Order matters: the prompt block first, the URL hint row below it.
        if (block && block.parentElement !== pane) pane.appendChild(block);
      }
      if (urlRow && urlRow.parentElement !== pane) pane.appendChild(urlRow);
    }
    bar.style.display = 'none';
  } else {
    if (currentTab === 'upscale') {
      // Upscale (portrait): no prompt bar — the 🔍 lives in the params pane
      // with the seed; the result URL row goes there too (below them).
      const pane = document.querySelector('#tab-upscale .params-pane');
      if (pane && urlRow && urlRow.parentElement !== pane) pane.appendChild(urlRow);
      bar.style.display = 'none';
      return;
    }
    if (block.parentElement !== bar) bar.insertBefore(block, bar.firstChild);
    if (urlRow && urlRow.parentElement !== bar) bar.appendChild(urlRow);
    bar.style.display = 'flex';
  }
}

// Creates/keeps the 🔍 button at the bottom-right of the upscale params pane
// (landscape layout), just above the result URL row. Removes the portrait
// params-pane button first.
function ensureUpscaleButton() {
  const paneBtn = document.getElementById('btnUpscalePane');
  if (paneBtn) paneBtn.remove();
  const pane = document.querySelector('#tab-upscale .params-pane');
  if (!pane) return;
  let btn = document.getElementById('btnUpscaleLandscape');
  if (!btn) {
    btn = document.createElement('button');
    btn.id = 'btnUpscaleLandscape';
    btn.className = 'btn-generate btn-upscale-landscape';
    btn.textContent = '🔍';
    btn.title = 'Upscale';
    btn.onclick = generateUpscale;
    // Insert just above the result URL row (which relayoutPrompt places in
    // the params pane), so the button sits at the pane's bottom-right.
    const urlRow = document.getElementById('resultUrlRow');
    if (urlRow && urlRow.parentElement === pane) {
      pane.insertBefore(btn, urlRow);
    } else {
      pane.appendChild(btn);
    }
  }
}

// ── Tabs dropdown (portrait only) ──────────
// On vertical displays the nav bar is too small for the four tab buttons,
// so they condense into this dropdown: the trigger shows the ACTIVE tab
// (icon + label) and the menu lists all four. Landscape keeps the inline
// tab buttons (the dropdown is display:none there — responsive.css).
let tabsDropdownOpen = false;

function toggleTabsDropdown(e) {
  e.stopPropagation();
  tabsDropdownOpen = !tabsDropdownOpen;
  const menu = document.getElementById('tabsDropdownMenu');
  const btn = document.getElementById('tabsDropdownBtn');
  if (tabsDropdownOpen) {
    // Anchor the fixed menu under the trigger: the nav bar (.tabs) clips
    // absolutely-positioned descendants via its overflow-x:auto, so the
    // menu is fixed and positioned from the trigger's viewport rect.
    const r = btn.getBoundingClientRect();
    menu.style.left = r.left + 'px';
    menu.style.top = (r.bottom + 4) + 'px';
  }
  menu.classList.toggle('show', tabsDropdownOpen);
  btn.classList.toggle('open', tabsDropdownOpen);
}

function closeTabsDropdown() {
  tabsDropdownOpen = false;
  const menu = document.getElementById('tabsDropdownMenu');
  const btn = document.getElementById('tabsDropdownBtn');
  if (menu) menu.classList.remove('show');
  if (btn) btn.classList.remove('open');
}

// Sync the dropdown trigger (icon + label) and the active item highlight
// with the currently active tab. Uses currentTab (set by switchTab) and
// reads the matching inline .tab-btn — NOT document.querySelector('.tab-btn.active'),
// which can hit a stale/inline first match: in portrait the inline .tab-btn
// are display:none and switchTab's document.querySelector('[data-tab=..]')
// may resolve to the dropdown ITEM (it comes first in the DOM), leaving
// .tab-btn.active stale. currentTab is the single source of truth.
function updateTabsDropdown() {
  const icon = document.getElementById('tabsDropdownIcon');
  const label = document.getElementById('tabsDropdownLabel');
  const btn = document.querySelector(`.tab-btn[data-tab="${currentTab}"]`);
  if (btn) {
    const aIcon = btn.querySelector('.tab-icon');
    const aLabel = btn.querySelector('.tab-label');
    if (aIcon) icon.textContent = aIcon.textContent;
    if (aLabel && label) label.textContent = aLabel.textContent;
  }
  document.querySelectorAll('.tabs-dropdown-item').forEach(item => {
    item.classList.toggle('active', item.dataset.tab === currentTab);
  });
}

// Close the tabs dropdown when clicking anywhere outside it (the trigger
// button stops propagation, so its own toggle is unaffected).
document.addEventListener('click', (e) => {
  if (tabsDropdownOpen && !e.target.closest('#tabsDropdown')) closeTabsDropdown();
});

// ── Prompt modal (portrait only) ───────────
// The compact single-line prompt in the bottom bar opens a fullscreen field
// when tapped (openPromptModal — wired to the textarea's onclick). The
// .prompt-input-wrap (textarea + ✕ clear + 🪄 refine) is RELOCATED into the
// modal — the same elements, so the value and every handler keep working —
// and moved back to #promptBlock on close. While open, the wrap gets
// .modal-mode: the overlay buttons return to their original layout (✕
// top-right, 🪄 bottom-right over the large textarea). The action buttons
// (.btn-col) never leave the bar.
function openPromptModal() {
  if (window.matchMedia('(min-width: 1024px)').matches) return; // portrait only
  // The history popover would be covered by the modal — close it.
  if (typeof closeSourceHistory === 'function') closeSourceHistory();
  const modal = document.getElementById('promptModal');
  if (!modal || modal.classList.contains('show')) return;
  const input = activePromptInput();
  const wrap = document.querySelector('.prompt-input-wrap');
  const box = document.getElementById('promptModalBox');
  const dock = document.getElementById('promptChipsDock');
  if (!wrap || !box) return;
  // Keep the chips dock BELOW the field: insert the wrap before it.
  if (dock && dock.parentElement === box) box.insertBefore(wrap, dock);
  else box.appendChild(wrap);
  wrap.classList.add('modal-mode');
  modal.classList.add('show');
  fitPromptModal();   // fit to the visible area BEFORE focusing (keyboard)
  updatePromptModalActions();
  schedulePromptChipsLayout();
  // A generation running while the modal opens: the direct-generate button
  // must become the ⏹ stop button, not a disabled ✨.
  if (genLockActive) {
    const b = document.getElementById('promptGenerateBtn');
    if (b) makeStopButton(b);
  }
  input.focus();
}

function closePromptModal() {
  const modal = document.getElementById('promptModal');
  if (!modal || !modal.classList.contains('show')) return;
  const wrap = document.querySelector('.prompt-input-wrap');
  const block = document.getElementById('promptBlock');
  if (wrap && block) {
    wrap.classList.remove('modal-mode');
    block.insertBefore(wrap, block.firstChild); // back before the button column
  }
  modal.classList.remove('show');
  // Return docked chips to the wrap before it leaves the modal.
  layoutPromptChips();
  // Clear the visual-viewport fit (top/height) so the CSS inset:0 takes over.
  modal.style.top = '';
  modal.style.height = '';
  // The chips moved with the wrap — a popover anchored to them is stale now.
  closeChipPopover();
}

// Dismiss the portrait prompt modal when tapping OUTSIDE the prompt field:
// a click on the modal's backdrop (header, empty box space) closes it, while
// clicks on the textarea, its overlay buttons/chips and the docked chips row
// (outside the wrap, below it) keep working. The chip popover (#chipPopover) is a
// TOP-LEVEL element (outside the wrap) but only opens from a chip inside it
// — without this exemption, tapping the popover's own controls (📐 select,
// the +/− steppers) would close the whole modal: the AR picker got dismissed
// mid-selection (value never persisted) and the steppers killed the dialog
// instantly. Portrait-only: in landscape the modal is never shown.
document.addEventListener('click', e => {
  const modal = document.getElementById('promptModal');
  if (!modal || !modal.classList.contains('show')) return;
  // The docked parameter chips live OUTSIDE .prompt-input-wrap (below it),
  // so they must be exempt too or tapping them would close the modal.
  if (!e.target.closest('.prompt-input-wrap, #promptChipsDock, #chipPopover')) closePromptModal();
});

// ── Prompt modal direct actions ────────────
// The portrait prompt modal has overlay pills in its bottom-right corner:
// 🪄 refine (existing) + ✨ direct generation (per tab). The generate button
// is the SAME class as the toolbar buttons (.btn-generate) so the generation
// lock (makeStopButton/applyGenerationLock in api.js) turns it into the ⏹
// stop button automatically.

// Direct generation from the prompt modal: validates the prompt first (the
// per-tab generators do too, but we must not close the modal when there is
// nothing to run), closes the modal, then runs the active tab's action.
function promptModalGenerate() {
  const input = activePromptInput();
  const prompt = (input && input.value || '').trim();
  const needsPrompt = currentTab === 'generate' || currentTab === 'edit' || currentTab === 'video';
  if (needsPrompt) {
    if (currentTab === 'video' && typeof videoRequiredPromptInputs === 'function') {
      const missing = videoRequiredPromptInputs().findIndex(el => !(el.value || '').trim());
      if (missing >= 0) {
        return showToast(`Please write a prompt for fragment ${missing + 1}`);
      }
    } else if (!prompt) {
      return showToast('Please write a prompt first');
    }
  }
  closePromptModal();
  switch (currentTab) {
    case 'generate': generateImage(); break;
    case 'edit': generateEdit('edit'); break;
    case 'video': generateVideo(); break;
    case 'face_swap': generateFaceSwap(); break; // prompt optional
  }
}

// 🩹 Restore from the prompt modal (Edit only): no prompt required — closes
// the modal and runs the restore directly.
function promptModalRestore() {
  closePromptModal();
  generateEdit('restore');
}

// 🧩 Extend from the prompt modal (Edit only): no prompt required — closes
// the modal and runs the extension directly.
function promptModalExtend() {
  closePromptModal();
  generateEdit('extend');
}

// Set the glyph/title of the modal's direct-generate button for the active
// tab, and show/hide the 🩹 restore button (Edit only — the other tabs have
// no restore). Upscale has no prompt modal — hidden defensively. Skipped
// while a button is transformed into the ⏹ stop button (makeStopButton
// stash).
function updatePromptModalActions() {
  const btn = document.getElementById('promptGenerateBtn');
  const restore = document.getElementById('promptRestoreBtn');
  const extend = document.getElementById('promptExtendBtn');
  const refine = document.getElementById('btnPromptRefine');
  if (!btn) return;
  // Button visibility/labels differ per tab and change the action-pill width;
  // re-evaluate whether the parameter chips still fit beside them.
  schedulePromptChipsLayout();
  const cfg = {
    generate: { glyph: '✨', title: 'Generate' },
    edit: { glyph: '🖌️', title: 'Edit' },
    video: { glyph: '🎬', title: 'Generate video' },
    face_swap: { glyph: '🔄', title: 'Swap faces' },
  }[currentTab];
  if (!cfg) {
    // Upscale: NO prompt at all — no actions.
    btn.style.display = 'none';
    if (restore) restore.style.display = 'none';
    if (extend) extend.style.display = 'none';
    if (refine) refine.style.display = 'none';
    return;
  }
  btn.style.display = '';
  if (restore) restore.style.display = currentTab === 'edit' ? '' : 'none';
  if (extend) extend.style.display = currentTab === 'edit' ? '' : 'none';
  // 🪄 refine: generate/edit/video only — a face-swap prompt is an OPTIONAL
  // suffix to the workflow's built-in head_swap text, so refining it alone
  // would be misleading (no 🪄 in the bar either).
  if (refine) refine.style.display = currentTab === 'face_swap' ? 'none' : '';
  if (_genStopOrig.has(btn)) return; // already the ⏹ stop button
  btn.textContent = cfg.glyph;
  btn.title = cfg.title;
}

// Fit the fullscreen prompt modal to the ACTUAL visible area. The mobile
// keyboard does NOT resize position:fixed elements — the layout viewport
// stays the same and the keyboard just overlays it, so the textarea would
// end up hidden behind the keyboard. window.visualViewport tracks the real
// visible area (its height shrinks / offsetTop changes when the keyboard
// opens, closes or the page zooms); on every such event we set the modal's
// top + height to match it. With both top and height inline, the CSS
// bottom:0 (from inset:0) is ignored per the abs/fixed box rules.
function fitPromptModal() {
  const vv = window.visualViewport;
  if (!vv) return;
  const modal = document.getElementById('promptModal');
  if (!modal || !modal.classList.contains('show')) return;
  modal.style.top = (vv.offsetTop || 0) + 'px';
  modal.style.height = vv.height + 'px';
  schedulePromptChipsLayout();
}

if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', fitPromptModal);
  window.visualViewport.addEventListener('scroll', fitPromptModal);
}
window.addEventListener('resize', schedulePromptChipsLayout);

// ── Prompt parameter chips ─────────────────
// The per-tab parameter buttons are unified as chips OVERLAYED on the prompt
// textarea (.prompt-chips inside .prompt-input-wrap); clicking one opens a
// small popover (#chipPopover) with the actual controls. Each tab's former
// params-pane fields now live in a hidden block (#{tab}Params in the tab
// partials) and are moved into the popover body — only the ACTIVE tab's
// block is mounted. The control IDs are unchanged, so storage.js / the tool
// modules / reset work without modifications.

// Chip definitions per tab (kind -> icon + tooltip). The label ids follow
// CHIP_IDS below.
const CHIP_CONFIGS = {
  generate: [
    { kind: 'dims', icon: '📏', title: 'Image dimensions (aspect ratio, megapixels)' },
    { kind: 'stepseed', icon: '👣', title: 'Steps and seed' },
  ],
  edit: [
    { kind: 'stepseed', icon: '👣', title: 'Steps, seed and color match' },
    { kind: 'extend', icon: '⛶', title: 'Extend canvas (padding and feathering)' },
  ],
  face_swap: [
    // The chip carries NO separate icon — the LABEL renders each value with
    // its own emoji (🎚️ CFG, 👣 steps, 🎲 seed, 🎨 color match).
    { kind: 'stepseed', icon: '', title: 'CFG, steps, seed and color match' },
  ],
  video: [
    { kind: 'frames', icon: '🎞️', title: 'Duration, frames, crossfade and transition' },
    { kind: 'stepseed', icon: '👣', title: 'Steps and seed' },
  ],
  // Upscale has NO prompt textarea → no chip overlay; its seed control
  // lives directly in the params pane (reverted — see tab_upscale.html).
  upscale: [],
};

const CHIP_IDS = {
  dims: 'chipDims', frames: 'chipFrames', stepseed: 'chipStepSeed',
  extend: 'chipExtend',
};
const CHIP_LABEL_IDS = {
  dims: 'chipDimsLabel', frames: 'chipFramesLabel', stepseed: 'chipStepSeedLabel',
  extend: 'chipExtendLabel',
};
const CHIP_KIND_INFO = {
  dims: { title: 'Dimensions' },
  frames: { title: 'Frames & transition' },
  stepseed: { title: 'Steps & seed' },
  extend: { title: 'Extend image' },
};

// The params block id per tab. NB: Generate's block is GENparams (abbreviated
// from the original template) — the generic `${currentTab}Params` would look
// for a non-existent 'generateParams'. Upscale has no block (no chips).
const PARAMS_BLOCK_IDS = {
  generate: 'genParams', edit: 'editParams', video: 'videoParams', face_swap: 'faceSwapParams',
};

// ── Docked parameter chips (portrait prompt modal) ─────────────────
// The parameter chips are overlaid on the prompt's bottom-left and the
// action pills on its bottom-right. On narrow phones their labels can grow
// enough to collide, so when that happens we move the chips out of the
// text field into #promptChipsDock, a full-width row below it (inside the
// modal/app, not anchored to the textarea). When they fit, the overlay
// layout is left untouched. Only the portrait modal needs this: the compact
// bottom bar hides the parameter chips, and the wide layout never overlaps.
let _promptChipsRaf = 0;

function _promptChipsOverlapActions(wrap, chips) {
  // Measure from the natural overlay position even when currently docked.
  if (chips.parentElement !== wrap) wrap.appendChild(chips);
  const actions = document.querySelector('.prompt-actions');
  if (!actions || getComputedStyle(actions).display === 'none') return false;
  const c = chips.getBoundingClientRect();
  const a = actions.getBoundingClientRect();
  if (!c.width || !a.width) return false;
  return c.left < a.right && c.right > a.left &&
         c.top < a.bottom && c.bottom > a.top;
}

function layoutPromptChips() {
  const modal = document.getElementById('promptModal');
  const wrap = document.querySelector('.prompt-input-wrap');
  const chips = document.getElementById('promptChips');
  const dock = document.getElementById('promptChipsDock');
  if (!wrap || !chips || !dock) return;

  const modalOpen = !!modal && modal.classList.contains('show');
  if (!modalOpen) {
    if (chips.parentElement !== wrap) wrap.appendChild(chips);
    dock.classList.remove('show');
    return;
  }

  const docked = _promptChipsOverlapActions(wrap, chips);
  if (docked) dock.appendChild(chips);
  dock.classList.toggle('show', docked);
}

function schedulePromptChipsLayout() {
  if (_promptChipsRaf) return;
  _promptChipsRaf = requestAnimationFrame(() => {
    _promptChipsRaf = 0;
    layoutPromptChips();
  });
}

// Render the chips of the active tab and mount its params block into the
// popover body. Called on every tab switch (switchTab). Blocks are NEVER
// removed from the DOM (the controls' ids must keep resolving globally for
// storage.js / the tool modules); only the active tab's block is shown.
function renderPromptChips() {
  const popBody = document.getElementById('chipPopoverBody');
  const blockId = PARAMS_BLOCK_IDS[currentTab];
  if (popBody) {
    // Hide every mounted block except the active tab's.
    popBody.querySelectorAll('[data-params-block]').forEach(b => {
      b.hidden = b.id !== blockId;
    });
    const params = document.getElementById(blockId);
    if (params && params.parentElement !== popBody) {
      params.removeAttribute('hidden'); // visibility is per-tab + per-section
      popBody.appendChild(params);
    }
  }
  // The chip container: the prompt chips for tabs with a prompt (generate /
  // edit / video); upscale has none (its seed lives in the params pane).
  const box = document.getElementById('promptChips');
  const target = box;
  if (!target) return;
  const cfg = CHIP_CONFIGS[currentTab] || [];
  if (target.dataset.rendered === currentTab && target.children.length) {
    updatePromptChips();
    if (currentTab === 'video' && typeof syncVideoPromptFields === 'function') {
      syncVideoPromptFields();
    }
    return;
  }
  target.dataset.rendered = currentTab;
  target.innerHTML = cfg.map(c =>
    `<button class="prompt-chip" data-kind="${c.kind}" id="${CHIP_IDS[c.kind]}" onclick="toggleChipPopover('${c.kind}')" title="${c.title}">` +
      `<span class="chip-icon">${c.icon}</span><span class="chip-label" id="${CHIP_LABEL_IDS[c.kind]}">—</span>` +
    `</button>`
  ).join('');
  // The chips were just re-created: re-apply the Edit family's locks (⛶ Extend
  // is inert for Qwen Image 2.1).
  if (typeof applyEditFamilyControls === 'function') applyEditFamilyControls();
  updatePromptChips();
  // Video: show/hide the fragment prompt fields for the active duration.
  if (currentTab === 'video' && typeof syncVideoPromptFields === 'function') {
    syncVideoPromptFields();
  }
}

// Compact color-match strength for the chip: ALWAYS shown (including 0) so
// the user can see whether the feature is off. Two decimals only when needed
// (0.75, 0.05).
function _formatColorMatch(value) {
  const n = parseFloat(value);
  const v = Number.isFinite(n) ? Math.min(1, Math.max(0, Math.round(n * 100) / 100)) : 0;
  return ` 🎨 ${v}`;
}

// Refresh the chip labels from the active tab's controls.
function updatePromptChips() {
  // 📏 Dimensions (generate): the aspect ratio (the AR select value).
  const dimsLabel = document.getElementById('chipDimsLabel');
  if (dimsLabel) {
    const ar = document.getElementById('genAspectRatio');
    dimsLabel.textContent = (ar && ar.value) ? ar.value : '—';
  }
  // 🎞️ Frames (video). Wan 2.1 shows `frames·duration` (e.g. 81·10s);
  // Wan 2.2 keeps the plain frame count.
  const framesLabel = document.getElementById('chipFramesLabel');
  if (framesLabel) {
    const f = document.getElementById('videoFrames');
    if (currentTab === 'video' && toolbarValues.vidVersion === 'wan21') {
      const d = document.getElementById('videoDuration');
      const blend = document.getElementById('videoClipBlend');
      const black = document.getElementById('videoThroughBlack');
      const marks = [
        (blend && blend.checked) ? '🧬' : '',
        (black && black.checked) ? '🌑' : '',
      ].filter(Boolean).join(' ');
      framesLabel.textContent = `${(f && f.value) || '81'}·${(d && d.value) || '5'}s${marks ? ` ${marks}` : ''}`;
    } else {
      framesLabel.textContent = (f && f.value) ? f.value : '—';
    }
  }
  // ⛶ Extend (edit): totals of the horizontal and vertical padding. Once any
  // edge is set, the square-corners icon disappears and only the non-zero
  // axis totals are shown (`↔ 500`, `↕ 300` or both) — no zero placeholders.
  const extendChip = document.getElementById('chipExtend');
  const extendLabel = document.getElementById('chipExtendLabel');
  if (extendLabel) {
    const l = parseInt(document.getElementById('editPadLeft')?.value, 10) || 0;
    const r = parseInt(document.getElementById('editPadRight')?.value, 10) || 0;
    const t = parseInt(document.getElementById('editPadTop')?.value, 10) || 0;
    const b = parseInt(document.getElementById('editPadBottom')?.value, 10) || 0;
    const h = l + r, v = t + b;
    const active = !!(h || v);
    if (extendChip) extendChip.classList.toggle('icon-hidden', active);
    extendLabel.textContent = active
      ? [h ? `↔ ${h}` : '', v ? `↕ ${v}` : ''].filter(Boolean).join(' ')
      : '0';
  }
  // 👣 Steps & seed (generate/edit/video): the dice sits at the far right
  // while the seed is random; when it is FIXED the dice disappears. Edit/
  // Face swap append "🎨 strength" before the dice while the color-match
  // value is > 0. Face swap also prefixes the CFG; the seed NUMBER is never
  // shown on the chip.
  const ssLabel = document.getElementById('chipStepSeedLabel');
  if (ssLabel) {
    if (currentTab === 'face_swap') {
      const cfgEl = document.getElementById('fsCfg');
      const steps = document.getElementById('fsSteps');
      const rnd = document.getElementById('fsSeedRandom');
      if (cfgEl && steps) {
        const cfg = parseFloat(cfgEl.value);
        const cfgTxt = (isNaN(cfg) ? 1 : cfg).toFixed(1); // one decimal
        const stepsTxt = (parseInt(steps.value, 10) || 6);
        // 🎚️ CFG 👣 steps 🎨 strength 🎲 — dice only while the seed is
        // random, always at the far right; the seed number/emoji never
        // appear on the chip.
        // One space after each emoji: like Edit's chip (icon span + gap),
        // the values must not hug the emojis.
        const colorTxt = _formatColorMatch(document.getElementById('fsColorMatch')?.value);
        // Values first, dice at the far right (the numbers act as separators).
        ssLabel.textContent = '🎚️ ' + cfgTxt + ' 👣 ' + stepsTxt + colorTxt +
          ((rnd && rnd.checked) ? ' 🎲' : '');
      }
    } else {
      const ids = {
        generate: ['genSteps', 'genSeedRandom'],
        edit: ['editSteps', 'editSeedRandom'],
        video: ['videoSteps', 'videoSeedRandom'],
      }[currentTab];
      if (ids) {
        const steps = document.getElementById(ids[0]);
        const rnd = document.getElementById(ids[1]);
        if (steps) {
          const colorTxt = currentTab === 'edit'
            ? _formatColorMatch(document.getElementById('editColorMatch')?.value)
            : '';
          // MOSS Image exposes 🎚️ CFG (the only family whose guiders accept
          // a value other than 1.0). The chip's fixed 👣 icon is hidden for
          // MOSS so the label reads CFG first and steps second, exactly like
          // the face-swap chip: 🎚️ 1.0 👣 8 🎲.
          const mossCfg = currentTab === 'generate' && toolbarValues.genFamily === 'moss';
          let cfgTxt = '';
          let stepsTxt = `${steps.value}`;
          if (mossCfg) {
            const cfgEl = document.getElementById('genCfg');
            const cfg = parseFloat(cfgEl?.value);
            cfgTxt = '🎚️ ' + formatGenCfg(isNaN(cfg) ? 1 : cfg) + ' ';
            stepsTxt = '👣 ' + steps.value;
          }
          // Values first, dice at the far right (the numbers act as separators).
          ssLabel.textContent = cfgTxt + stepsTxt + colorTxt +
            ((rnd && rnd.checked) ? ' 🎲' : '');
        }
      }
    }
  }
  // Keep the Extend popover's Source/Output estimate in sync with the
  // padding controls and the loaded source dimensions.
  if (typeof updateEditExtendInfo === 'function') updateEditExtendInfo();
  // The 👣 chip gains 🎚️ CFG only for MOSS Image; keep its tooltip honest
  // and hide the fixed 👣 chip icon so the label starts with CFG.
  if (currentTab === 'generate') {
    const ssChip = document.getElementById(CHIP_IDS.stepseed);
    if (ssChip) {
      const mossChip = toolbarValues.genFamily === 'moss';
      ssChip.title = mossChip ? 'CFG, steps and seed' : 'Steps and seed';
      const icon = ssChip.querySelector && ssChip.querySelector('.chip-icon');
      if (icon) icon.style.display = mossChip ? 'none' : '';
    }
  }
  // Chip labels change their width (e.g. ↔/↕ padding totals): re-check the
  // overlay vs. the modal's action pills.
  schedulePromptChipsLayout();
}

// Open the chip popover showing the matching section of the active tab's
// params block ('dims'/'frames'/'stepseed'/'seed' → #{tab}Params{Kind}),
// anchored under the clicked chip. Repositions above the chip when it would
// overflow the bottom of the viewport.
function openChipPopover(kind) {
  const pop = document.getElementById('chipPopover');
  const block = document.getElementById(PARAMS_BLOCK_IDS[currentTab]);
  if (!pop || !block) return;
  block.querySelectorAll('[data-chip-section]').forEach(s => {
    s.hidden = s.dataset.chipSection !== kind;
  });
  const info = CHIP_KIND_INFO[kind] || {};
  // Step & seed popover header follows the tab's controls. Edit/Face swap
  // add the color-match strength to the same popover.
  let title = info.title || kind;
  if (kind === 'stepseed') {
    if (currentTab === 'face_swap') title = 'CFG, steps, seed & color';
    else if (currentTab === 'generate' && toolbarValues.genFamily === 'moss') title = 'CFG, steps & seed';
    else if (currentTab === 'edit') title = 'Steps, seed & color';
  }
  document.getElementById('chipPopoverTitle').textContent = title;
  // Show first so the popover has a measurable size.
  pop.dataset.kind = kind;
  pop.classList.add('show');
  const chip = document.getElementById(CHIP_IDS[kind]);
  if (chip) {
    const r = chip.getBoundingClientRect();
    const pw = pop.offsetWidth || 280;
    const ph = pop.offsetHeight || 160;
    let left = Math.min(r.left, window.innerWidth - pw - 8);
    let top = r.bottom + 6;
    if (top + ph > window.innerHeight - 8) top = Math.max(8, r.top - ph - 6);
    pop.style.left = Math.max(8, left) + 'px';
    pop.style.top = top + 'px';
  }
  updatePromptChips();
}

// Chip click: opens the popover, or switches sections when another chip is
// clicked while the popover is open, or closes when the same chip is clicked
// again. (There is no backdrop — the chips stay clickable, see below.)
let chipPopoverKind = null;
function toggleChipPopover(kind) {
  const pop = document.getElementById('chipPopover');
  const open = pop && pop.classList.contains('show');
  if (open && chipPopoverKind === kind) {
    closeChipPopover();
    return;
  }
  chipPopoverKind = kind;
  openChipPopover(kind);
}

function closeChipPopover() {
  chipPopoverKind = null;
  const pop = document.getElementById('chipPopover');
  if (pop) pop.classList.remove('show');
  // The Edit live Extend frame belongs to the ⛶ popover — hide it.
  if (typeof updateEditExtendPreview === 'function') updateEditExtendPreview();
}

// Close when clicking outside the popover and the chips (a click on the
// chips themselves toggles, never closes from behind).
document.addEventListener('click', e => {
  if (e.target.closest('#chipPopover, #promptChips')) return;
  closeChipPopover();
});

// Close the popover with Escape (the modal Esc handler in main.js coexists).
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeChipPopover();
});


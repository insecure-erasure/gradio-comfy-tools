# Frontend Design — Comfy Tools

> **Source of truth: the code** (`templates/` + `static/`). `docs/mockup.html` is the
> historical design template/spec and is **never edited for functionality**;
> the working UI has evolved beyond it (see the deviations listed in §8).
> If this document conflicts with the code, the code wins.
>
> Backend spec in `docs/BACKEND.md`, implementation plan in `docs/PLAN.md`.

## 1. Layout

Full-screen app (`100dvh`, no page scroll), in columns:

```
┌───────────────────────────────────────────────────────────────┐
│ Nav: [☰] [🖼️ Generate] [🖍️ Edit] [👨🏻 Face swap] [🔍 Upscale] [🎬 Video] │ [toolbar por tab ▸] │
├───────────────────────────────┬───────────────────────────────┤
│  Output pane (flex 6)         │  Params pane (flex 4)         │
│  result / slider / video      │  prompt (fills the pane) +    │
│  background #111122, centered │  parameter chips (📏/👣/🎞️)   │
├───────────────────────────────┴───────────────────────────────┤
│  Bottom bar (portrait only): prompt + result URL row          │
└───────────────────────────────────────────────────────────────┘
```

- **Nav** (`templates/partials/nav.html`): ☰ hamburger (settings menu) at the
  left + 5 tab buttons (in **landscape**). The right side holds
  `#tabsToolbar`, a per-tab toolbar rebuilt by `renderToolbar(tab)` in
  `static/js/tabs.js`:
  - **Generate**: Model dropdown (Krea 2, FLUX.2 Klein, Z-Image Turbo, Qwen
    Image 2.1 — default **Krea 2**) + ⚙️ + ↺
  - **Edit**: Model dropdown (FLUX.2 Klein — default —, Qwen Image 2.1) + ⚙️
    + ↺
  - **Face swap**: ⚙️ + ↺ (no model selector)
  - **Upscale**: ↺ only (SeedVR2 fixed, no ⚙️)
  - **Video**: Model dropdown (Wan 2.1, Wan 2.2) + ⚙️ + ↺
- **Portrait-only tabs dropdown**: on vertical displays (<1024px) the nav
  bar is too small for five tab buttons, so they condense into a dropdown
  (`#tabsDropdown`): the trigger shows the ACTIVE tab as an **icon only**
  (no letters — they appear only when the menu opens) + a ▾ caret, and the
  menu lists all five (icon + label, active one highlighted). The
  inline `.tab-btn` stay in the DOM (hidden by `responsive.css`; landscape
  needs them and `switchTab` keeps marking the active one).
  `updateTabsDropdown()` (called at the end of `switchTab`) syncs the
  trigger icon and the menu highlight; `toggleTabsDropdown` /
  `closeTabsDropdown` manage open/close. The menu is `position: fixed` and
  JS anchors it under the trigger on open (the nav bar's
  `overflow-x: auto` would clip an absolutely-positioned descendant);
  clicking outside closes it, and it is force-closed when crossing the
  breakpoint.
- **Landscape (≥1024px)**: the prompt block (textarea with its ✕ clear +
  the parameter chips 📏/👣/🎞️/⛶ bottom-left and the ACTION chips
  🪄/🩹/🧩/✨
  bottom-right — all INSIDE the field) and the result URL row are
  relocated into the active
  tab's params pane by `relayoutPrompt()` (`tabs.js`); the bottom bar is
  hidden. The URL row sits **below** the prompt, pinned to the pane bottom.
  There is **one INDEPENDENT textarea per tab** (generate/edit/face_swap/
  video; Upscale has none) inside the shared `.prompt-input-wrap` — each field
  keeps its own value permanently, so prompts can never mix.
  `switchTab()` only toggles which field is visible (`.prompt-input.active`),
  and `clearPrompt` (✕) clears only the active tab. `promptsByTab`
  (state.js) mirrors the fields for localStorage persistence (storage.js),
  restored once at startup.
- **Portrait (<1024px)**: everything stays in the bottom bar (prompt +
  URL row); the five tab buttons condense into the tabs
  dropdown (icon + label of the active tab as the trigger). The prompt is a
  **compact single-line field** that CONTAINS the action chips (🩹/🧩/✨
  bottom-right, horizontal — the user can generate WITHOUT opening the
  modal); the ✕ clear, the 🪄 refine chip (the `.btn-col` one AND the
  `.prompt-actions` overlay) and the parameter chips are
  **hidden in the bar** — 🪄 exists ONLY inside the prompt modal.
  **Tapping the field opens a fullscreen
  prompt modal**
  (`#promptModal`): the same `.prompt-input-wrap` is relocated into it
  (`.modal-mode`) with a large textarea and its overlay actions: **✕ clear
  top-right** (recovered — it was hidden by the compact-bar rule because
  the modal lives inside `.bottom-bar`), and at the **bottom-right four
  pills larger than the chips**: **🪄 refine** + **🩹 restore** (Edit only,
  right of 🪄) + **🧩 extend** (Edit only, right of 🩹) + **✨ direct
  generation**
  (the active tab's action: ✨ Generate / 🖌️ Edit / 🎬 Video — `promptModalGenerate`
  validates the prompt, closes the modal and runs the tool; `promptModalRestore`
  and `promptModalExtend` run their mode directly; the ✨ uses the accent
  background like the buttons outside, while 🪄/🩹/🧩 stay neutral pills).
  While a
  generation runs the matching modal button becomes the ⏹ stop button like
  the toolbar buttons, and the ✕ is disabled). The wrap's own `.btn-col`
  is hidden inside the modal (`.prompt-input-wrap.modal-mode .btn-col`).
  The chips (📏/👣/🎞️) also
  appear inside the modal: normally overlaid on the field bottom-left, but
  when their labels would collide with the bottom-right action pills (narrow
  phones), `layoutPromptChips()` moves them to `#promptChipsDock`, a
  full-width row below the field inside `#promptModalBox` — so they keep an
  app/modal-relative position instead of overlapping the generation chips.
  The dock is only used while the modal is open and only when the overlay
  positions actually intersect; wide layouts (and tablets with room) keep
  the original overlay. A header holds a ✓ Done button to close.
  `openPromptModal`/`closePromptModal` (`tabs.js`); closed when crossing
  the breakpoint (`main.js`) or tapping outside the prompt field. The modal
  **fits the visible area when the mobile keyboard opens**: the keyboard
  does not resize `position: fixed` elements, so `fitPromptModal()`
  listens to `window.visualViewport` resize/scroll and sets the modal's
  top+height to the real viewport (cleared on close).

### Responsive

- **< 1024px**: the inline tab buttons are hidden and the **tabs dropdown**
  takes their place (icon-only trigger + ▾ caret; the labels appear only
  inside the menu); the nav toolbar's **Model** label is hidden too
  (landscape keeps it). `.split` stacks to a
  column — output fills all available height, prompt at the
  bottom bar. The Generate/Edit/Face swap/Video **params panes are hidden**
  (their controls live in the prompt chips → fullscreen prompt modal); Upscale
  keeps its params pane (seed + 🔍 + URL row).
- **< 768px**: more compact paddings.

## 2. Tabs and per-tab action buttons

| Tab | Icon | Action buttons | Prompt visible |
|---|---|---|---|
| Generate | 🖼️ | `🪄` (refine prompt) + `✨` (needs prompt) | Yes |
| Edit | 🖍️ | `🪄` (refine) + `🩹 Restore` (always active) + `🧩 Extend` (always active) + `🖌️ Edit` (needs prompt) — order 🪄 · 🩹 · 🧩 · 🖌️ | Yes |
| Face swap | 👨🏻 | `🔄` (needs both source images; no refine) | Optional |
| Upscale | 🔍 | `🔍` (no prompt needed) | No |
| Video | 🎬 | `🪄` (refine) + `🎬` (needs prompt) | Yes |

- Buttons that require a prompt are **disabled while the prompt is empty**
  and re-enabled as you type; a transparent click-catcher overlays the
  disabled button to show a "Please write a prompt first" toast
  (`updateActionButtons` in `api.js`, `btn-catcher` in `tabs.js`).
- **During a generation** (any tool): every prompt textarea is **locked**
  (typing blocked, dimmed), the 🪄 refine buttons and every OTHER action
  button are disabled — including the complementary 🖌️/🩹/🧩 in Edit (running
  any Edit mode blocks the other two) and the Upscale buttons
  wherever they sit. The action button that STARTED the generation
  transforms into the ⏹ **stop** button (see §4.9). Clicking a disabled
  action shows the "Generation in progress…" toast (click-catcher swap).
  The lock is released when the request settles (success, error, cancel).
  `setPromptInputsLocked()` touches ALL `.prompt-input` fields (not just
  `activePromptInput()`), so switching tools mid-generation cannot strand
  the original field disabled. Buttons are **re-asserted on tab switch**
  (`switchTab` rebuilds `#btnCol` with fresh buttons —
  `setGeneratingUi`/`applyGenerationLock` in `api.js`).
- `🩹 Restore`, `🧩 Extend` and `🔍 Upscale` never require a prompt.
- **Crop and Adjust are not action buttons.** They are canvas tools: their
  buttons sit on the Edit output pane (Adjust left of Crop, both left of
  ⛶) and open their editor directly (inline on desktop, fullscreen on the
  stacked layout). This keeps them out of the prompt/chip modal and makes
  them usable in portrait.
- **🪄 prompt refiner**: refines the active tab's prompt via a llama-server
  OpenAI-compatible API (configured in the ☰ menu — Refiner URL, Model and
  System prompt). The **🤖 Model** select lists what the llama.cpp router
  serves (`GET /api/refiner-models`, refreshed when the refiner URL
  changes); "Auto (router default)" picks the first model that is not
  flagged as too heavy (9B models are skipped by default via
  `REFINER_EXCLUDE`). The choice persists in the config file
  (`prompt_refiner_model`) and is sent as `model` in every refinement
  request. In **landscape** it is a chip at the
  bottom-right of the prompt field, before the generate chip (Generate/Edit/Video);
  in **portrait** it is a pill in
  the prompt modal's bottom-right actions (next to 🩹/🧩/✨). `refinePrompt()`
  streams the refined text live into the textarea via **SSE** (`POST
  /api/refine-prompt` with `stream:true`, read with fetch's ReadableStream),
  showing a live tok/s estimate in the
  result URL row and the final `✨ tokens · tok/s avg` stats on completion;
  cancel (⏹) restores the original prompt. Refining also locks every
  `.prompt-input` (`setPromptInputsLocked(on, 'refining')`), and the stream
  is pinned to the tab that started it (`refineTab`), so switching tools
  mid-stream neither strands a disabled field nor saves the refined text
  under the wrong tab. On completion it syncs that tab's prompt store.
- On tab switch: each tab's parameters **persist** (the DOM is not rebuilt);
  the result row is **cleared** (progress + timing) — EXCEPT while a
  generation runs: then the live progress/timing stay put, because the row
  is the global job-status display. `lastGeneratedUrl`
  persists for chaining (🔗 fills the source field of Edit/Upscale/Video and
  the **base** field of Face swap).
  It always points to the last **image** result (generate/edit/restore/
  extend/face swap/upscale) — generated videos never overwrite it (img2vid needs an image
  source, so a video is never a valid chain target).
- Shortcuts: `Ctrl+1..5` switches tabs; `Esc` closes the modal. In the
  normal view ←/→ navigate the ACTIVE tool's result history exactly like the
  pane ‹ › buttons, `Delete` removes the generation shown in the pane
  (no confirmation) and **`i`** toggles the ℹ️ information panel of the
  shown result (§4.10; the same key works inside the fullscreen gallery). The preview pane is also focusable (`tabindex="0"`) for
  the focus ring, but the arrows do not require clicking it (a click on the
  result opens the lightbox). Text inputs/selects keep their own arrows and
  `Delete`; overlays (fullscreen gallery, prompt/advanced modals,
  chip/source popovers, menus) keep their own keyboard handling.

## 3. Control inventory per tab

### 3.1 Generate 🖼️

Toolbar (nav): Model dropdown + ⚙️ + ↺.

| Model | base models | auto steps | vae scale |
|---|---|---|---|
| Krea 2 (default) | Krea 2 | 8 | 16 |
| FLUX.2 Klein | FLUX.2 Klein | 6 | 16 |
| Z-Image Turbo | Z-Image Turbo | 9 | 16 |
| Qwen Image 2.1 | Qwen Image 2.1 (default) · Uncensored Omni | 8 (locked) | 16 |
| MOSS Image | MOSS Image SFT (default) · Dirty Moss V3 · Jib Mix MOSS V3 · Kromoss | 8 (9 with randomness) | 16 |

With **Increase randomness** enabled the step budget and rounding come from
the variability config instead: Z-Image Turbo 10 steps / 16, Krea 2 9 steps /
16, FLUX.2 7 steps / 16, Qwen Image 2.1 9 steps / 16, MOSS Image 9 steps / 16
(its stepper stays editable: the number sent is the TOTAL of the two stages).

The per-family defaults (labels, auto steps, VAE scale, variability step
budget, `fixedSteps`) come from `FAMILY_DEFAULTS` in `static/js/state.js`, the
frontend mirror of `FAMILY_CONFIGS` in `tools/generate.py`. The toolbar
options are built from that object; `tabs.js` no longer carries
`data-steps`/`data-vae`. The CHECKPOINTS are not mirrored: they come from the
API, which owns the family/base-model definition.

**Two levels, one dropdown each.** The toolbar's *Model* dropdown selects the
**family** (Krea 2, FLUX.2 Klein, Z-Image Turbo, Qwen Image 2.1, MOSS Image). Inside the ⚙️
advanced modal, **Model** lists **only the checkpoints of that family that
ComfyUI actually has installed** — real filenames, fetched from
`/api/diffusion-models?family=<family>` (cached per family, refreshed on each
open). The family default is pre-selected; `missing` entries (declared but not
installed) raise a warning toast, and a family with nothing installed disables
the select with an explicit message instead of offering a broken choice.

MOSS Image adds a second scoped dropdown in ⚙️: **Text encoder** (Qwen 3.5
9B / Qwen 3.5 4B, default 4B). Its value is sent as `text_encoder` only for
that family (the same rule as `base_model`), and the backend maps it to the
graph's `Custom Combo` index. The options come from the family API payload
(`text_encoders` + `default_text_encoder`), with `FAMILY_DEFAULTS.moss` as
an offline mirror. MOSS is also the only Generate family with a user-editable
**🎚️ CFG**: its 👣 chip exposes the stepper (0–8, step 0.05, default 1.0; 0 =
no guidance), sent as `cfg` and written to both CFG guiders. Values are shown
without trailing zeros (`1.0`, `1.05`, `1.1`, `1.15`). The static 👣 chip icon
is hidden for MOSS so the label reads **CFG first, then steps**
(`🎚️ 1.0 👣 8 🎲`). The other families keep their workflow's fixed 1.0 and
never send it.

In the same ⚙️ modal, MOSS splits the LoRAs into **Step-distillation LoRA**
(single select: DMD/DMD2, `...-steps-...`, `distill`; DMD2 is selected by
default the first time) and the regular **LoRA config** editor (everything
else in `moss/`). Both merge into the same `lora_config` array on save, so the
Power Lora Loader and `moss_t2i.json` are unchanged.

The value is the exact filename, stored as `base_model` **together with
`base_family`**, and `generateImage()` only sends it while that family is the
active one — a pick made for another family never reaches the API. Switching
checkpoint does not recalculate steps or resolution: it only changes which
weights — and, for Qwen, which sigma source (the backend maps the file to the
graph's `Custom Combo` index) — the workflow loads. The Generate tab no
longer shows the generic diffusion-model list, so it has no free-form filename
override; Edit works the same way (its ⚙️ *Model* also lists the family's
installed checkpoints, never the raw file list).

**Qwen Image 2.1 uses `fixedSteps: true`**: the workload is pinned by the
workflow's sigma schedule (the turbo checkpoint's `ManualSigmas` list *is* the
schedule), so `syncVariabilitySteps()` writes 8 (or 9 with randomness) and
disables the 👣 input + its −/+ buttons. The stepper is re-enabled when
switching to any other family.

**Parameter chips** (overlaid on the prompt textarea — the params pane is
empty and the prompt fills it; see also deviation 14):
- **📏 Dimensions** — shows the current **aspect ratio** (e.g. `2:3`). Its
  popover holds `↔️ W` readonly · `↕️ H` readonly · `📐 AR` dropdown
  (`2:3` default, `3:4`, `4:5`, `5:7`, `9:16`, `1:1`, `3:2`, `4:3`, `5:4`,
  `7:5`, `16:9`) · `🔲 MP`
  stepper (0.1–2.0, step 0.1, default 1.0).
- **👣 Steps & seed** — shows `steps 🎲` while the seed is random; when
  the seed is **fixed**, the dice disappears (steps only) — that is the
  visual cue. Its popover
  holds the `👣 Steps` stepper (1–50, auto-updates on model change) and the
  `🌱 Seed` stepper + `🎲` (checked by default).

**LoRAs**: managed in the advanced modal via the inline row editor (see §4.7).

### 3.2 Edit ✏️

- **Output pane**: collapsible URL field (bottom-left) + 📁/🔗/🕘 buttons
  (bottom-right, 📁 just left of 🔗 and 🕘 left of 📁) over an
  **`Original | <Result>` toggle** (Original | Edited / Restored / Extended /
  Cropped / Adjusted): the pane ALWAYS shows one image at a time, with the
  toggle centered at the top of the image (see §4.4). The result side is the
  default; `Original` reveals the source. While the **source preview** is
  shown, a discreet `W × H` badge sits
  above the 📁/🔗 buttons (right-aligned, no MP) with the loaded image's
  natural dimensions.
- **Toolbar**: **Model** dropdown (`#editModelFamily`: FLUX.2 Klein / Qwen
  Image 2.1), then ⚙️ + ↺. The choice is persisted in
  `toolbarValues.editFamily` and drives the whole tab:
  - the ⚙️ **Model** field lists that family's installed checkpoints
    (`/api/diffusion-models?family=...`, sent as `base_model` + `base_family`).
  - **Qwen Image 2.1** pins 👣 steps at 8 (the graph's sigma schedule is the
    technique) and locks the 👣 input and its −/+ buttons; it disables
    🎨 Color match (no `ColorMatch` node in that graph, value forced to 0, its
    stepper inert) and makes 🧩 Extend (outpaint) and the ⛶ chip inert — the
    Qwen flow cannot outpaint yet. Switching back to FLUX.2 restores all three
    controls and the default step count (6).
- **Actions**: 🪄 refine · 🩹 Restore · 🧩 Extend · 🖌️ Edit. The Edit button
  requires a prompt; Restore is always active; Extend is disabled (button and
  ⛶ chip) while the Qwen family is selected.
- **Restore is composed by the workflow**, in both families: the graph holds a
  `Restore prompt` sentence, joins it to your text with a blank line and picks
  the result with a `Restore mode` boolean (the backend only flips it), and the
  same boolean inserts the graph's `Restore LoRA` — a dedicated
  `Power Lora Loader` whose only slot holds it, i.e. dynamic slots instead of a
  strict `LoraLoaderModelOnly` — before your ⚙️ LoRAs. With no prompt typed, the
  injected text is the restore sentence alone. The
  FLUX.2 prefix ends in a comma and its sentence is its own; Qwen's is a closed
  sentence.
- **Crop**: a separate overlay button on the output pane (top-right, left
  of ⛶), not part of the action row. It opens on the image currently shown
  (active compare side or source) and uses a shared editor:
  - Desktop (`≥1024px`): **inline in the output pane**.
  - Stacked/vertical layout (`<1024px`): **fullscreen**, with safe-area
    padding and larger touch targets.
  - There is no top title bar: the preview uses the full top area. The
    bottom strip has the live dimensions/ratio on the left, the
    `Keep / Free / 1:1` presets centered and `Cancel / Apply` right-aligned.
  - Drag the four corner handles to resize, drag inside the box to move,
    or pick `Keep` / `Free` / `1:1`. `Keep` uses the image's own aspect ratio
    and also resets to the full frame. The dimensions readout shows the
    nearest **typical** aspect ratio; it is prefixed with `~` when
    approximate (`816 × 1216 · ~2:3`) and has no tilde when exact
    (`600 × 600 · 1:1`).
    Arrow keys nudge (Shift = 10 px), `Esc` cancels, `Enter` applies,
    double-clicking inside the selection applies, and clicking the dark
    area outside the image cancels. Apply is disabled while the selection
    is the full image.
  - The selection is stored in source-image pixels, so resizing/rotating
    keeps it; the rendered box uses percentages.
  - On Apply the editor closes and the result lands as a new `cropped`
    comparison/gallery entry (the source stays available in the gallery).
- **Adjust**: the button left of Crop opens a panel on the image currently
  shown. It has three sliders — **Brightness**, **Contrast**, **Saturation** —
  labelled with compact symbols (`☀️`, `🌗`, `🌈`) and accessible
  `aria-label`s. Values are relative percent (`-100…+100`, `0` = neutral),
  with a live `%` readout (positive values get a `+` sign). All controls live in the bottom strip:
  sliders on the left and a `Reset / Cancel / Apply` column on the right;
  there is no top title bar, so the preview gets the full top area.
  The preview uses CSS `brightness() contrast() saturate()` (same order as
  the ComfyUI node; close but not pixel-identical to PIL). `Apply` is
  disabled while all three are neutral. One `LayerColor: Brightness &
  Contrast` node applies all three in one job; the result lands as
  `kind="adjust"` with an `Original / Adjusted` toggle and an `adjusted`
  badge. In the FULLSCREEN gallery the same entry is shown with the draggable
  slider (adjust preserves the source dimensions, so the overlay is
  pixel-aligned — see §4.4).
- **Params**: two chips over the prompt textarea:
  - **👣 Steps & seed** — shows `steps 🎲` (steps only when the seed is
    fixed — the dice disappears). Its popover holds, in order, the `👣
    Steps` stepper (1–15, default 6), the **🎨 Color match** stepper (0–1,
    step 0.01, default 0.25; 0 = off; hold to accelerate 0.01 → 0.05 → 0.1)
    and the `🌱 Seed` stepper + `🎲` as the **last row**. The same value
    feeds Edit and Extend (`color_match` → `Color Match.strength`); Restore
    forces it to 0 for now.
    The chip always appends `🎨 <strength>` before the dice, including
    `🎨 0` when off (e.g. `6 🎨 0.25 🎲` by default, `6 🎨 0 🎲` when
    switched off, or `6 🎨 0.5 🎲` after raising it); the old `·`
    separators were removed. Changing any
    Extend padding (with at least one edge > 0) automatically sets the
    strength to 0.5; pressing 🩹 Restore sets it to 0 (Restore does not use
    ColorMatch for now, so the control reflects the actual run).
  - **⛶ Extend** — shows only the modified axes: `↔ h` and/or `↕ v` (e.g.
    `↔ 500`, `↕ 300`, `↔ 500 ↕ 300`); a zero axis is omitted. The ⛶ icon is
    hidden once any padding is set, and the chip shows `0` (with the icon)
    only when all four edges are zero. Its popover holds Top / Bottom on one
    row, Left / Right on the next and Feathering below. Padding is
    `0–1024 px` (1.5 MP working canvas); feathering is `0–256` (default 40).
    A plain stepper click changes 1 px; holding accelerates through
    `1 → 2 → 4 → 8 → 16 → 32 → 64` every 8 repeat ticks (400 ms delay,
    80→25 ms interval). The popover also shows `Source: W × H` and a live
    `Output ≈ W × H` estimate (the latter mirrors ImageScaleToTotalPixels +
    the conditional source-density restore, without MP). The popover footer
    has small **Reset** and **Apply** buttons: Reset restores all padding to
    0 and feathering to 40; Apply closes the popover and, in portrait, the
    fullscreen prompt modal so the output pane is visible.
    Whenever the Edit tab has a source image **and at least one edge is
    > 0**, the source preview shows a live dashed frame of the resulting
    canvas: the frame is centered in the available pane area (leaving room
    for the bottom controls) and the image sits at its **real padding
    offset** inside it (asymmetric padding is visible), scaled down to fit.
    Padding is converted from working-canvas pixels (`pad * src / work`)
    before drawing. With all edges at 0 no frame is drawn. The preview is
    **persistent and independent of the popover/modal**: it stays visible
    after closing them, so on a phone the user can leave the prompt modal
    and inspect the result. It clears when the source changes, a result
    lands, the tab changes, or a generation starts.
- **Extend/Crop/Adjust result**: same `#editCompare` layers, same
  **`Original | <Result>` toggle** (`Original | Extended`, `Original |
  Cropped`, `Original | Adjusted`), result side by default — the pane is
  always the toggle (no overlay slider, no drag), also for single-image
  kinds (Edited/Restored).

### 3.3 Face swap 👨🏻

- **Output pane**: TWO source fields at the bottom — **base image**
  (Picture 1, the image being edited, previewed full-canvas) and **face
  image** (Picture 2, the face to copy, previewed as a small reference
  overlay). Each field accepts a pasted URL (✓ validates) or an upload
  (🖼️ base / 👨🏻 face) plus 🕘 recent base+face pairs and base-only
  generated images; 🔗 fills the **base** with the last generated image. The
  result is shown as an **`Original | Face swapped` toggle** centered at the
  top of the pane (one image at a time, result side by default — the panes
  never use the draggable slider). While the sources are previewed, a discreet
  two-line badge above the bottom-right buttons shows the loaded sizes:
  `Base W × H` and `Face W × H` (each line appears once its image loads;
  no MP).
- **Toolbar**: ⚙️ + ↺ (no model dropdown; the head-swap LoRA is resolved
  against the server at runtime).
- **Prompt** (optional): extra instructions appended after the workflow's
  built-in head-swap prompt (empty = built-in only).
- **Params**: a single **👣 chip** over the prompt textarea (same design as
  Edit). Its popover holds, in order, the `🎚️ CFG` stepper (0–8, step 0.1;
  0 = no guidance), the `👣 Steps` stepper (1–15, default 6), the **🎨
  Color match** stepper (0–1, step 0.01, default 0; 0 = off; hold to
  accelerate 0.01 → 0.05 → 0.1) and the
  `🌱 Seed` stepper + `🎲` as the **last row**. The chip always shows the
  strength, including 0: `🎚️ 1.0 👣 6 🎨 0 🎲` by default, or
  `🎚️ 1.0 👣 6 🎨 0.5 🎲` after raising it (no `·` separators; the dice is
  always last).
- **Extracted face**: while a swap runs, the workflow's extracted-face
  output is shown early as a small overlay box so the extraction can be
  verified before the result lands.

### 3.4 Upscale 🔍

- **Output pane**: 📁 + URL field + 🔗 + 🕘 (bottom-right, 📁 left of 🔗,
  🕘 left of 📁) over an **`Original | Upscaled` toggle** centered at the top
  of the pane (one image at a time, result side by default). While the source preview is
  shown, the same discreet `W × H` badge appears above the buttons.
- **Toolbar**: ↺ only (no model, no ⚙️).
- **Params**: the `🌱 Seed` stepper + `🎲` directly in the params pane —
  Upscale has NO prompt textarea, so it does not use the chip design and
  keeps its control as before. (Resolution/blend/color stay as
  workflow defaults — see BACKEND.md.)
- **Special layouts** (`tabs.js` `relayoutPrompt`):
  - **Portrait**: the bottom bar is hidden; the params pane is a row with
    the seed taking most of the width and the 🔍 button the rest; the
    result URL row wraps below full-width.
  - **Landscape**: 🔍 sits at the bottom-right of the params pane, just
    above the result URL row.

### 3.5 Video 🎬

- **Output pane**: 📁 + URL field + 🔗 + 🕘 (bottom-right, 📁 left of 🔗,
  🕘 left of 📁) over a **custom video player** (`static/js/player.js`, replaces the native
  controls): autoplay muted loop; bottom-centered **three identical
  circular buttons** (same size + style, hover accent — the icons are
  inline SVG, so no emoji/font-glyph differences across platforms):
  play/pause (icon **follows the playback state** — pause while playing,
  play while paused, synced via `play`/`pause`/`ended`, so a
  browser-blocked autoplay shows play from the start), stop (pauses and
  resets the video to the beginning) and more options (⋮ — opens the
  per-player options menu: a **Speed entry** (label + current value +
  `›` caret) and a **Loop checkbox** (ON by default; unchecked
  the video stops at the end — the ▶/⏸ icon re-syncs via `ended`). The
  Speed entry is styled like a native menu row and sits ABOVE the Loop
  checkbox. On DESKTOP LANDSCAPE, hovering it opens a submenu
  to the RIGHT of the menu — like native submenus — with NATIVE radio
  buttons for the standard player speeds (`2× 1.75× 1.5× 1.25× 1× 0.75×
  0.5× 0.25×`, largest first, significant decimals; `1×` checked by
  default; selecting applies `v.playbackRate` and updates the row's value).
  The submenu is aligned so the **1× entry sits at the same height as the
  Speed row** (the fixed reference even when another speed is selected),
  TOUCHING the menu's right edge (no gap), and falls back to the LEFT when
  it would overflow the window. Row + submenu form one hover zone: leaving
  either starts a 150ms grace timer (like the gallery prompt panel) so
  crossing the seam between them never closes the submenu; entering either
  cancels it. Leaving the WHOLE set (main menu + submenu) closes BOTH
  (the submenu is a DOM descendant, so crossing from menu to submenu never
  fires it — only leaving everything does, same grace timer). On PORTRAIT / narrow screens (<1024px) there is no room
  beside the menu, so the Speed click switches to **drill-down mode**: the
  submenu REPLACES the main menu and the whole panel is CENTERED on screen
  (`position: fixed`, `max-height` + scroll so every option is reachable
  on short screens; the `← Speed` back header returns to the main menu);
  choosing a speed (or ←) closes the submenu and
  the main menu reappears. The menu is styled like the
  prompt chips popover and is a CHILD of the player wrap, so it stays
  visible inside the fullscreen video gallery; it opens upward from the
  controls and closes on outside click / Escape (Escape closes ONLY the
  menu first — the gallery overlay closes on the NEXT Escape) with
  PROGRESSIVE dismiss, like native menus: an open speed submenu is the
  TOP level, so an outside click/Escape closes ONLY it (the main menu
  stays); the next outside click/Escape closes the main menu. With a menu
  open, clicking on the video itself (outside the menus) dismisses the
  top level WITHOUT toggling play/pause — the click is treated as
  dismissing the menu, not as a video interaction.
  Session-only per player: every new player starts with loop ON and 1×
  (navigating the gallery rebuilds the player, resetting the options); a
  thin accent progress line at the very bottom edge
  (**2px**, rAF-driven, always visible) that is also a **scrubber**:
  hover (or touch on mobile) doubles the line height (2→**4px**) and
  reveals a circular accent
  thumb + a shaded tooltip with the position in tenths of a second
  (seconds, e.g. `3.4s`); dragging (or tapping) the bar **seeks the video,
  playing or
  paused** — the hit area is 12px tall, flush with the pane's bottom
  overlay buttons so they stay fully clickable; the drag uses pointer
  events + capture with `touch-action: none` (no page scroll); a
  **fullscreen overlay button ⛶ top-right** (same style as the
  compare sliders' button — `.output-overlay-btn.top-right`, SVG icon)
  that toggles real browser fullscreen and shows the exit icon in the
  same spot while in
  fullscreen; **single click anywhere on the video toggles play/pause,
  double click toggles fullscreen** (controls excluded); **auto-hide of the
  controls**: while the video plays and the pointer stays still / no scroll
  for 1s, the control cluster and the fullscreen button fade out (opacity +
  visibility, ~0.35s) so they don't clutter the frame — the **progress bar
  stays always visible**. Any pointer movement / tap on the video / scroll
  wakes them (works the same in browser fullscreen and normal view); they
  never auto-hide while paused, entering fullscreen always shows them, and
  hovering the controls themselves cancels the hide. **leaving the
  Video tab pauses a playing video** (`pauseActiveVideo()`, called from
  `switchTab`) so it doesn't keep consuming resources in the background.
  The player is created with `noFullscreenBtn=true` in the pane (the
  pane's own top-right ⛶ opens the VIDEO GALLERY) AND in the gallery
  overlay's video mode (the overlay is already fullscreen and the
  gallery's ✕ occupies the same top-right corner) — the ⛶ button only
  exists where there is no competing button.
  **Empty state (no videos generated yet)**: the pane shows the SAME
  player controls but DISABLED — `createEmptyVideoPlayer()`
  (`static/js/player.js`) builds a `.video-player.video-empty-player`
  with the progress bar + the bottom-centered play/stop/more cluster, all
  styled `.disabled` (dimmed, `cursor: not-allowed`, no hover accent) via
  `aria-disabled` + a `.disabled` class (NOT the native `disabled`
  attribute — that would swallow clicks, and every click on a control or
  the bar must toast "No videos yet"). The controls
  sit at the SAME bottom position as the real player's (shared
  `.video-controls`); the backdrop is blank — no hint text. Injected by
  `ensureEmptyVideoPlayer(pane)` on init (`main.js`), after
  `clearPane` (↺ resets, 🗑️ gallery clear) and after `clearSourcePreview`
  — and it never covers a real result/source preview (`ensureEmptyVideoPlayer`
  bails when one is present; `paneHasContent` ignores the empty player so
  persisted videos still restore).
- **Toolbar**: Model dropdown (Wan 2.1 default, Wan 2.2) + ⚙️ + ↺.
- **Params (Wan 2.1)**: the prompt field splits into **1/2/3/4 fragment
  textareas** according to the selected duration (5/10/15/20 s → 1/2/3/4).
  Two chips over the prompt:
  - **🎞️** shows `frames·duration` (e.g. `81·10s`). Its popover contains
    `⏳ Duration` (5/10/15/20 s), `🎞️ Frames / fragment` (81–161, 4n+1),
    `🔀 Crossfade` (1–16 frames, default 6), an optional `🧬` identity
    blend with its `0..1` weight (default 0.5) and `🌑` through black.
    The two checks and the weight share one icon-only row with native
    tooltips; the weight is disabled while the blend is off. The 🎞️ chip
    appends `🧬` and/or `🌑` when those options are selected.
  - **👣 Steps & seed**: `👣 Steps` 4–10 default 4 and `🌱 Seed` + `🎲`.
- **Params (Wan 2.2)**: one prompt textarea; **🎞️ Frames** (81–161, 4n+1)
  and **👣 Steps & seed** as before.
- **Negative prompt**: in the advanced modal (not the params pane); for Wan
  2.1 it is an **extra** negative concatenated with the built-in Wan negative.

## 4. Behaviors

### 4.1 Resolution calculation (Generate)

W/H derived from MP × AR × vae scale, live on change:

```
total_pixels = megapixels × 1_000_000
raw_w = √(total_pixels × w_ratio / h_ratio)
raw_h = raw_w × h_ratio / w_ratio
width  = max(vae_scale, round(raw_w / vae_scale) × vae_scale)
height = max(vae_scale, round(raw_h / vae_scale) × vae_scale)
```

- `vae_scale` per family: 16 for Krea 2, FLUX.2 and Z-Image Turbo.
- Changing family sets steps automatically and recalculates W/H
  (`onModelFamilyChange` in `generate.js`). The init calls it so the default
  Krea 2 loads with steps 8 and VAE scale 16.

### 4.2 Seed + 🎲 (all tabs)

- `🎲` checked (default) → seed input disabled. On submit, a random seed is
  **generated client-side** (`randomSeedValue()` in `seed.js`) in the target
  node's full range (`RandomNoise`/`KSampler*` = uint64, `EasySeed` = `2^50`,
  `SeedVR2` = uint32) and **shown in the field**; that exact value is sent as
  a decimal string (not -1).
- Typing a value unchecks `🎲` and enables the input; the stepper ± disable
  along with the input (`:has(input:disabled)`).
- Seeds are text fields backed by `BigInt` (not `type="number"`), so uint64
  values above `2^53−1` stay exact. The native spinner is recreated: −/+
  buttons, ArrowUp/ArrowDown, PageUp/PageDown and the mouse wheel (when
  focused). Invalid/out-of-range values are rejected on submit with a toast;
  manual seeds are `0…max` (`-1` is only the API/CLI random sentinel).
- The backend returns the resolved seed as a **string** in every `/api/*`
  response, and the field is updated with it — the UI can never show a
  different seed than the one injected into the workflow.

### 4.3 Steppers

± component with centered input. Steps/Seed step 1; MP step 0.1; Frames
step 4 with 4n+1 snap and 81–161 clamp.

### 4.4 Comparison presentation (panes vs gallery)

**The normal view (panes) ALWAYS uses a toggle.** Edit, Upscale and Face swap
reuse the two stacked `<img>` layers of `.compare-slider` but show **one
image at a time** (`.extend-toggle-mode` hides the divider/handle/labels and
disables the drag): an `Original | <Result>` pill pair centered at the **top
center of the image** — `alignPaneCompareToggle()` (`pane-compare.js`) offsets
it to the image's top edge instead of the pane's, since `object-fit: contain
leaves letterbox bars. Labels follow the operation (Edited / Restored /
Extended / Cropped / Adjusted / Upscaled / Face swapped), the result side is
shown by default, and the toggle re-aligns per side because the two images
can differ in aspect ratio (Crop/Extend). Hide/reset paths: `setGenerating`
(`.output-pane.generating` hides it), `clearPane` (`api.js`) and
`previewSourceImage` (`source.js`).

**The fullscreen gallery keeps its own presentation**: the draggable overlay
slider (`#gallerySlider`) for every kind that PRESERVES the source canvas —
edit, restore, face swap, upscale (uniform 2× scale) **and adjust** (same
dimensions, pixel-aligned) — and the same toggle only for the kinds that
change the canvas: **extend** (new canvas + padding offset) and **crop**
(different dimensions/aspect). Two stacked
`<img>` with `clip-path` via `--p`, draggable divider, labels
Original/<Result> — ported from the reference compare_images. The slider
**fills the overlay** and the images use `object-fit: contain` (like the
Generate result) so both sides are fully visible without cropping; the
divider/handle follow `--p`. **The BEFORE image goes through the same
same-origin `/media` proxy as the results** (`beforeProxyUrl()` in
`source.js` resolves any source — external URL, `/media/..`, `{base}/view?..`,
bare temp filename — to a `/media` URL; the raw ComfyUI host is never fed
to an `<img>`, which is what left the original black on devices that cannot
reach that hostname). **Drag is delegated** (`setupCompareSlider` in
`main.js`) and only applies to the gallery slider now (a pane slider is
always in toggle mode, where the drag handlers bail out). The AFTER label
follows the mode (Edited/Restored/…) — not hardcoded.

### 4.5 Source image URL field (Edit/Upscale/Video)

Overlay at the bottom-left of the output pane; `🔗` at bottom-right fills it
with `lastGeneratedUrl`. Collapsible: **10% width when idle, expands to 50%
on focus or with content** (and shows a **✓ confirm button**); **on mobile
(<768px) it is collapsed by default** — the idle overlay is a minimal 10%
sliver and only expands while focused (the expand-on-content rule is
overridden, so a saved value never keeps it expanded on phones; it snaps
back to 10% when focus leaves). Clicking the field when it already has
text **selects all of it** (`selectAllOnFocus`) so it can be deleted or
pasted over easily (first click selects all; later clicks allow normal
cursor placement); while a generation runs it fades (opacity .25,
`pointer-events:none`) via `setGenerating()`. **On mobile the field is
kept above the keyboard**: when it is focused, `keepSourceFieldVisible`
(`source.js`) calls `scrollIntoView` and re-rolls it on every
`visualViewport` resize/scroll (the layout viewport does not shrink for
the keyboard — only the visual one does, so the field at the bottom of
output pane would otherwise be covered). Only on <768px and only for the
focused field. The value feeds the tool's `image` input
(filename-vs-URL auto-detection, docs/BACKEND.md §6); empty on generate →
warning toast. The **last loaded/used source per tool** is also persisted
(`lastSources` in the config key, kept separate from the 🕘 history, which
also contains generated results) and restored into the input on startup.
If the input is empty — e.g. the browser reloaded/discarded the tab during
a long generation — `getSourceUrl()` falls back to that saved value and
refills the field, so another seed can be run without pressing 🔗 again.
Typed URLs are remembered on `change`; 🔗/🕘/✓/upload and submit update the
saved value immediately.

**✓ Confirm** (`confirmSourceUrl` in `source.js`): validates the field value
server-side via `POST /api/check-image` (the browser cannot read
cross-origin headers — CORS is why this cannot be done client-side) and, if
it is really an image, shows it as a **preview filling the output pane**
(`source-preview`, full opacity — the loaded image keeps its real colors;
no frame) and **collapses the field back to 10%** (`.collapsed`;
re-focusing the input expands it again). **Pressing Enter inside the field
does the same as clicking ✓** (same `confirmSourceUrl`, with the same
in-flight guard: a second Enter while the check runs is ignored). On
failure it toasts the error
(HTTP status, content-type mismatch, unreachable URL…). The preview is
**also shown by 🔗** (`usePreviousSource` — which **flashes the field open
~1.5s then auto-collapses**, unless the user is editing the value) and by
**📁 upload** — any confirmed source becomes visible in the pane before
generating.

**Video tab specifics**: the preview **replaces the video component** — the
empty (disabled) player and any previous generated video are removed while
the source image fills the pane. When generation starts the image **recedes
behind the loading overlay** (`.output-pane.busy .source-preview` drops to
`opacity: .15`; the `.gen-spinner` overlay, z-index 10, sits above it) and is **removed when
the generation finishes** (`showResult`) to show the generated video. The
empty player itself is **removed from the DOM** (not just hidden) when
the result lands, so it cannot be resurrected by `stopProgressPolling` and
push the `<video>` aside; `clearSourcePreview` re-creates it when the source
preview is cleared. In the other tabs the preview behaves as before.

**🕘 Recent sources**: each source pane (Edit/Upscale/Video and Face swap)
has a clock button in the bottom-right cluster (left of the upload button —
📁, or 🖼️ in Face swap; Face swap adds a fourth slot). It opens a thumbnail popover with the last 8 **source
candidates** for that tool — uploads, confirmed URLs, chained generations
and every newly generated image result — so a previous run can be retried
after its result replaced the preview, and the fresh result is available
without pressing 🔗 first. Edit/Upscale/Video restore one image; Face swap
stores base+face **pairs** plus **base-only** entries for generated images
(restoring one sets only the base, keeping the current face). Selecting an
entry refills the field(s), reloads the preview and flashes the field like
🔗. History is captured on a successful preview load, on submit (the exact
value used) and automatically in every tool's finalize for generated image
results (`rememberGeneratedImage`), deduplicated by value and persisted in
localStorage (`sourceHistory` inside the main config key). The current
value is highlighted. Hovering a thumbnail (or focusing it with the keyboard;
touch devices, which cannot hover, keep the plain grid) fades in a larger,
uncropped copy centred ON that thumbnail: the card is fixed to the viewport in
`<body>` (the grid's `overflow-y` would clip it), sized to the image's own
aspect ratio, and scaled from the thumbnail's *rendered* `cover` crop so the
whole image really is ~1.25x bigger (sizing the box from the cell instead made
wide sources look the same size). It stays inside the popover when it fits —
a wide source may extend past it — and clamps to the viewport otherwise.
`pointer-events: none` keeps the hover on the item underneath, and it hides on
leave/blur/scroll/resize. A file the cleanup task confirms as deleted is
removed from the grid (and from the galleries/panes) as soon as the event
arrives; deleting an entry from a gallery (the fullscreen 🗑️) forgets the
same file in every 🕘 list too, so the grid never offers an image the user
removed. A thumbnail that fails to load WITHOUT such an event stays as a
dimmed slot and shows no popout. The popover closes on click-outside /
Esc / resize / tab switch, or when the prompt modal opens (`source.js`).

Filename-vs-URL follows the backend convention (`normalize_source`,
docs/BACKEND.md §6): external URL → checked directly; anything else → treated as
a ComfyUI temp filename, checked against `{media_base}/view?type=temp`
(the same `source="temp"` decision `configure_image_node` makes).

### 4.6 🎨 settings menu (hamburger ☰)

- **Appearance**: `🌓 Toggle light / dark theme` — CSS custom properties
  swapped manually (no `prefers-color-scheme`), **persisted** to
  localStorage (`currentTheme` / `applyTheme` in `settings.js`).
- **ComfyUI Connection**: `🔌 Server URL` · `🖼️ Media base URL` — global
  settings, `GET/POST /api/settings`, persisted to `~/.gradio-comfy-tools.json`.
- **Prompt Refiner**: `🪄 Refiner URL` · `🤖 Model` (select populated from
  `GET /api/refiner-models`; "Auto (router default)" = first model that is
  not flagged as too heavy — see §2 🪄) · `💬 System prompt` (textarea,
  persisted on change). All persisted via `/api/settings`.
- **Reset everything** (🗑️, bottom of the menu): wipes ALL user data the
  app saved in this browser — settings, prompts, parameter values, history
  and galleries — after a confirmation dialog written in plain language
  (no internal jargon), then reloads the page so the UI starts clean.
  `resetAllUserData()` in `storage.js` (removes the localStorage key,
  resets the in-memory registries and reloads).

### 4.7 Advanced modal (⚙️)

Reachable from Generate, Edit and Video (toolbar ⚙️); Upscale has no gear.

| Tab | Fields |
|---|---|
| Generate | **`Model`** (the family's checkpoints, dropdown fed by `/api/diffusion-models?family=...`) · **`Text encoder`** (MOSS Image only: Qwen 3.5 9B / Qwen 3.5 4B, from the same family payload; the 4B encoder is the default) · LoRA editor (MOSS: **Step-distillation LoRA** single select, DMD2 by default, + regular LoRA editor) · `Increase randomness` (checkbox, rendered for every family in `VARIABILITY_FAMILIES`: Z-Image Turbo, Krea 2, FLUX.2, Qwen Image 2.1 and MOSS) · `initial conditioning` (text input rendered as its own lowercase placeholder, below the checkbox and enabled/dimmed only while it is checked) |
| Edit | **`Model`** (same family-scoped list as Generate) · LoRA editor |
| Upscale | *(none)* |
| Video (wan21) | `Diffusion model` (dropdown) · LoRA editor · `Negative prompt (extra)` (bottom) |
| Video (wan22) | `Diffusion model HIGH/LOW` (2 dropdowns) · LoRA editor HIGH/LOW (2) · `Negative prompt` (bottom, single) |

- **LoRA editor** (`modal.js`): inline rows of (LoRA name dropdown +
  strength stepper ±0.01 with hold-to-accelerate (any real value, default
  1.0, up to 4) + "＋ Add LoRA". The
  JSON is derived on save (`advancedValues.lora` / `loraSets[path]`).
  In **portrait (<1024px)** the row narrows the dropdown (`max-width: 60%`,
  name truncates visually, full value kept) and locks the stepper + remove
  to their own widths — the native `<select>` won't shrink below its
  content width and the modal-wide `input[type=text] { width: 100% }`
  would otherwise expand the strength field, overlapping the −/+ buttons.
  Dropdowns list ONLY the LoRAs **whose directory matches the model
  context** (`zit/`, `flux2/`, `krea2/`, `qwen21/`, `moss/`, `wan21/`, `wan22/` via
  `loraDirForContext()`) — a STRICT filter, not a priority sort: LoRAs
  trained for another model family are excluded entirely (injecting them
  would silently produce garbage). All
  matching is **separator-agnostic**: ComfyUI Windows returns paths with
  backslashes that the JSON body serializes as `\\` (escaped), Linux with
  forward slashes. A tiny `PurePosixPath` shim (`modal.js`) normalizes
  any run of `/` and `\` to `/` (via `purePath`), so the directory
  matching works identically on both OSes. The label shows
  the name **without** any dir prefix (all listed are in the same dir),
  and the value keeps the full path
  exactly as returned. A saved LoRA whose name no longer matches any
  available file shows a "— not available —" placeholder instead of
  silently becoming a different LoRA. By default **no LoRA is loaded**:
  empty/blank rows are dropped both when parsing saved configs and when
  saving (`parseLoraJson` / `loraSetsToJson`), and "＋ Add LoRA" only adds
  a row when the server actually has LoRAs.
  For **MOSS Image** the Generate modal splits this editor in two: the
  **Step-distillation LoRA** is a single select (no Add/Remove; a `— none —`
  option clears it) listing only the LoRAs whose basename contains `dmd`,
  `steps` or `distill`, with **DMD2 pre-selected on first open** (a saved empty
  choice is respected); the regular editor lists the rest of `moss/`. Both
  are merged (step first) into the same `advancedValues.lora` array, so the
  workflow's existing Power Lora Loader loads them exactly like before.
- **Model-scoped LoRA config**: changing the Generate or Edit toolbar
  **`Model`** (family) immediately drops the previous model's LoRA rows
  (`clearToolLoras` in `state.js`); the other advanced values (variability,
  negative prompt, checkpoint, ...) stay. The request builders
  (`generate.js` / `edit.js`) also filter the saved `lora_config` to the
  active model's directory (`loraConfigForDir`), and opening the modal prunes
  incompatible rows (`pruneModelScopedLoras`), so a config persisted by an
  older session can never show up as empty "— not available —" placeholders
  or reach the API with the wrong model. A row whose directory DOES match but
  whose file disappeared still shows the placeholder (intentional).
- **Model dropdowns**: the generic list (Video, and the legacy Edit select) is
  the raw `/models/diffusion_models` (via `GET /api/diffusion-models`) with a
  "— default —" empty option. The **Generate/Edit `Model`** field is different:
  it lists only the active family's INSTALLED checkpoints
  (`?family=<family>`), has no empty option, and pre-selects the family
  default (see §3.1).
- **wan22 dual path**: the modal is **wider** (`modal-wide`, 760px) and the
  HIGH/LOW paths are **vertical sections** — each a titled box (`.lora-section`
  + `.lora-section-title`) holding its own `Diffusion model` dropdown and
  `LoRA config` editor, stacked top-to-bottom with the section header as the
  separator (inner labels do NOT repeat HIGH/LOW). The negative prompt spans
  the full width at the bottom.
- **Per-version config store**: `advancedValues.video = { wan21: {...},
  wan22: {...} }` — switching versions preserves each one's own
  diffusion/LoRAs/negative (LoRAs are not cross-compatible).
- Footer `Cancel` + `Apply`; Esc/✕ closes without saving.

### 4.8 Toast

`showToast()` (api.js) — floating bottom notifications.

### 4.9 Result row + live progress + timing

Shown in the row below the prompt (params pane in landscape, bottom bar in
portrait): **`#resultUrl`** and **`#resultTime`**.

**Once a result lands**, the row shows the **generation URL** (click it to
copy — no button needed, `copyResultHint` in gallery.js) **plus the ⏱
duration** (1-decimal, persisted with the gallery entry — survives refresh /
gallery navigation). A confirmation box floats above the row showing the
copied URL after a click.

The row **reflects the image/video currently shown in the pane** — also
when navigating with the pane ‹ › arrows or switching tabs: every render
path (finalize of a generation, `paneNav`/`renderPane`, `restoreTabResult`,
reset/trash) calls `syncResultUrl(tab, entry)` (gallery.js), which paints
the entry's URL + duration and keeps the entry's URL in `currentResultUrl`.
It only paints when the tab is the ACTIVE one. **While a generation runs
the row belongs to the live progress**, so `switchTab` keeps its text/time
instead of clearing it, and `restoreTabResult` skips `syncResultUrl` for
the incoming tab — otherwise switching tools replaced the running node
message with that tab's previous result URL until the next update arrived.
`copyText` (api.js) is robust on plain-http LAN: it tries
`navigator.clipboard` first, and when it is missing or rejects (non-secure
context) falls back to a textarea + `execCommand('copy')` (focused +
selected, so it works on all engines), and shows the confirmation box via
the `onUrlCopied` hook (previously a missing API threw silently and the
user pasted a STALE clipboard URL).

The ↺ resets edit/restore/extend parameters and clears the pane (and the row), but
**never touch the galleries** — emptying those is exclusively the 🗑️ trash
button (the old clearPane registry-drop was removed).

**While a generation runs**, the same row shows **live progress** instead of
a URL (`startProgressPolling` in `api.js`): the backend PUSHES every job
update over the **`/ws/progress` WebSocket** (opened on job start) and the
page paints the current stage — `⏳ Queued…` (written immediately on job
start), then `<tool emoji> <node_title> <value>/<max>` (e.g.
`🖍️ SamplerCustomAdvanced 4/8`) as ComfyUI moves node to node. The emoji
is the nav icon of the tool that
STARTED the job (`TAB_EMOJI[liveJobTab]`): 🖼️ Generate, 🖍️ Edit, 👨🏻 Face
swap, 🔍 Upscale, 🎬 Video. It follows the originating tool even if the user
switches tabs mid-job; the fallback is ⚙️. The classic 1s polling of
`GET /api/progress` is kept ONLY as an
automatic fallback when the WS is unavailable (`wsProgressFailed` in
api.js) — same payload shape, same painter. On success the row clears (the
duration chip stays in `#resultTime`); on error the row is cleared (the
error toast appears as before).

**⏱ Timing** (`timing.js`): `startProgressPolling` starts an **elapsed
clock** in `#resultTime` — while the job runs it shows `⏱ <n>s` with
**1-second precision** (a 250ms interval flips the second at most ~0.25s
late). When the job settles, `stopProgressPolling` stops the clock, captures
the total with **1-decimal precision** (`⏱ 12.4s`, `fmtDuration`) and stamps
it onto the gallery entry of the tool that just finished
(`_stampLastEntryDuration` in gallery.js) so it survives tab switches /
gallery navigation / a refresh (persisted with the entry). `syncResultUrl`
shows the entry's persisted duration, or the last finished job's.

**Live per-step preview** (Generate, Edit and Video): while the job runs,
the `/ws/progress` push also carries the latest latent decode
(`active.preview`, a JPEG data URL). `startProgressPolling` paints it as an
`<img class="preview-live">`
inside the output pane of the tab that started the generation, and ONLY
while that tab is active — switching tabs mid-generation keeps capturing
server-side but stops painting; coming back resumes with the latest frame.
While painted it hides (and restores on cancel) the placeholder / previous
result / source preview / compare slider / empty video player / video player so it
fills the pane and stays centered; the spinner stays on top (`.busy` z-index).
`stopProgressPolling` removes it, and `showResult`/`clearPane` drop it too so
the final result replaces the preview. The preview is ephemeral: it is
intentionally lost on cancel and never shown after the job settles.

**⏹ Cancel (by transformation)**: while a generation runs, the action
button that started it — ✨ / 🖌️ / 🩹 / 🧩 / 🔍 / 🎬 — **transforms into the ⏹
stop button** (same pattern as the 🪄 → ⏹ refine button: glyph, title and
onclick are swapped and stashed on the element, `makeStopButton` /
`restoreStopButton` in `api.js`). There is no separate stop button in the
URL row anymore (the small corner ⏹ was removed). Clicking the transformed
⏹ calls `cancelGeneration()` (`POST /api/cancel` — backend:
`POST /interrupt` to stop the running prompt + `POST /queue` `delete` for
the pending one, and marks the job done) and aborts the in-flight fetch,
so the UI settles immediately (toast `Cancelled`). While the job runs the
row shows progress + timing only; once the result lands it shows the
clickable URL + duration. The transform
survives tab switches mid-generation (`switchTab` re-asserts the lock with
`applyGenerationLock`). If the job started on another tool, its trigger
button no longer exists after `#btnCol` is rebuilt: the lock then
transforms the ACTIVE tab's primary action (`primaryActionButton()` — e.g.
🖌️ Edit, never the first secondary 🩹 Restore), and the portrait prompt
modal uses that tab's primary pill as the ⏹.

- The stop-transformed trigger is ENABLED, so the click-catcher overlay
  must not sit on top of it — `.btn-col.generating .btn-wrap:has(.btn-generate:not(:disabled))
  .btn-catcher { display: none }` (the catcher only overlays DISABLED
  buttons; a click on the ⏹ reaches it directly). In the portrait prompt
  modal, the button that matches the trigger becomes the ⏹ (🩹 restore →
  🩹; 🧩 extend → 🧩; ✨/🖌️/🎬 → ✨) and the other modal actions stay
  disabled.

### 4.10 ℹ️ Image/video information (normal view + fullscreen)

The **same panel** (`#galleryInfoPanel`, `templates/partials/info_panel.html`)
is used by the fullscreen gallery AND by the normal view. It lives at the
top level (NOT inside `#galleryOverlay`, which is `display:none` when
closed) and is positioned `fixed` over the app, so it can be opened without
entering the gallery. **Fullscreen caveat**: the Fullscreen API renders only
the fullscreen element and its descendants, so before showing the panel
`_mountInfoPanel()` re-parents it into `document.fullscreenElement` when the
gallery is fullscreen (a body-level panel was invisible there — the Android/
mobile case, where `requestFullscreen()` from a tap succeeds) and back on
`<body>` otherwise.

- **Normal view**: each output pane has a **ℹ️ button at its top-left**
  (`.output-overlay-btn.top-left.pane-info-btn`, hidden while a generation
  runs). It shows the rows of the result **currently shown in the pane**
  (`paneCurrentEntry(tab)`: resolution, steps, sampler, scheduler, model,
  LoRAs/weights from `GET /api/image-info`, plus the entry's Prompt and
  Original prompt). The panel is **centered on the IMAGE** (the output pane
  is passed as `anchorEl`; `_positionInfoPanel()` sets the box's
  `--info-cx/--info-cy` and clamps its width/height to the pane), not on the
  viewport, and re-centers on resize/orientation change. The backdrop still
  covers the whole screen for the click-anywhere dismiss. The **`i` key**
  toggles the same panel; `i` again, `Escape` or a **click outside the box**
  closes it (the panel opts into pointer events in this mode, so the
  dismissing click never activates the control underneath). The resolution
  fallback comes from the pane's own `<img>`/`<video>` element (videos use
  `skip_media=1`). It closes on tab switch and when a pane is cleared.
- **Fullscreen gallery**: unchanged — ℹ️ top-left button or `i`, backdrop
  click / Escape closes; the panel stays click-transparent there, and the
  overlay's own click-anywhere handler dismisses it.
- Keys are never stolen while typing, and the panel is part of
  `KEY_BLOCKED_OVERLAYS` (`main.js`) so ←/→/Delete do not act behind it.
- **Compact layout for workflows without a sampler** (`upscale`, `crop`,
  `adjust` — matched on the comparison's `kind` or the generated entry's
  `badge`, see `COMPACT_INFO_KINDS`/`_infoIsCompact()` in `gallery.js`): those
  rows would all be `—` and the stored prompt belongs to the SOURCE image, so
  the panel lists only `Resolution` and `Model` (the latter when the workflow
  loads a model). No `Steps`/`Sampler`/`Scheduler`/`LoRAs`, no prompt rows.
  The workflow's fixed constants (`resolution`, `max_resolution`,
  `blend_factor`, `color_correction`) are config, not per-result data, so they
  are not listed either. Every other tool keeps the full layout.
- **`Source` resolution** (upscale, crop, extend — `SOURCE_INFO_KINDS` /
  `_infoShowsSource()`): the natural size of the comparison's BEFORE side,
  read from the already-loaded `<img>` (pane `.compare-slider img.side.before`
  or `#galleryBefore`) — no backend call. Placed right after `Resolution` in
  both layouts and rendered **only when it differs** from the result, so
  Edit/Restore/Adjust/Face swap never show it. A missing/unloadable source
  renders no row; if it is still loading the row appears when it lands.

## 5. How the code is organized

- **`templates/index.html`**: shell + Jinja2 includes + script/css links.
  All assets load with a `?v=<hash>` cache-buster derived from the static
  files' mtimes (`server.py` `ASSET_VERSION`), so a reload ALWAYS fetches
  the current JS/CSS — a stale browser tab can never keep running old code
  after a deploy.
- **`templates/partials/`**: nav, settings_menu, tab_generate, tab_edit,
  tab_face_swap, tab_upscale, tab_video, bottom_bar, modal, gallery_overlay,
  toast, tooltip.
- **`static/css/`**: base, layout, components, responsive (split by role).
- **`static/js/`** (plain scripts, shared global scope, load order matters):
  state, media-events, storage, timing, api, seed, **pane-compare**,
  **gallery-grid**, player, refine, source, tabs, generate, edit,
  crop-geometry, crop, adjust-utils, adjust, upscale, face_swap, video,
  gallery, restore, settings, modal, main.
  `pane-compare.js` owns the pane comparison presentation (always the
  `Original | <Result>` toggle, top-center); `gallery-grid.js` is the pure
  geometry of the gallery's thumbnail sheet (unit-tested with node); the
  fullscreen gallery keeps its own per-kind presentation in `gallery.js`.
- **`static/js/storage.js`**: persists user config in localStorage
  (`comfyTools.userConfig`): per-tab params, advancedValues, toolbar
  selections, per-tab prompts, last loaded source per source tool, theme AND
  the galleries (`generated` / `videos` / `comparisons`). Saved on field
  change / modal save / theme toggle / toolbar change / gallery mutation;
  restored on load.

## 6. Backend endpoints used by the UI

| Endpoint | Purpose |
|---|---|
| `GET /` | renders the UI |
| `GET /health` | server + ComfyUI health (version, base URL) |
| `GET /api/settings` | global settings (server/media URL, api key presence) |
| `GET /api/progress` | live progress of the most recent job. While it runs: `{active: {stage, node, node_title, value, max, preview?, face_preview?}}` — `preview` is the latest per-step latent decode (`data:image/jpeg;base64,…`), `face_preview` is the Face swap's extracted-face `/media` path (available from the moment its preview node executed, BEFORE the sampled result). When it settled: `{active: null}` — or `{active: null, error}` when the job ended in a **ComfyUI execution error** (e.g. CUDA OOM): terminal, the UI must stop waiting. |
| `GET /api/last-result` | result of the last COMPLETED job (`{url, face_preview?}` — `face_preview` is the Face swap extracted-face URL, recorded with the result by the handler AND the WS-listener recovery record; recovery when the frontend's in-flight fetch was aborted — background tab) |
| `POST /api/cancel` | cancel the most recent job (interrupt running + delete pending) |
| `POST /api/settings` | persist settings |
| `GET /api/loras` | LoRA names from ComfyUI (`/models/loras`) |
| `GET /api/diffusion-models` | diffusion model names (`/models/diffusion_models`). With `?family=<family>`: only that family's DECLARED checkpoints that ComfyUI actually has, as `{models, default, missing}` (exact filename membership, no pattern matching) |
| `POST /api/generate` / `edit` / `upscale` / `video` | run the tools. Failures: **400** = terminal (bad request, or a ComfyUI execution error such as OOM — the job is dead, the `detail` carries the ComfyUI message); **408** = the backend's own wait timed out but ComfyUI may still be running (the WS listener records the result if it completes — the frontend keeps recovering). `POST /api/face-swap` additionally returns `face_preview` (same shape as the result) when the workflow produced its extracted-face output. |
| `POST /api/refine-prompt` | 🪄 refine a prompt via the llama-server refiner (OpenAI-compatible; `stream:true` → SSE of deltas, `system_prompt` override) |
| `GET /api/refiner-models` | model ids served by the llama.cpp router (`{models: [id…], default: id}` — `default` is what auto picks; `{models: [], default: ""}` when the refiner is not configured) |
| `POST /api/upload` | upload image → ComfyUI temp filename |
| `POST /api/check-image` | validate a source value (URL or temp filename) is an image; returns `{ok, content_type\|error}` |
| `GET /api/media-exists` | lightweight probe that a file still exists on ComfyUI: HEAD first (~20 ms), `GET` + `Range: 0-0` only when HEAD is rejected or answers something other than 200/404. A HEAD **404/410 is final** (`exists:false`); transport, 401/403 or 5xx return `{exists:true, unknown:true}` so the UI **keeps** the entry. On demand only (restore/open), never a poll |
| `POST /api/media-deleted` | optional ComfyUI cleanup hook: `{filenames: [...]}` (or `{deleted: [...]}`) of files just removed, sent as **`application/json`** (422 otherwise). 400 malformed, 401 bad `X-Media-Token`, 413 >500 names. Fans out over `/ws/events` |
| `WS /ws/events` | pushes `{deleted: [...]}` to every open browser (gallery counters, pane nav and 🕘 grid update via `dropMedia`) |
| `GET /media/{filename}` | same-origin **streaming** proxy of results (honors the `Range` header — the `<video>` element can seek/buffer progressively; returns 206 for partials). An upstream **404/410** becomes a **404** here and is broadcast on `/ws/events`; other upstream failures stay 502 |

## 7. Session state

- Per-tab params persist across tab switches (DOM kept); now also persisted
  to localStorage across reloads.
- `lastGeneratedUrl` persists for chaining (🔗).
- `advancedValues` (per-tab advanced config) persists across modal opens and
  reloads (localStorage).
- **Pane restoration after reload** (`restore.js`): each tab's LAST result is
  restored into its pane lazily (only the active tab + the Video tab on
  load; the others when they become active, and only if the pane is still
  empty — a live session wins). Restores the entry the pane was navigating
  (`paneCurrentEntry`) and keeps the URL row in sync.
- **Lost-job recovery** (`api.js` `registerRecoverHandler` /
  `tryRecoverResult`): if the in-flight fetch is aborted (background tab /
  suspension) the backend keeps running; on refocus the app polls
  `GET /api/last-result` and finishes the job, painting the result into the
  pane as if the fetch had completed. Recovery is ONLY for transport loss
  and the recoverable 408 — a **real failure is terminal**: a ComfyUI
  execution error (OOM, node error) fails the backend request fast (400
  with the ComfyUI message — `wait_for_output` detects the error status in
  history instead of polling to the timeout), and the progress payload
  carries `{error}` so `applyProgress` releases the generating UI the
  moment the error is known — even if the fetch already died — instead of
  leaving the app "generating" until the 60s recovery safety net.
  A job that finishes while the page is reloaded/discarded is recovered on
  the next load too (if it ended between reloads, `adoptRunningJob` asks
  `/api/last-result` directly). The sessionStorage job marker carries the
  prompt plus the source/mode pair (and the Face swap base/face); the
  recovered finalize therefore registers the result in the SAME galleries
  and extra entries as the normal per-tool finalizer, and repaints the
  compare slider instead of a plain result image.

### 7.1 Galleries (`gallery.js`)

Three session-scoped galleries, **persisted to localStorage** (`storage.js`
saves them under `comfyTools.userConfig.galleries`). Dead files are dropped,
never shown; the exception is videos, which are only dropped when a deletion
is confirmed by an event (§7.2). Validation is always ON DEMAND, never
periodic: once on load, again when a gallery is opened (force), and per
entry when a pane or the 🕘 grid is about to paint. Live deletions arrive as
push events, so nothing is hidden by age and nothing polls:

- **`window.galleryGenerated`** — the Generate lightbox history. Every
  generation joins it via `addGeneratedEntry`. Transformations:
  - **Edit ✏️ / Restore 🩹 / Extend 🧩** `appendTransformedEntry` — APPEND a
    new entry (the original image stays): the transformation's own text is
    the entry's `prompt`; if the source was a gallery image, its prompt is
    kept as `originalPrompt`. **Clicking the "Edited"/"Restored"/"Extended"
    badge hides it and shows a single box (`#galleryBadgeBox`) with ONLY
    the ORIGINAL generation prompt** (no label, no transformation text;
    nothing appears when the entry has no original prompt). The box always
    carries the TRUE original generation prompt: for a CHAINED edit/restore
    (the source is itself a transformation) the source entry's
    `originalPrompt` is inherited, never the intermediate transformation
    text (that lives in the ℹ️ panel). Restore may have no transformation
    prompt — the ℹ️ panel shows "—" for Prompt, but the badge still opens
    the original-prompt box when there is one. Edits of non-gallery sources
    (uploads / external URLs) have no original prompt, so the badge click
    shows nothing.
  - **Upscale 🔍** `addTransformedEntry` — REPLACES the source entry in
    place: the generation prompt stays as the ℹ️ panel's Prompt content,
    badge "Upscaled" — **informational only, no click action**
    (`.no-action`, default cursor; an upscale has no original prompt to
    show). Its compare-gallery entry also reuses the SOURCE image's prompt
    (`sourceImagePrompt`) so the ℹ️ panel there is not blank.
  - **Prompt display**: the prompt is not a bottom caption and there is no
    separate Show-prompt button anymore. It lives inside the **ℹ️ image
    information panel** (`#galleryInfoPanel`, shared with the normal view —
    §4.10), opened by the pane's top-left ℹ️ button or the **`i` key** and
    closed by `i`, Escape, a click anywhere,
    navigation or gallery close. The panel shows the technical parameters
    (resolution, steps, sampler, scheduler, model, LoRAs/weights — fetched
    from `GET /api/image-info`) followed by the entry's **Prompt** and, when
    different, its **Original prompt**. **ALL gallery text boxes share ONE
    unified family** (`.gallery-prompt-box`, `.gallery-badge`,
    `.gallery-counter` and `.gallery-info-box`): system-ui, weight 400 (no
    bold anywhere), 13px/1.5, white on the dark translucent surface
    (`rgba(28,28,28,.72)`), 1px light border, 10px radius, one box-shadow.
    The badge's original-prompt box caps at `calc(100dvh - 96px)` and
    scrolls, text anchored TOP. The info box is `min(440px, 90vw)` wide and
    also scrolls. An open box renders ABOVE the overlay controls (✕, ℹ️,
    ‹ ›, 🗑️, counter): where the box covers a button, the first tap closes
    the box (tap-anywhere) and the button works on the next tap —
    deliberate progressive dismiss. **Any open text box closes on a click
    anywhere** (image, box, backdrop) via `closeTextBoxes()`, which restores
    the badge.
  - Identification by ComfyUI filename (`filenameFromUrl` handles
    `/media/..`, `/view?filename=..`).
- **`window.galleryComparisons`** — the Edit/Upscale ⛶ compare gallery:
  edited/restored/extended/upscaled before/after pairs (`addCompareEntry`, deduped by
  the AFTER image URL). `collectCompareEntries()` merges the registry with
  any `[data-gallery="1"]` sliders still in the DOM (reload fallback).
- The overlay (`#galleryOverlay`) opens fullscreen: lightbox for Generate
  (big image **edge to edge — `100vw/100vh`, no frame/radius** + badge
  (click → original-prompt box) + ‹ › + N/M counter bottom-right + ℹ️ info
  top-left, also opened with `i`, + close ✕ top-right), compare slider for
  Edit/Restore/Upscale/Face swap **and Adjust** (interactive before/after,
  also maximized to the viewport — adjust keeps the source dimensions, so the
  two sides are pixel-aligned). Only Extend/Crop entries use the top-center
  `Original | Extended/Cropped` toggle instead of the slider. (The PANES are
  always the toggle — §4.4.)
  The N/M counter and the ‹ › buttons are always visible; with a single
  entry ‹ › render disabled (greyed, no action) instead of disappearing.
  Escape/✕/backdrop close; ←/→ navigate; `Delete` (or the 🗑️ button)
  removes the shown entry immediately, without confirmation.
- **Thumbnail grid (counter button)**: the N/M counter is a plain-text button
  (no icon) that
  turns the overlay into a **contact sheet** of the CURRENT gallery
  (`galleryGenerated` / this tool's `galleryComparisons` / `galleryVideos`) —
  it fills the visible area (not a small popover). The number of cells is
  **capped** by `galleryGridLimits()` / `galleryGridMetrics()`
  (`static/js/gallery-grid.js`): **3×4** on portrait/mobile, **4×5** on
  landscape and **5×6** on landscape boxes where a 5×6 cell still keeps
  ≥96 px. The sheet renders only a **window** of at most that many entries,
  centered on the current selection (`_galleryGridWindowStart`), so a
  300-image gallery never becomes a wall of thumbnails; the title shows the
  window range (e.g. `Images · 12/40 · 5-16`) while the counter keeps
  `current/total`. Within the cap:
  `cols = clamp(round(sqrt(shown · W/H)), 1, colsCap)` then clamped by width
  (`floor((W+g)/(MIN+g))`, so it never overflows sideways on phones),
  `rows = ceil(shown/cols)` (widened when needed to stay within maxRows) and
  `cell = clamp(min(...), MIN 64, MAX 200)`; if MIN does not fit the grid
  **scrolls vertically** (never below 64 px, never horizontal scroll). It
  recomputes on `resize`, `orientationchange` and `visualViewport` resize
  (the mobile URL bar changes the visible box; the overlay uses `100dvh` and
  `env(safe-area-inset-*)`); a resize also re-windows in place, it never
  rebuilds the whole sheet. Cells are **uniform with `object-fit: cover`**
  (fill the cell, crop the edges) so mixed orientations never reflow the
  layout; an incomplete last row stays centered (`flex-wrap` + `justify:
  center`). Video entries use the **source image the video was generated
  from** as the thumbnail (stored on the entry as `source` by the video
  finalizer — and by the lost-job recovery — through `beforeProxyUrl()`),
  with a **▶ badge overlaid** on it; entries persisted before that field
  existed (or whose poster fails to load) fall back to the plain ▶ tile.
  No `<video>` in the grid: decoding N MP4s is slow/heavy. No type badges; a
  small index number per tile. The poster survives a reload:
  `normalizeVideoEntry()` in `storage.js` is a field whitelist and **keeps
  `source`** (dropping it there is what made the sheet lose the poster after
  refreshing; videos registered before the field existed keep the ▶ tile).
  **Thumbnails are loaded on demand, never preloaded**: each `<img>` is
  created WITHOUT `src` and an `IntersectionObserver` rooted on the sheet's
  scroll box assigns it when the tile is within ~240 px of the visible area,
  with at most 6 requests in flight (a FIFO queue in `_pumpGridQueue()`); a
  failed load dims the tile and frees the slot. The cap is **global**: closing
  the sheet clears pending jobs but does NOT zero the in-flight counter; the
  old downloads keep their slots until load/error or a 20s timeout, so a
  quick close/reopen cannot start another 6 on top of them. Closing also
  disconnects the observer and drops the tiles. Offscreen cells stay in the
  DOM but `content-visibility: auto` + `contain-intrinsic-size` make the
  browser skip their layout/paint, so a large sheet does not pay for the
  whole contact sheet. `resize` /
  `orientationchange` / `visualViewport` resize only **re-lay out**
  (`layoutGalleryGrid()`: cell size + title) — they never rebuild, so images,
  decodes and the scroll position survive. A change in the entry list (a
  deletion, a background prune or an in-place src replacement) is
  **reconciled in place** (`reconcileGalleryGrid()`): tiles are matched by
  filename/URL identity, only added/removed cells are created/destroyed and
  loaded thumbnails are not re-requested. Only a MODE change (image ↔ video)
  rebuilds the sheet.
  Clicking a thumb **closes the sheet and shows that entry** in the
  individual view, and — because picking is an explicit choice — it also
  sets that entry as the tab's pane selection (`paneIdx[tab]`,
  `_paneRepaintOnClose`), so **leaving fullscreen shows the picked image in
  the pane** (✕/Esc/backdrop included). Plain ‹ › navigation still leaves the
  pane untouched. The counter toggles it; a click on the sheet's empty area
  closes only the sheet, and the individual-view controls (‹ ›, ℹ️, 🗑️,
  extend toggle, badge) are hidden while it is open. With the sheet open the
  arrows move the sheet **selection** by one (←/→) or by a row (↑/↓) without
  touching the individual view; `Enter`/`Space` opens the focused tile (or the
  active one). Closing the sheet without picking discards that selection. The
  bottom N/M pill follows the sheet selection while it is open and returns to
  the individual view's position when it closes. **Escape is owned by the
  browser in native fullscreen**: it exits fullscreen and closes the whole
  gallery, not just the sheet; without native fullscreen the keydown handler
  closes only the sheet.
- **Pane ‹ › navigation (normal view)**: each tool's output pane shows its
  gallery's most recent entry; when the tool's gallery holds more than one
  entry, ‹ › buttons appear vertically centered on the pane's sides
  (`.output-overlay-btn.pane-nav`, hidden with a single entry). They
  navigate the SAME session registries as the fullscreen gallery — without
  leaving the app: Generate cycles `galleryGenerated` (pane shows a plain
  result image), Edit/Upscale/Face swap cycle their `galleryComparisons`
  (the `Original | <Result>` toggle is repainted via `restoreCompareSlider`
  → `configurePaneCompare`), Video
  cycles `galleryVideos` (player rebuilt). The nav index resets to the most
  recent when a new result lands or the gallery drops to ≤1 entry
  (`syncPaneNav`), and stays in sync on delete/trash/restore and on
  confirmed deletions (§7.2).
- **Pane buttons mirror the fullscreen gallery**: ℹ️ stays **top-left**,
  **🗑️** owns the **bottom-left corner** (`paneDeleteShown()` → the same
  action as the `Delete` key: removes the shown entry from its registry and
  repaints the pane, toasting «Nothing to delete» when empty) and the
  **gallery counter `N/M`** is the **rightmost button of the existing source
  cluster row** (`openPaneGrid()`; text pill instead of an icon — the same
  information as the fullscreen counter, kept in sync by `syncPaneCount()`
  from `syncPaneNav()`/`renderPane()`; `0/0` when the tool has no results).
  The counter shares that bottom row (`bottom: 12px`, `right: 12px`) as a
  compact auto-width pill that hugs its digits; `syncPaneCount()` measures it
  and publishes `--pane-counter-w` on the pane, so the cluster starts exactly
  6px after it (`right: calc(18px + var(--pane-counter-w))`, then +36 per
  slot: 18/54/90/126 + width). That keeps the same 6px gap as between the
  other buttons without forcing a wider pill. Only the **source URL field was raised one row**
  (`bottom: 48px`; 46 on phones) so the 🗑️ corner can breathe — the
  face-swap face field follows at 48px, its base field at 88px, the face
  reference preview at 128px and the live Extend frame's safe bottom at 92px.
  The `W × H` badge and the extracted-face preview stay just above the button
  row (52px / 56px). The counter button opens this tool's
  gallery positioned on the shown entry and goes straight to the
  **thumbnail sheet** (§7.1); picking a thumb then **closes the overlay and
  paints that entry IN THE PANE** (it sets `paneIdx[tab]`, closes the gallery
  and calls `renderPane`), never the fullscreen individual view — that is
  reserved for the in-gallery counter. Opening from the pane does **not**
  render the full image/video first: only the sheet is painted (and the
  verifier runs in the background, §7.2); the individual view is rendered
  only if the sheet is closed without picking. Closing and reopening the
  sheet with the counter keeps that pane origin, so the next pick still
  returns to the pane. While a generation runs, ℹ️ is hidden
  (the pane shows the live preview, so there is no result to describe) but
  **🗑️ and the N/M counter stay visible** like the other overlay buttons
  (📁/🔗/🕘/⛶); their handlers refuse with a «Generation in progress…» toast
  (`paneActionBlocked()`).
- **Video gallery (fullscreen ⛶)**: `openVideoGallery` verifies the stored
  videos (one `GET /api/media-exists` HEAD each) before showing
  `window.galleryVideos` in the overlay with the custom player (edge to
  edge) — ‹ › navigates, `Delete`/the 🗑️ deletes the shown entry, the N/M
  counter is bottom-right. The pane ▦ path opens first and verifies in the
  background. The badge is not shown in video mode, but the
  **ℹ️ info panel IS available** (button or `i`): resolution comes from the
  `<video>` element, while steps/samplers/schedulers/models/LoRAs and the
  prompt come from ComfyUI history (the endpoint skips downloading the MP4).

### 7.2 Media deletions (observed, never guessed)

ComfyUI deletes old generations (e.g. a `find … -delete` cron keeping 60
minutes). The UI must stop showing them **without polling** and **without
hiding a file that still exists**, so deletions are observed at the moment
they are real:

1. **The proxy detects them.** Every result is served by the same-origin
   proxy `GET /media/{filename}`. When ComfyUI answers **404/410** the
   proxy answers **404** — not 502, so a deletion stays distinguishable
   from an outage — and broadcasts `{"deleted": [filename]}`. Real
   upstream failures remain 502 and announce nothing.
2. **`/ws/events` pushes it** to every open tab. It is a persistent socket
   for the page lifetime (the progress socket only exists while a job
   runs, so it cannot carry these).
3. **`dropMedia()` (gallery.js) applies it once**, so everything reflects
   reality at the same time: the gallery registries (generated images,
   comparison pairs **and videos**), the overlay's **N/M
   counter** (re-collect + clamp + `renderGalleryItem`), the pane content
   and its **‹ › index** (`paneIdx` is positional — it is re-derived by
   entry IDENTITY so a removal before the current index cannot silently
   show a different image), `syncPaneNav`, the **🕘 grid** (`sourceHistory`
   in all four tabs, re-rendered if the popover is open) and localStorage.
   A deleted comparison BEFORE file keeps its result and clears only the
   before side; a deleted AFTER drops the comparison.
4. **Preflight on the cold path** (a tab that was closed during the
   cleanup): the entries about to be painted are probed first, on demand
   and never periodically —
   - `restoreTabResultChecked()` probes the entry a pane is about to
     restore (`GET /api/media-exists`, one cached HEAD);
   - `pruneSourceHistory(tab)` probes the 🕘 grid before it paints;
   - opening an image/comparison/video gallery from a FULLSCREEN button
     awaits `verifyStoredGalleries(true)`. The pane's ▦ path deliberately
     opens the **thumbnail sheet first** and runs the same probe in the
     background, so a slow ComfyUI never delays the first paint;
     `dropMedia()` still removes a confirmed-missing entry from the open
     sheet, counter and pane.
   A confirmed-missing file goes through the same `dropMedia()`, so the
   pane restores the nearest survivor (or its idle state) instead of ever
   requesting a 404. An **inconclusive** probe (`unknown`: ComfyUI
   unreachable) keeps the entry — "cannot ask" is never "deleted".
   Videos are probed too: a missing MP4 is dropped from the video gallery,
   the sheet, the pane and the persisted registries like an image.
5. **Socket down?** An `error` on any `/media` image/video triggers ONE
   probe (bypassing the session cache) and drops only a confirmed-missing
   file.

Optional fast path: the cleanup task can also announce its deletions
directly, which removes even that first 404:

```bash
curl -X POST http://app:8000/api/media-deleted \
     -H 'Content-Type: application/json' \
     -H 'X-Media-Token: <MEDIA_DELETED_TOKEN>' \
     -d '{"filenames": ["ComfyUI_00042_.png"]}'
```

`MEDIA_DELETED_TOKEN` is optional (unset = open hook, the normal
single-user LAN setup); `{"deleted": [...]}` is accepted too.

## 8. Deviations from the mockup (code is source of truth)

These are intentional, user-driven changes over the original `docs/mockup.html`:

1. **Nav**: ☰ hamburger settings at top-left (was "🎨 Comfy Tools ▾" at
   right); per-tab model/gear/reset toolbar at right (was in the params
   pane); Edit/Upscale no longer show a model selector.
2. **Prompt**: in landscape it lives inside the params pane (fills the
   height, with the ✕ clear top-right and the parameter/action chips at
   the bottom); the bottom bar only holds it in portrait.
3. **Result URL row**: below the prompt (not a separate full-width bar in
   landscape).
4. **Advanced modal**: LoRA JSON textarea replaced by the visual row editor;
   model name/diffusion are dropdowns from ComfyUI; video varies by Wan
   version (wan22 dual high/low); per-version config store.
5. **Negative prompt**: moved into the advanced modal (video); Wan 2.1's is an extra negative concatenated with the built-in Wan negative.
6. **Upscale**: special compact layouts (portrait: seed + 🔍 in the pane,
   no bottom bar; landscape: 🔍 above the URL row in the pane).
7. **Output fills the pane**: `width/height:100%` + `object-fit:contain`,
   no padding, no border-radius/shadow — the generation is edge to edge
   in the pane (no frame, no dashed border).
8. **Source URL field**: collapsible 10%/50%, fades while generating.
9. **Buttons disabled with empty prompt** + click-catcher feedback.
10. **Random seed shown** in the field (client-generated, sent explicitly).
11. **localStorage persistence** of all user config.
12. Default image model is **Krea 2** (was Z-Image Turbo).
13. **Source preview**: the ✓ button next to the source URL field validates
the value and shows the image in the output pane; 🔗/📁 also preview the
source (`.source-preview`, dimmed, no frame). Added over the mockup.
14. **Parameter + action chips (all tools)**: the per-tab parameter
controls moved
out of the params panes into chips overlaid on the prompt textarea (each
opens a small popover with the controls — the same elements, moved into
`#chipPopover`; IDs unchanged, so persistence/reset keep working), and the
ACTION buttons (✨/🖌️/🩹/🧩/🎬 + 🪄 refine) are chips too, bottom-right of
the field (`.btn-col` moved inside `.prompt-input-wrap`):
    - **Generate 🖼️**: 📏 dimensions (shows the current aspect ratio, e.g.
      `2:3`) + 👣 steps & seed.
    - **Edit ✏️**: 👣 steps & seed + ⛶ extend padding/feathering.
    - **Video 🎬**: 🎞️ frames·duration (popover: duration, frames/fragment, crossfade, optional identity blend + weight, through black) + 👣 steps & seed; Wan 2.1 splits the prompt into 1/2/3/4 fragment fields. The chip appends 🧬/🌑 when those options are selected.
    - **Upscale 🔍**: NO chips — it has no prompt textarea, so its seed
      control stays directly in the params pane (as before).
The 👣 chips show `steps 🎲` while the seed is random and drop the dice
when the seed is FIXED (steps only). Edit/Face swap append `🎨 strength`
before the dice, including `🎨 0` when the value is off. The action chips
(bottom-right) mirror the portrait modal pills: 🪄 refine + the tool's
generation chip(s) (✨/🖌️/🎬, accent background; 🩹 restore and 🧩 extend in
Edit);
the click-catchers, generation lock and stop-by-transformation (⏹) work
on the chips exactly as on the old buttons.
The
prompt fills the whole params pane in landscape; in portrait the chips
appear inside the fullscreen prompt modal (Upscale keeps its pane), and
the bottom bar shows the prompt field WITH the action chips inside it
(generate without the modal — see deviation 14 below). If the modal's
parameter chips would overlap the bottom-right action pills, they are
docked to a separate row below the field (`#promptChipsDock`); otherwise
they stay overlaid. The
portrait prompt modal also
holds **overlay action pills** larger than the chips: ✕ clear (top-right),
🪄 refine + 🩹 restore (Edit only, right of 🪄) + 🧩 extend (Edit only, right
of 🩹) + ✨ direct generation
(bottom-right, per-tab glyph; the ✨ uses the accent background like the
buttons outside, 🪄/🩹/🧩 stay neutral; the matching button becomes ⏹
during a generation). `refactor/unify-action-buttons`.
15. **Stop button fix**: the ⏹ (stop-transformed trigger) is ENABLED, so
the click-catcher overlay no longer sits on top of it (`.btn-col.generating
.btn-wrap:has(.btn-generate:not(:disabled)) .btn-catcher { display: none }`)
— a click on the ⏹ cancels directly instead of hitting the invisible
catcher. **Tap outside the prompt field** closes the portrait prompt modal
(header / modal padding); taps on the textarea and its overlay buttons
keep working — and so do the prompt-chip popovers (#chipPopover is a
top-level element OUTSIDE .prompt-input-wrap, so the modal's outside-click
dismiss exempts it explicitly: the 📐 select and the +/− steppers inside it
must not close the dialog).
16. **Gallery badge box (click-only)**: the Edited/Restored/Extended badge
hides itself on click and shows a single box with ONLY the original prompt
(`#galleryBadgeBox`); the Upscaled badge is informational only (no
action). The prompt itself is shown in the ℹ️ image-information panel
(top-left button or `i` key), not in a separate Show-prompt control; in
portrait the original-prompt box expands to full width — see §7.1.
17. **Pane comparison is a toggle** (`refactor/pane-compare-toggle`): the
panes of Edit, Upscale and Face swap never show the draggable overlay
slider — they show one image at a time with an `Original | <Result>` toggle
centered at the TOP CENTER OF THE IMAGE (`pane-compare.js`,
`alignPaneCompareToggle`). The fullscreen gallery keeps the slider for the
framing-preserving kinds (edit, restore, face swap, upscale **and adjust**)
and the toggle only for extend/crop (§4.4).

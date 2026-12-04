# TODO — pending work

Backlog of known gaps. Each item should end up as its own phase in
`docs/PLAN.md` once it is picked up.

## 1. Qwen Image 2.1 edit: clamp the source image to ≤ 2 MP

**Why.** `qwen_image_21_edit.json` feeds the source straight into
`TextEncodeQwenImage21` (`Load Image (URL/Path)` → `images.image_1`), and the
encoder's LATENT output is what the sampler starts from. There is **no scaling
node**, so the run happens at the input resolution — a large input can push the
server past its ~2 MP budget (VRAM limitation, not a model limit).

**What is wanted.** A **conditional** downscale in front of the encoder:

- measure the loaded image (`GetImageSize` / `GetImage_(Width&Height) _O`);
- only when `width × height > 2 000 000` scale it down, preserving the aspect
  ratio and keeping width/height as multiples of 16 (the family's
  `vae_scale_factor`);
- leave images already ≤ 2 MP untouched (no upscaling).

**Where.** In the workflow, between `Load Image (URL/Path)` and
`TextEncodeQwenImage21.images.image_1`, so every client benefits and the
backend stays free of image handling.

**Notes / options.**

- `ImageScaleToTotalPixels` (what `edit_image.json` uses for FLUX.2) is
  unconditional — with `megapixels: 1` it also *upscales* smaller inputs, which
  is not what we want here.
- A conditional version needs a size check + a branch (e.g. `GetImageSize` +
  math nodes + `ImageScale`/`ImageScaleBy` + `ComfySwitchNode` on a boolean),
  or a dedicated "scale only if larger than" node if one is available.

**Acceptance.** An input above 2 MP runs clamped (aspect ratio preserved,
multiple-of-16), and an input below it renders at its native size.

## 2. FLUX.2 edit: make the 1 MP source scale conditional

**Why.** `edit_image.json` clamps the source with `ImageScaleToTotalPixels`
(`megapixels: 1`, `resolution_steps: 16`), which is unconditional: a source
below 1 MP is upscaled as well. The grid is already aligned (a source above
the budget is scaled on multiples of 16), so only the "don't upscale" part is
missing.

**What is wanted.** The same behavior described in item 1, at the FLUX.2
budget: only downscale when `width × height > 1 000 000`, preserving the
aspect ratio and keeping width/height multiples of 16; leave smaller sources
untouched (no upscaling).

**Where.** In the workflow, between `Load Image (URL/Path)` and `VAE Encode`
(which feeds `ReferenceLatent`), so every client benefits and the backend
stays free of image handling. `Color Match` keeps reading the original
source.

**Acceptance.** An input above 1 MP runs clamped (aspect ratio preserved,
multiple-of-16), and an input below it renders at its native size.

## 3. Optional — integrate the `w4a8` text-encoder variants

**Why.** The ComfyUI server holds two 4-bit-weight / 8-bit-activation (`w4a8`)
variants of encoders the app already uses. They are unused today: no family
declares them, so they never reach a workflow. Integrating them is a
nice-to-have (lower VRAM / faster encode), not a fix — nothing is broken.

**What is wanted.** Nothing, unless the trade-off is worth an extra option:

- **MOSS Image**, "Qwen 3.5 9B" option → `qwen35_9b_w4a8_gptq.safetensors`
  (variant of `qwen35_9b_nvfp4_mxfp8`).
- **Qwen Image 2.1** → `qwen3_vl_8b_w4a8.safetensors` (variant of
  `qwen3_vl_8b_nvfp4`, the family's single fixed encoder).

**Where / cost.**

- MOSS is the cheap one: the ⚙️ **Text encoder** select already exists and is
  fed by the family payload, so the frontend needs nothing. The graph must
  grow a third branch: `moss_t2i.json`'s `Custom Combo` has two choices today
  (`option3` is empty) and each choice feeds a `CLIPLoader` through the
  `TwoWaySwitch`; add a third `CLIPLoader` + `option3` + the corresponding
  switch input, then a `FAMILY_CONFIGS["moss"]["text_encoders"]` entry with
  `combo_index: 2`.
- Qwen Image 2.1 is the expensive one: `FAMILY_CONFIGS["qwen21"]` has a plain
  `text_encoder` (no map) and neither `qwen_image_21.json` nor
  `qwen_image_21_edit.json` has a TE selector, so it is either a straight
  replacement of the filename in `tools/generate.py` + the `clip_name` of both
  graphs, or a new selector node in both graphs plus the `text_encoders` map.
  Note the same encoder serves Generate and Edit (including Restore/Extend),
  so the choice must be made for the whole family, not per tool.

**Not candidates.** `Qwen3.5-9B/model.safetensors-0000N-of-00004` (the same 9B
split into four HF shards — `CLIPLoader` expects one flattened
`.safetensors`) and
`ViT-L-14-TEXT-detail-improved-hiT-GmP-TE-only-HF.safetensors` (an SDXL/SD3
style CLIP that no family of this app uses).

**Acceptance.** If implemented, both variants appear as extra choices without
changing the defaults (Qwen 3.5 4B for MOSS, `qwen3_vl_8b_nvfp4` for Qwen
Image 2.1), and `dev/check_env.py` stays green.

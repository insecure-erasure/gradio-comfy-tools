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

## 2. FLUX.2 edit: make the 1 MP source scale conditional (and 16-aligned)

**Why.** `edit_image.json` clamps the source with `ImageScaleToTotalPixels`
(`megapixels: 1`, `resolution_steps: 1`), which is unconditional — a source
below 1 MP is upscaled as well — and rounding to 1 px leaves width/height off
the 16 grid the family uses. (The Qwen edit graph already uses the same node
at `resolution_steps: 16`, but it is still unconditional.)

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

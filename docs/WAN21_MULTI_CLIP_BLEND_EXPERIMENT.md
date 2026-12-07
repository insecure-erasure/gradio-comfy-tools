# Wan 2.1 multi-segment — CLIP-vision blend experiment

Status: **work in progress / OOM debugging**

Branch: `feat/wan21_multi-clip-blend`

Base: `a7e4a8f` (`feat(video): derive Wan 2.1 segment frame counts in the workflow`)

This document is a hand-off for another agent. It describes what is being
tested, how the flow is now wired, what has already failed, and what to try
next. The agent must **not** execute generations; the user runs them. The
live ComfyUI server may be inspected read-only through `/object_info`, but its
address must not be written into the repository.

## Goal

The Wan 2.1 multi-segment flow chains four 81-frame I2V segments (S1–S4).
Each segment starts from the previous segment's last frame, and a shared
CLIP-vision conditioning was originally taken from the initial image for all
segments. That gives identity consistency but does not adapt to the current
segment's spatial state.

The experiment is **option 2**: blend the CLIP-vision embedding of the
segment anchor (the previous segment's last frame) with the embedding of the
original input image. The intended trade-off is:

- anchor embedding -> spatiotemporal coherence with the last frame;
- original-image embedding -> identity / appearance continuity.

A pixel-level `ImageBlend` approach was tried first (commit `2abb3ec`) and
superseded. CLIP is non-linear: the embedding of an alpha-blended image is
not the weighted average of the two embeddings, and alpha blending creates
ghosting. The correct approach is to blend the embeddings themselves.

## Current pipeline

The flow was moved from the core Wan nodes to ComfyUI-WanVideoWrapper because
`WanVideoClipVisionEncode` can combine two images into one CLIP-vision
embedding, but its output type is `WANVIDIMAGE_CLIPEMBEDS`, which the core
`WanImageToVideo` does not accept. There is no converter node on the server.
Using the embedding blend therefore requires the wrapper encode/sampler
pipeline.

Current key nodes in `workflows/generate_video_multi.json`:

| Node(s) | Class | Purpose |
|---|---|---|
| 822 | `WanVideoModelLoader` | Loads the Wan 2.1 nvfp4 diffusion model |
| 1044 | `WanVideoLoraSelectMulti` | Five model-LoRA slots (`"none"` when unused) |
| 39 | `WanVideoVAELoader` | Wan 2.1 VAE |
| 97 | `CLIPLoaderGGUF` | umt5 text encoder (currently `Q6_K`) |
| 6, 2001–2003 | `CLIPTextEncode` | P1–P4 positive prompts |
| 7, 1007, 1006 | `CLIPTextEncode` + `ConditioningConcat` | User negative + default negative |
| 4010–4013 | `WanVideoTextEmbedBridge` | Core `CONDITIONING` -> `WANVIDEOTEXTEMBEDS` for each segment |
| 4014 | `WanVideoTextEmbedBridge` | Negative text embeds for NAG |
| 4015–4018 | `WanVideoApplyNAG` | Applies NAG to the text embeds (11 / 0.25 / 2.5) |
| 4040–4044 | `ConditioningDownsample (T5)` | Resizes umt5 conditioning from 1024 to 512 tokens |
| 4030–4033 | `UnloadModel` | Unloads the CLIP text encoder before sampling |
| 994 | `CLIPVisionLoader` | CLIP-H vision encoder |
| 4004 | `WanVideoClipVisionEncode` | S1: original image only |
| 4005–4007 | `WanVideoClipVisionEncode` | S2–S4: anchor + original weighted embedding |
| 4002, 4003 | `PrimitiveFloat` | Blend strengths: 0.7 (anchor), 0.3 (original) |
| 998, 2061, 2072, 2083 | `WanVideoImageToVideoEncode` | Per-segment image embeds |
| 4020 | `WanVideoBlockSwap` | 30 blocks swapped, image/text embeds offloaded |
| 4021 | `WanVideoSetBlockSwap` | Applies block-swap args to the model |
| 876, 2062, 2073, 2084 | `WanVideoSampler` | Per-segment sampling |
| 8, 2063, 2074, 2085 | `WanVideoDecode` | VAE decode to images |
| 2065, 2076, 2087 | `ImageFromBatch` | Anchor = last frame of previous segment |
| 2066, 2077, 2088 | `ImageFromBatch` | Tail = whole current segment |
| 2067–2069 etc. | `CrossFadeImages` | Dissolve / through-black seams |
| 2105 | `easy anythingIndexSwitch` | Selects S1/S2/S3/S4 for 5/10/15/20 s |
| 1051, 1052, 1013 | RTX upscale, RIFE, `VHS_VideoCombine` | Existing output tail |

### CLIP-vision blend details

- S1 has `image_1 = 405` (resized original), no `image_2`; it uses the
  original embedding.
- S2–S4 use:
  - `image_1` = anchor (2065 / 2076 / 2087);
  - `image_2` = 405 (resized original);
  - `strength_1` = 0.7, `strength_2` = 0.3;
  - `combine_embeds = "sum"`.

`WanVideoClipVisionEncode` applies `strength_1`/`strength_2` before combining.
With `sum` and weights 0.7 + 0.3 = 1, the result is a convex combination
`0.7 * E_anchor + 0.3 * E_original`. `average` was not used because it
divides by two and would shrink the embedding scale.

### Frame parameterisation

- 4000 `PrimitiveInt` = frames per segment (default 81).
- 4001 `easy mathInt` = `L - 1` (last frame index).
- 7 `length`/`num_frames` inputs and 3 anchor `batch_index` inputs are linked
  to these nodes.
- The backend overwrites the same values from the request (`frames`), so the
  nodes are only useful when the workflow is run directly in ComfyUI; in API
  runs they are orphaned but harmless.

## Backend changes

`tools/video.py` was adapted for the wrapper pipeline:

- `VIDEO_MODEL_CONFIGS["wan21"]`:
  - `scheduler`: `"euler"` (wrapper sampler has no `"simple"` option);
  - `model_sampling_shift`: 3, applied as `WanVideoSampler.shift`;
  - `base_precision: bf16`, `quantization: disabled`,
    `load_device: offload_device`, `attention_mode: sdpa`;
  - `nag_scale/alpha/tau`: 11 / 0.25 / 2.5.
- `MULTI_COMMON_TITLES` resolves `LoRA Select` instead of the rgthree
  Power Lora Loader; `NAG` is a list of four `S1 / NAG` … `S4 / NAG` nodes.
- `_build_multi_workflow()`:
  - sets `WanVideoModelLoader.model`;
  - sets `WanVideoVAELoader.model_name`;
  - sets `WanVideoImageToVideoEncode.num_frames`;
  - sets sampler `steps`, `cfg`, `scheduler`, `shift`;
  - sets `WanVideoApplyNAG` params on all four NAG nodes;
  - fills `WanVideoLoraSelectMulti` via `_apply_wanvideo_loras()` (max 5
    LoRAs; unused slots `"none"`).
- Prompts are still injected into the `CLIPTextEncode` titles P1–P4, and the
  negative is still the concatenation of the default and user negatives.
  `WanVideoTextEmbedBridge` converts those outputs to the wrapper's text
  embeds.

The backend does **not** touch `clip_vision_output` / `clip_embeds`, so the
blend is active both in API runs and when opening the workflow directly.

## Why not the wrapper T5 text encoder?

`WanVideoTextEncode` would be the natural place for `force_offload`, but its
`LoadWanVideoT5TextEncoder` reads `models/text_encoders` and lists only
safetensors models on the server. The umt5 encoders used by Wan are GGUF
files (for example `umt5-xxl-encoder-Q6_K.gguf`), and that loader uses
`load_torch_file`, which does not read GGUF. The core `CLIPLoaderGGUF` does
read them, but it has no offload option. Hence the bridge + targeted
`UnloadModel` workaround.

## Memory debugging history

Target GPU: ~7.5 GB. Model: Wan 2.1 I2V 14B nvfp4.

1. **No block swap.** OOM while assigning weights:
   7.24 GiB allocated, 33.75 MiB requested, 7.52 GiB limit.
2. **`blocks_to_swap = 10`.** Same OOM (~7.23 GiB). 30 of 40 transformer
   blocks still on GPU.
3. **`blocks_to_swap = 20`.** Still OOM (~7.18 GiB, 25 MiB requested).
4. **`blocks_to_swap = 30` + `offload_img_emb` + `offload_txt_emb`.** Still
   OOM. A later log showed the prompt going straight to the sampler and
   failing immediately with ~7.18 GiB already allocated, without reloading
   the text encoder. This indicates the umt5 encoder/CLIP vision remained
   resident from the text/vision phase.
5. **`easy cleanGpuUsed`.** Considered too blunt: it calls
   `unload_all_models()`. Rejected.
6. **`UnloadModel` targeted at the CLIP object (current).** Four
   `UnloadModel` nodes (4030–4033) sit between `WanVideoApplyNAG` and each
   sampler:
   - `value` = NAG text embeds;
   - `model` = `["97", 0]` (the CLIP from `CLIPLoaderGGUF`);
   - output -> sampler `text_embeds`.
   `UnloadModel` calls `free_memory` and `soft_empty_cache`; it is intended
   to free the text encoder without calling `unload_all_models()`.
   This change is **not yet validated on a real generation**.

Note: `UnloadModel` checks whether the passed object is in
`model_management.loaded_models()`. A `CLIP` wrapper may not be in that list;
if not, it falls back to `free_memory(1e30, ...)`, which should still free the
resident text encoder/CLIP vision. Verify the server log for the
`Unload Model:` messages and the memory values.

## Progress-bar confusion (not a bug)

`WanVideoSampler` shows 0 → 1303 while loading model weights. That is the
wrapper's `load_weights()` `ProgressBar(param_count)`, where `param_count` is
the number of named transformer parameters (~1303 for the 14B model). It is
not the number of sampling steps; sampling is 4 steps (0 → 4).

The old core `KSamplerAdvanced` had `steps = 4` too. A remembered 0 → 81 was
not the sampler step count; likely the 81-frame decode/RIFE stage or another
progress bar. The lazy `easy anythingIndexSwitch` is working: for a 5 s
single-prompt run the log shows only one `Clip embeds shape`, so only S1 is
executed.

## Text-length mismatch (fixed)

The core `CLIPLoaderGGUF` + `CLIPTextEncode` path produces 1024-token umt5
embeddings, while the WanVideoWrapper transformer expects `text_len = 512`.
The first sampling attempt after fixing the OOM failed with:

```
Trying to create tensor with negative dimension -512: [-512, 4096]
```

in `wanvideo/modules/model.py` (`self.text_len - u.size(0)`).

Fix: four `ConditioningDownsample (T5)` nodes (4040–4043) for P1–P4 and one
(4044) for the concatenated negative, all `token_limit: 512`, inserted
between `CLIPTextEncode` and `WanVideoTextEmbedBridge`. The node comes from
RES4LYF. It interpolates the token sequence (bicubic) rather than truncating;
watch prompt-adherence quality. If it is too lossy, the alternatives are a
truncation/slice node or the wrapper T5 path with a safetensors umt5 encoder.

## Blocker: nvfp4 checkpoint vs WanVideoWrapper

After the text-length fix, sampling reached the transformer and failed in
`custom_linear.py`:

```
RuntimeError: The size of tensor a (2560) must match the size of tensor b (320)
```

at `weight = weight * self.scale_weight`. This is the wrapper's quantized
linear path applying the nvfp4 block scales with the wrong layout. The core
`UNETLoader` loads this nvfp4 checkpoint natively; `WanVideoModelLoader` on
this server version does not.

The server's `WanVideoModelLoader` list contains only the nvfp4 Wan 2.1
checkpoint, with no fp8/bf16 variant. The embedding-blend pipeline is therefore
blocked on model-format compatibility, not on graph wiring.

Upstream tracking: `ComfyUI-WanVideoWrapper` issue #1966 ("NVFP4 and MXFP8
support") and PR #2029 ("Add support for NVFP4/FP8 mixed quantized checkpoints
in ComfyUI"). At the time of writing the PR is open, not merged. A wrapper
build containing that change (or applying the PR) is the code-side fix.

Options, in order of cleanliness:

1. Add a Wan 2.1 fp8/bf16 checkpoint that the wrapper supports and use it for
   this branch. This keeps the embedding blend and is the cleanest path.
2. Update or patch `ComfyUI-WanVideoWrapper` for nvfp4 scaled-linear support.
3. Fall back to the core pipeline (`UNETLoader` + `WanImageToVideo` +
   `KSamplerAdvanced`):
   - pixel-level blend (`ImageBlend` before `CLIPVisionEncode`) — approximate,
     with ghosting risk;
   - or per-anchor CLIP vision plus an identity LoRA / identity text prompt —
     no embedding blend, but it works with the nvfp4 model and targets the same
     identity/coherence problem from another angle.

Quick experiment worth trying before changing architecture: set
`WanVideoModelLoader.quantization` to `fp8_e4m3fn_scaled` and
`base_precision` to `fp16`, then retry. It may force the loader down a
quantized path that does not apply the nvfp4 block scales directly. This is a
probe, not a guaranteed fix.

## Current commits

| Commit | Change |
|---|---|
| `a7e4a8f` | Frame parameterisation (`PrimitiveInt` 4000 + `easy mathInt` 4001) |
| `2abb3ec` | Pixel `ImageBlend` experiment (superseded) |
| `dfc4130` | Move to WanVideoWrapper pipeline + embedding blend |
| `af51544` | Block swap, 10 blocks |
| `15ad29b` | Block swap, 20 blocks |
| `feac0eb` | Block swap, 30 blocks + offload image/text embeds |
| `f67284f` | `UnloadModel` targeted at the CLIP text encoder |

All are pushed on `feat/wan21_multi-clip-blend`.

## Known risks / unresolved items

1. **OOM is not yet confirmed fixed.** The current `UnloadModel` wiring is
   the latest attempt. If it still fails, inspect the server log for:
   - `Unload Model:` lines (one per executed segment);
   - `Clip embeds shape` count (1 for 5 s, 4 for 20 s);
   - `Loading and assigning model weights`;
   - the exact `Currently allocated` / `Requested` / `Device limit` values.
2. **`UnloadModel` + CLIP object.** If the CLIP wrapper is not recognised as
   a loaded model, the node may free more than intended. If the log shows it
   is not freeing the encoder, add a second `UnloadModel` for the CLIP vision
   (994) or use a targeted `PurgeVRAM` variant.
3. **Scheduler mapping.** Core used `euler` + `simple`; the wrapper sampler
   has `euler` but no `simple`. `shift = 3` is applied in the sampler. If
   motion/quality is off, try `flowmatch_distill` or `dpm++_sde` (the
   WanVideoWrapper I2V example uses `dpm++_sde` with Lightx2v).
4. **nvfp4 loading.** `base_precision: bf16`, `quantization: disabled`. The
   wrapper may not use the same native nvfp4 path as ComfyUI's `UNETLoader`.
   If weights or speed are wrong, this is the first place to look.
5. **`noise_aug_strength: 0.0`.** The wrapper example uses `0.03` for I2V.
   If motion is too static, try 0.02–0.03.
6. **NAG is now text-level.** The core flow patched the model with
   `WanVideoNAG`; the wrapper flow uses `WanVideoApplyNAG` on text embeds.
   Values match (11 / 0.25 / 2.5), but numerical results can differ.
7. **LoRA behaviour changed.** The old `Power Lora Loader` also patched the
   CLIP; the new `WanVideoLoraSelectMulti` is model-only. Text-encoder LoRA
   weights are no longer applied. Max 5 LoRAs; more raises a `VideoError`.
8. **Documentation is stale.** `docs/BACKEND.md` still describes the core
   `KSampler`/`WanVideoNAG`/`ModelSamplingSD3` pipeline in places. Update only
   if this branch is kept.
9. **Text token length.** `ConditioningDownsample (T5)` interpolates
   1024→512; it is not a pure truncation. If prompts lose detail, look for a
   truncation/slice node or a 512-token text encoder.
10. **nvfp4 model compatibility.** The current blocker. The wrapper's
    `WanVideoModelLoader` / `custom_linear` does not handle the nvfp4
    `scale_weight` layout; the core `UNETLoader` does. A wrapper-compatible
    fp8/bf16 checkpoint or an nvfp4-capable wrapper build is required to keep
    the embedding blend.

## How to resume

1. Pull `feat/wan21_multi-clip-blend`.
2. Run tests:
   ```bash
   venv/bin/python -m pytest -q
   ```
   Last known state: 440 passed.
3. Inspect the workflow wiring:
   - 4020/4021: block swap 30 + set block swap;
   - 4030–4033: `UnloadModel` (CLIP 97) on the text path;
   - 4040–4044: `ConditioningDownsample (T5)` at 512 tokens;
   - 4002/4003: 0.7/0.3 strengths;
   - 4004–4007: wrapper CLIP vision encodes;
   - 998/2061/2072/2083: wrapper I2V encodes;
   - 876/2062/2073/2084: wrapper samplers.
4. Ask the user to run a **single 5 s prompt** first (only S1 should execute)
   and share the log. Then test 10/15/20 s.
5. If OOM persists:
   - verify `UnloadModel` is actually freeing the CLIP (log lines);
   - add a targeted unload for CLIP vision 994;
   - try the smaller `umt5-xxl-encoder-Q5_K_M.gguf` in node 97 and in the
     backend `clip_name`;
   - add `WanVideoVRAMManagement` (`offload_percent: 1.0`) to
     `WanVideoModelLoader.vram_management_args`;
   - as a last resort, raise `blocks_to_swap` to 32–36.
6. If sampling fails in `custom_linear.py` with a `scale_weight` shape
   mismatch, the nvfp4 checkpoint is not compatible with this wrapper build.
   Choose one of the options in the nvfp4 blocker section before making more
   graph changes.
7. If the flow runs, compare against the original-clip-vision baseline:
   - identity similarity (face embedding / CLIP image similarity);
   - temporal consistency (optical-flow warp error, seam discontinuity);
   - prompt adherence per segment.
   Tune 4002/4003 (e.g. 0.8/0.2 or 0.6/0.4), scheduler and
   `noise_aug_strength`.

## Files touched

- `workflows/generate_video_multi.json` — wrapper pipeline, blend, block
  swap, targeted unloads.
- `tools/video.py` — wrapper model/VAE/LoRA/NAG/sampler injection.
- `tests/test_video.py` — updated for `num_frames`, wrapper sampler fields,
  NAG list and the LoRA-select layout.

Do not store the live ComfyUI host or any endpoint address in the repository.

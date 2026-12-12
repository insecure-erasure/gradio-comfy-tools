# Backend Design — Comfy Tools

> **Implementation reference: the tools in `../../open-webui-comfy-tools`** (`smart_generate_image/`, `edit_image/`, `upscale_image/`, `generate_video/`). Our backend reimplements their behavior (workflow injection, parameter semantics, ComfyUI REST) without Open WebUI plumbing.
>
> The contract with the UI is `docs/FRONTEND.md`; here every UI control maps to a backend parameter and a workflow node.

## 1. Architecture

| Module | Responsibility |
|---|---|
| `server.py` | FastAPI app: renders the modular UI (`templates/` + `static/`) + the REST API that calls `tools/`; proxies results via `/media` |
| `comfy_client.py` | ComfyUI REST client: queue, polling, upload, output URLs |
| `tools/` | One module per tool: workflow JSON loading + parameter injection by node title |
| `workflows/` | The workflow JSONs imported from `../../open-webui-comfy-tools` |

## 2. ComfyUI integration (comfy_client.py)

1. **Submit**: `POST /prompt` with the (API-format) workflow and injected parameters.
2. **Poll**: `GET /history/{prompt_id}` until the prompt completes; handle timeout and `POST /interrupt` on cancel.
3. **Upload**: `POST /upload/image` (multipart) for user-uploaded source images in Edit/Upscale/Video; the resulting filename feeds the `Load Image (URL/Path)` node.
4. **Results**: the public URL is `{COMFYUI_MEDIA_BASE_URL}/view?filename=...&type=output`. Images from `SaveImage`/`Random Preview Image`; videos from `VHS_VideoCombine` (`Output MP4`). The same-origin `/media` proxy **streams** and honors the `Range` header (returns 206 for partials, passes `Content-Range`/`Accept-Ranges`) so the `<video>` element can seek/buffer progressively.
5. **Config**: server URL (`COMFYUI_BASE_URL`, default `http://192.168.1.8`), media base URL (`COMFYUI_MEDIA_BASE_URL`, default: derived from the server URL), optional API key.

### Model listings (for the UI dropdowns)
- `list_loras()` → `GET /models/loras`; `list_diffusion_models()` → `GET /models/diffusion_models`. Both handle a list of strings or a list of `{name}` objects.
- Exposed to the UI via `GET /api/loras` and `GET /api/diffusion-models` (same-origin
  proxies; the latter accepts `?family=` to return only that family's installed
  checkpoints — see §5.1).

### Image validation (source preview ✓)
- `POST /api/check-image` (`server.py`) validates that a source value is a
  reachable image **server-side** — the browser cannot read cross-origin
  headers (verified: ComfyUI serves `Access-Control-Allow-Origin` only for
  its allowed origin).
- Uses the **same filename-vs-URL auto-detection as the tools**
  (`tools._common.normalize_source`): external URL → checked directly;
  otherwise → treated as a ComfyUI temp filename and checked against
  `{media_base}/view?filename=...&type=temp` (the exact `source="temp"`
  decision `configure_image_node` makes).
- Accepts when the Content-Type starts with `image/` **or** the first bytes
  match an image magic signature (PNG/JPEG/GIF/WebP/BMP/TIFF) — some servers
  serve images as `application/octet-stream`. Returns `{ok, content_type}`
  or `{ok: false, error}` (always HTTP 200 so the UI distinguishes
  "not an image" from a transport failure).

### Image/video information (fullscreen gallery ℹ️)
- `GET /api/image-info?filename=...&type=output` fetches the image from
  ComfyUI and reads the PNG metadata ComfyUI's default save node embeds
  (`prompt` / `workflow` text chunks). The API prompt gives the parameters
  that ACTUALLY produced the file: resolution (IHDR), steps, sampler,
  scheduler, diffusion model and the enabled LoRAs with their weights. This
  also works for entries restored from localStorage, where the request
  parameters are no longer in memory.
- **Custom save nodes without PNG metadata**: the endpoint falls back to
  ComfyUI's `GET /history?max_items=200`, finds the entry whose outputs
  reference the filename and extracts the queued API prompt from it. No
  workflow/save-node change is required.
- **Videos**: the gallery passes `skip_media=1`, so the endpoint does not
  download the MP4. The video's resolution comes from the browser's
  `<video>` element and the technical parameters (steps, samplers,
  schedulers, models, LoRAs) from the same history lookup.
- The parser resolves API-prompt links (e.g. Generate's steps live in an
  `easy int` node) and follows the `Switch (SIGMAS)` node to report the
  active scheduler (BasicScheduler vs Flux2Scheduler).
- Media without embedded metadata still returns its resolution through the
  UI fallback (`<img>` natural size / `<video>` dimensions) and shows a
  short note when the history lookup finds nothing.

### Live progress + per-step previews (B5)
- `comfy_client.queue_prompt` **materializes the client_id** (random when not
  given) and fires module-level **prompt hooks** (`register_prompt_hook`,
  called with `(client_id, prompt_id, workflow)`).
- `server.py` registers a hook that spawns a **daemon thread per job**: it
  opens a WebSocket to ComfyUI with the **same clientId** used for
  `POST /prompt`, follows that prompt's events
  (`executing`/`progress`/`executed`/`execution_success`/
  `execution_error`) and updates an in-memory `_jobs` store (stage, node,
  node_title, value/max, done, error). On `execution_error` the job is
  marked done with the ComfyUI message in `job["error"]`; on `executed` of
  the Face swap workflow's extracted-face node ("Random Preview Image
  (face)") the output image is captured as `job["face_preview"]` (a
  same-origin `/media` path — the node executes BEFORE the sampling, so
  the extraction is visible mid-run). The WS is best-effort: if it fails,
  the existing `wait_for_output` polling still completes the job.
- `GET /api/progress` exposes the most recent active job — it is the payload
  source for the /ws/progress push and stays as the polling fallback.
  Payload variants: `{active: {...}}` while running (with `preview` and, for
  Face swap, `face_preview`), `{active: null}` when it settled cleanly, and
  `{active: null, error}` when it ended in a **ComfyUI execution error** —
  terminal, the UI stops waiting immediately (no result will ever come).
- **Push to the browser**: every `_jobs` mutation (queued, stage, step
  value/max, per-step preview, completion) is broadcast over **`/ws/progress`**
  (`_broadcast_progress` + `_progress_payload` in `server.py`): the
  broadcaster is thread-safe (updates from the ComfyUI listener threads land
  on the event loop via `call_soon_threadsafe` into per-client queues, and a
  sender task per connection serializes the sends). The frontend connects on
  job start, receives a snapshot immediately and every update as it happens
  — **no more 1s polling**; if the WS fails it falls back to polling
  `/api/progress` (same payload shape, same painter).
- **Live per-step previews** (Generate, Edit/Extend and Video) use the same
  mechanism the ComfyUI web UI uses — no preview node needed:
  - The tools queue with `extra_data={"preview_method": "auto"}` (the CLI
    default is NoPreviews, so without this the sampler generates no
    previews; the flag is per-prompt and auto-reset). Only Generate,
    Edit/Extend and Video opt in; Upscale (SeedVR2) does not.
  - The sampler decodes its intermediate latent each step (tiny VAE from
    `models/vae_approx`, or the built-in Latent2RGB previewer — Wan
    latents are 5D and preview their first frame) and streams JPEGs over
    the WS as **binary frames**. The listener declares support with a
    `feature_flags` handshake as its first message
    (`{"type": "feature_flags", "data": {"supports_preview_metadata": true}}`)
    and parses the frames: event 4 `PREVIEW_IMAGE_WITH_METADATA`
    (`>I(4) + >I(len_json) + JSON{node_id, prompt_id} + JPEG`) and legacy
    event 1 (`>I(4) + >I(image_type) + bytes`).
  - Only the **last preview per job** is kept (bounded memory, ~50KB); it
    is dropped when the job finishes or is cancelled (`_mark_job_result`
    pops it) so nothing stale is ever served and no memory accumulates.
  - `GET /api/progress` serves `active.preview` as a
    `data:image/jpeg;base64,…` while the job runs. For wan22 the two
    KSamplers run HIGH then LOW, so previews arrive in flow order with
    their node_id (the UI shows `KSampler HIGH v/max` then
    `KSampler LOW v/max`).
- **Cancel** (`POST /api/cancel`): `ComfyClient.interrupt()` (`POST
  /interrupt`, empty body / Content-Length 0) stops the running prompt;
  `ComfyClient.cancel_prompt(pid)` (`POST /queue` `delete`) removes the
  pending one; the job is marked done so progress goes idle.
- **Execution errors fail fast**: `wait_for_output` polls
  `GET /history/{pid}` and now detects `status.status_str == "error"`
  (the `execution_error` messages carry e.g. CUDA OOM) — it raises
  `ComfyError` with the ComfyUI message instead of polling until the
  timeout, so the tool endpoints surface the failure as a terminal **400**
  in seconds. A plain `TimeoutError` (the backend's own wait ran out but
  ComfyUI may still be running) maps to **408** so the frontend keeps the
  recovery path.
- Verified live: `queued` → `SamplerCustomAdvanced 1/8..8/8` → `VAE Decode`
  → `Random Preview Image` → done; `/interrupt` and `/queue delete` both
  return 200 on the live server; per-step previews confirmed for flux2,
  krea2 and wan21.

### Media deletion events (detected at the proxy)

ComfyUI prunes old generations. The UI must not keep showing them, but it
must not hide files that still exist either — so the app never guesses by
age and never polls. The proxy is the sensor:

- `GET /media/{filename}` maps an upstream **404/410** to a **404** (a
  deletion must stay distinguishable from an outage, which stays 502) and
  broadcasts `{"deleted": [filename]}` over **`WS /ws/events`**. That
  socket is persistent for the page lifetime (unlike `/ws/progress`, which
  only exists while a job runs).
- The browser applies it with `dropMedia()` (gallery.js): registries,
  gallery N/M counter, pane ‹ › navigation, pane content and the 🕘 grid
  update together.
- Cold start (tab closed while the cleanup ran): the entries about to be
  painted are probed ON DEMAND — one HEAD per entry via
  `GET /api/media-exists` (~20 ms; `GET` + `Range: 0-0` only for servers
  that reject HEAD or answer something unexpected) — never in a periodic
  sweep. Confirmed misses go through the same `dropMedia()`. Transport
  failures, 401/403 and 5xx return `{"exists": true, "unknown": true}`: the
  UI keeps the entry, because "cannot ask" is not "deleted". Videos are
  cold-probed too (the same HEAD), so a missing MP4 is pruned from the video
  gallery, the sheet, the pane and the persisted registries.

Optional fast path — the cleanup task announces its deletions itself, which
avoids even the first 404:

```bash
curl -X POST http://app:8000/api/media-deleted \
     -H 'X-Media-Token: <MEDIA_DELETED_TOKEN>' \
     -H 'Content-Type: application/json' \
     -d '{"filenames": ["ComfyUI_00042_.png", "wan_00007.mp4"]}'
```

- `MEDIA_DELETED_TOKEN` (env, optional): when set, requests must carry the
  matching `X-Media-Token` header (401 otherwise). Unset = open hook.
- The body must be **`application/json`** (FastAPI answers 422 otherwise —
  a plain `curl -d` sends `form-urlencoded`). It may use `filenames` or
  `deleted`; 400 on malformed input, 413 above 500 names. Empty lists are
  no-ops.
- The handler broadcasts the same `{"deleted": [...]}` payload.

## 3. Workflow injection pattern (tools/)

Identical to the Open WebUI tools: load the JSON, resolve each node by its **unique `_meta.title`** and override `inputs`. The titles used are the same as in `../../open-webui-comfy-tools` (listed in the contract tables of §5).

The Generate builders share a common trunk through the `_inject_model_stack`,
`_inject_resolution`, `_inject_prompt`, `_inject_variability_conditioning` and
`_inject_loras` helpers in `tools/generate.py`; each builder keeps only the
technique-specific nodes (steps/scheduler/sampler/seed).

Workflow JSONs are copied from `../../open-webui-comfy-tools/<tool>/` into `workflows/` (unmodified unless documented).

## 4. Configuration model

No override layers: the app is single-user, so there is no admin/user
hierarchy and no "override system LoRAs" concept. Every value is direct
configuration:

- **Global settings** (🎨 dropdown + defaults): server URL (`COMFYUI_BASE_URL`), media base URL (`COMFYUI_MEDIA_BASE_URL`), theme, default LoRAs, default models.
- **Env-only**: `COMFYUI_API_KEY` (upstream auth) and `MEDIA_DELETED_TOKEN`
  (optional shared secret for the `POST /api/media-deleted` hook; not shown
  in the 🎨 menu).
- **Per-tab UI controls** (params pane + advanced modal): tool parameters.
- **Workflow default**: hardcoded values in the JSON.

Precedence: `UI control / global setting  >  workflow default`

## 5. Per-tab contracts (UI control → parameter → workflow node)

### 5.1 Generate 🖼️ — `smart_generate_image.json`

| UI control (FRONTEND) | Backend parameter | Workflow node (title) |
|---|---|---|
| Model family dropdown (Krea 2 / FLUX.2 Klein / Z-Image Turbo / Qwen Image 2.1 / MOSS Image) | `family` (zimage / krea2 / flux2 / qwen21 / moss) | `Load CLIP`, `Load VAE` (from the family config; MOSS uses its own graph) |
| Modal: **Model** — the family's checkpoints that are installed on ComfyUI | `base_model` (exact filename; `""` = family default) | `Load Diffusion Model` / the Qwen branch UNET + its `Custom Combo` index |
| Modal: **Text encoder** (MOSS Image only) | `text_encoder` (display name or exact file; `""` = family default) | `Custom Combo` (index 0/1) → `TwoWaySwitch` → the 9B `CLIPLoader` or the 4B one + `MOSSSmallerEncoderAdapter` |
| W/H readonly (auto) | `megapixel` + `aspect_ratio` (w:h) | `Flux Resolution Calc` |
| AR dropdown | `aspect_ratio` (w:h) | `Flux Resolution Calc` |
| 📐 MP stepper | `megapixel` (0.1–2.0) | `Flux Resolution Calc` |
| 👣 Steps (auto per family) | `steps` (1–50; 0 = family default; **ignored** by `fixed_steps` families, see below) | `Steps` (via `BasicScheduler`) |
| 🎚️ CFG (MOSS Image only) | `cfg` (0–8, step 0.05; `null`/omitted = 1.0) | `CFG Guider 1` / `CFG Guider 2` |
| 🌱 Seed + 🎲 | `seed` (0…2^64−1; 🎲 → random en cliente) | `RandomNoise` |
| LoRAs (advanced modal: `LoRA config (JSON)`) | `lora_config` | `Power Lora Loader (rgthree)` |
| Prompt (bottom bar) | `prompt` | `Prompt` → `CLIP Text Encode (Prompt)` |
| *(API/CLI only)* free-form model file | `model` (.safetensors; the GUI does not send it — it picks a family checkpoint instead) | `Load Diffusion Model` / the active Qwen branch |
| Modal: **Increase randomness** (Z-Image Turbo / Krea 2 / FLUX.2 / Qwen Image 2.1 / MOSS Image) | `variability` (bool) | selects `dit_var.json` (Z-Image/Krea 2) or `flux2_var.json` (FLUX.2) instead; Qwen Image 2.1 and MOSS Image always run their own file, where the toggle is a node input (see below) |

Other relevant nodes: `SamplerCustomAdvanced`, `KSamplerSelect`, `CFGGuider`, `Switch (SIGMAS)`, `VAE Decode`; output: `Random Preview Image`.

**Qwen Image 2.1** (`qwen21`) does NOT use `smart_generate_image.json`: both
modes run `workflows/qwen_image_21.json`, a single graph with TWO checkpoints
and an `Increase randomness` input. See "qwen_image_21 mapping" below.

**MOSS Image** (`moss`) also has its own graph,
`workflows/moss_t2i.json`. It carries four checkpoints and a selectable text
encoder, and the same file holds both modes (as with Qwen, the
`Increase randomness` toggle is a node input); `generate_image()` dispatches
it to `build_moss_workflow`. It is the only Generate family with a
user-selectable `cfg`, written to both CFG guiders.

**A family groups the checkpoints that can run its workflow**:
`FAMILY_CONFIGS[family]["base_models"]` maps a display name to the model file
(plus, for Qwen, the `Custom Combo` option), and `default_base_model` names the
one used when the request does not pick any. `resolve_base_model()` accepts
the display name or the file and rejects a file from another family, so a
checkpoint can never be injected into a workflow that cannot run it. The
derived views: `FAMILY_BASE_MODELS`, `DEFAULT_BASE_MODELS` and
`MODEL_CONFIGS["model"]` (the default checkpoint of each family).

**Exact membership, no name guessing.** `family_model_files(family)` is the
declared list and `installed_family_models(family, available)` intersects it
with what ComfyUI reports (`GET {COMFYUI_BASE_URL}/models/diffusion_models`),
returning `{models, default, missing}` — a file only belongs to a family if its
filename is declared for it, so `z_image_turbo_int8_convrot-v2` or `flux3_*` never leak
into another family. `GET /api/diffusion-models?family=<family>` exposes it
and is what fills the Generate ⚙️ "Model" dropdown; `missing` lists declared
files that are not installed, so the UI can warn instead of silently falling
back. The Generate tab sends `base_model` (exact file) together with its
`family`; `model` (a raw file) stays an API/CLI escape hatch.

**Text encoders.** MOSS Image is the only family with more than one encoder:
`FAMILY_CONFIGS["moss"]["text_encoders"]` maps a display name to its file and
the graph's `Custom Combo` index/choice; `default_text_encoder` is the one
used when the request leaves it empty. `resolve_text_encoder()` accepts the
display name or the file and rejects an encoder from another family. The
family-scoped endpoint adds `text_encoders` + `default_text_encoder` to its
payload (the other families' payload is unchanged), and the ⚙️ **Text
encoder** select shows those names.

| Family | Checkpoints (`base_models`) | Text encoder | VAE | vae_scale | cfg | steps | sampler | scheduler |
|---|---|---|---|---|---|---|---|---|
| Z-Image Turbo | `Z-Image Turbo` → z_image_turbo_int8_convrot | qwen3_4b_int8_convrot_fp16emixed | Z-Image_half_natural_vae | 16 | 1.0 | 9 | euler | simple |
| Krea 2 | `Krea 2` → krea2_turbo_mixed_nvfp4 | qwen3_vl_4b_mxfp8 | qwen_image_vae | 16 | 1.0 | 8 | euler | simple |
| FLUX.2 Klein | `FLUX.2 Klein` → flux-2-klein-9b-nvfp4 | qwen3_8b_nvfp4 | flux2-vae-small-bf16 | 16 | 1.0 | 6 | euler | (flux.2) |
| Qwen Image 2.1 | `Qwen Image 2.1` → qwen_image_2.1_turbo_int8_convrot (combo 0) · `Uncensored Omni` → qwen-image-2.1-step90000-INT8-ConvRot + omni turbo LoRA (combo 1) | qwen3_vl_8b_nvfp4 | texture_fix_vae_for_qwen_image_2.1_bf16 | 16 | 1.0 | **8 (fixed)** | euler | — |
| MOSS Image | `MOSS Image SFT` → moss_image_sft_int8_convrot (default) · `Dirty Moss V3` → Dirty-MossV3-INT8-convrot · `Jib Mix MOSS V3` → Jib_Mix_Moss_V3_B_00001_INT8_convrot · `Kromoss` → kromoss_int8_convrot_mixed | **selectable**: Qwen 3.5 4B + adapter (default) / Qwen 3.5 9B | flux2-vae-small-bf16 | 16 | **1.0 (UI 0–8)** | 8 | euler | simple |

**Optional — alternative text encoders (NOT integrated).** The server also
holds two `w4a8` variants of encoders this table already uses; neither is
wired up (no family declares them, so nothing in the UI offers them):

| Encoder in use | `w4a8` variant on the server | What integrating it needs |
|---|---|---|
| `qwen3_vl_8b_nvfp4` (Qwen Image 2.1, single fixed encoder) | `qwen3_vl_8b_w4a8.safetensors` | the family has no `text_encoders` map and neither `qwen_image_21.json` nor `qwen_image_21_edit.json` has a TE switch: either replace the file outright, or add a selector node to both graphs + the map |
| `qwen35_9b_nvfp4_mxfp8` (MOSS Image, "Qwen 3.5 9B" option) | `qwen35_9b_w4a8_gptq.safetensors` | the selector already exists, but `moss_t2i.json`'s `Custom Combo` has only two choices (`option3` is empty): needs a third `CLIPLoader` branch and a `combo_index: 2` entry |

Nothing else in `text_encoders/` is an alternative for this app: the
`Qwen3.5-9B/model.safetensors-0000N-of-00004` shards are the same 9B in HF
layout (not loadable by `CLIPLoader`), and
`ViT-L-14-TEXT-detail-improved-hiT-GmP-TE-only-HF` is an SDXL/SD3-style CLIP
that no family here uses. Tracked as item 3 in `docs/TODO.md`.

`steps` accepts **1–50** (`MIN_STEPS` / `MAX_STEPS`). The ceiling covers
undistilled checkpoints: FLUX.2 \[klein] Base is not step-distilled and BFL
recommends ~50 steps for it, while the distilled families here default to 6–9.
The GUI's `👣 Steps` stepper uses the same bounds (`MIN_GEN_STEPS` /
`MAX_GEN_STEPS` in `static/js/state.js`), so a value the user can pick reaches
the workflow unchanged.

**Exceptions — `fixed_steps`.** Qwen Image 2.1 pins its step count
(8, or 9 with `Increase randomness`) because the schedule depends on it: the
turbo branch's `ManualSigmas` list *is* the schedule and silently overrides
whatever number reaches the graph. `FAMILY_CONFIGS[...]["standard"]
["fixed_steps"]` (mirrored in `MODEL_CONFIGS` and in the frontend
`FAMILY_DEFAULTS.fixedSteps`) makes the GUI lock the 👣 stepper and the builder
discard the requested `steps`, so the UI never shows a value that will not run.

**Increase randomness (Z-Image Turbo / Krea 2 / FLUX.2 / Qwen Image 2.1 /
MOSS Image)**

When the advanced checkbox is on (and the family supports it), the request
builds a two-stage variability workflow instead of `smart_generate_image.json`
(`build_variability_workflow` in `tools/generate.py`):

- **Z-Image Turbo / Krea 2** → `workflows/dit_var.json`. The first step runs
  with `res_multistep` + `ModelSamplingAuraFlow` shift 3.0 while its prompt is
  suppressed for the first timestep slice (`ConditioningSetTimestepRange` +
  `ConditioningCombine`); the rest continues with `euler` + shift 3.0. Both
  stages **must** use the same shift: the two `KSamplerAdvanced` nodes split a
  single schedule, so different shifts leave stage 2 sampling a latent whose
  noise level does not match the sigma it assumes (shift 7 → 3 would feed the
  model a sigma 0.03 higher than expected, which shows up as colour mottling
  or noise). Shift 3.0 is Z-Image Turbo's native shift, so the AuraFlow nodes
  are effectively a no-op there — they stay as the single place to tune the
  schedule for Krea 2.
- **FLUX.2** → `workflows/flux2_var.json`. One `Flux2Scheduler` feeds
  `SplitSigmas(step=1)`: stage 1 takes the high sigmas (1 step,
  `res_multistep`, shift 3.0) and stage 2 the low sigmas (N-1 steps, `euler`,
  shift 3.0). Both stages use the same shift for the same reason as
  `dit_var.json` (a single sigma→timestep mapping across the split). Stage 2
  continues from stage 1's latent with `DisableNoise`, so
  it follows the same schedule without adding new noise. Stage 1 uses the
  timestep-gated conditioning exactly like `dit_var.json`.
- **Qwen Image 2.1 / Uncensored Omni** → `workflows/qwen_image_21.json`,
  the SAME file as their standard mode (the toggle is a `PrimitiveBoolean`
  input, not a different workflow). Stage 1 takes one step from the split
  schedule, stage 2 continues from its latent with `DisableNoise`; with the
  toggle off, `SplitSigmas(step=0)` leaves stage 1 with no step to run, so
  stage 2 samples the whole schedule from the empty latent.
- **MOSS Image** → `workflows/moss_t2i.json`, the SAME file as its standard
  mode and the same topology as Qwen's (a single `BasicScheduler` feeds
  `SplitSigmas`, the toggle drives the split step 0/1 plus the stage-2
  latent/noise switches). The difference is the step budget: this family's
  stepper is editable, so the request's `steps` is the TOTAL and the
  `Base steps` node receives `steps - 1`, which the graph's `Math Int (+1)`
  turns back into the requested count. `steps` below 2 is rejected (stage 1
  needs one step to run).

Removing the prompt's lock on the very first step makes the seed change the
image far more than the single-stage workflow. Per-family knobs
(`FAMILY_CONFIGS[family]["variability"]`; `VARIABILITY_CONFIGS` is the derived
view):

| Family | Workflow | Model / text encoder / VAE | default steps | threshold | divisible_by |
|---|---|---|---|---|---|
| Z-Image Turbo | `dit_var.json` | z_image_turbo_int8_convrot / qwen3_4b_int8_convrot_fp16emixed / Z-Image_half_natural_vae | 10 | 0.105 | 16 |
| Krea 2 | `dit_var.json` | krea2_turbo_mixed_nvfp4 / qwen3_vl_4b_mxfp8 / qwen_image_vae | 9 | 0.112 | 16 |
| FLUX.2 Klein | `flux2_var.json` | flux-2-klein-9b-nvfp4 / qwen3_8b_nvfp4 / flux2-vae-small-bf16 | 7 | 0.13 | 16 |
| Qwen Image 2.1 (both checkpoints) | `qwen_image_21.json` | turbo or Omni / qwen3_vl_8b_nvfp4 / texture_fix_vae_for_qwen_image_2.1_bf16 | 9 | 0.11 | 16 |
| MOSS Image (all checkpoints, either encoder) | `moss_t2i.json` | moss_image_sft_int8_convrot / dirty-moss-mxfp8-simple / kromoss_int8_convrot + qwen35_4b_int8_convrot (or qwen35_9b_nvfp4_mxfp8) / flux2-vae-small-bf16 | 9 | 0.11 | 16 |

Why 16: the official Krea-2 inference code aligns width/height to a multiple
of 16 (Qwen-Image VAE 8× × Krea-2 patch size 2), and FLUX.2 uses a 16× VAE
with `patch_size=1` (BFL/ComfyUI require multiples of 16). ComfyUI's Krea-2
template uses `multiple=8`, which works because the model pads odd latents
internally; this project aligns both the standard and variability paths to 16
to avoid that padding.

**dit_var mapping** (Z-Image Turbo / Krea 2):

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| Prompt | `prompt` | `Prompt here` |
| AR dropdown | `aspect_ratio` (w:h) | `Aspect ratio` (`StringConcatenate`) |
| MP stepper | `megapixel` (0.1–2.0) | `Flux Resolution Calc` |
| Steps (auto per family) | `steps` | `KSampler (Advanced) 1` **and** `2` (same value) |
| Seed + 🎲 | `seed` | `KSampler (Advanced) 1` **only** |
| LoRAs | `lora_config` | `Power Lora Loader (rgthree)` (feeds stage 2 only — deliberate) |
| Modal: **Model** | `base_model` | `Load Diffusion Model` (the GUI no longer sends `model`) |
| Modal: Initial conditioning | `initial_conditioning` | `Initial conditioning` (replaces the prompt conditioning for the first timestep slice; `""` keeps the original behaviour) |
| — (per family) | — | `ConditioningTimestepThreshold` (`90:93`): 0.105 (Z-Image) / 0.112 (Krea 2) |
| — (fixed in JSON) | — | `KSampler (Advanced) 2` seed: ComfyUI ignores `noise_seed` with `add_noise: disable`, so it stays 0 |

**flux2_var mapping** (FLUX.2 Klein):

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| Prompt | `prompt` | `Prompt here` |
| AR dropdown | `aspect_ratio` (w:h) | `Aspect ratio` (`StringConcatenate`) |
| MP stepper | `megapixel` (0.1–2.0) | `Flux Resolution Calc` |
| Steps (total) | `steps` | `Flux2Scheduler` (the graph splits it 1 + N-1 via `SplitSigmas step=1`) |
| Seed + 🎲 | `seed` | `RandomNoise` (stage 1; stage 2 uses `DisableNoise`) |
| LoRAs | `lora_config` | `Power Lora Loader (rgthree)` (feeds stage 2 only — deliberate) |
| Modal: **Model** | `base_model` | `Load Diffusion Model` (the GUI no longer sends `model`) |
| Modal: Initial conditioning | `initial_conditioning` | `Initial conditioning` (used by stage 1) |
| — (per family) | — | `ConditioningTimestepThreshold`: 0.13 |

**qwen_image_21 mapping** (Qwen Image 2.1 + Uncensored Omni, both modes):

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| Model dropdown | `family` (qwen21) | `Load CLIP` / `Load VAE` |
| Modal: **Model** (`qwen_image_2.1_turbo_int8_convrot.safetensors` / `qwen-image-2.1-step90000-INT8-ConvRot.safetensors`) | `base_model` (exact filename) | `Custom Combo` (index 0/1) → `Qwen 2.1 / Chatrlabs Omni (model)` (model switch) **and** `Qwen 2.1 / Chatrlabs Omni (sigmas)` (sigma switch) |
| Prompt | `prompt` | `Prompt` (primitive) → `Text Encode Qwen Image 2.1` |
| AR dropdown | `aspect_ratio` (w:h) | `Aspect ratio` (`StringConcatenate` → `custom_aspect_ratio`, `custom_ratio: true`) |
| MP stepper | `megapixel` (0.1–2.0) | `Flux Resolution Calc` → `Empty Latent Image` |
| Steps | **ignored** (`fixed_steps`) | `Base steps` = 8 always; the toggle's `Math Int (+1)` derives 9 for the Omni sigma node. The turbo branch's sigmas come from `ManualSigmas` and ignore it |
| Seed + 🎲 | `seed` | `RandomNoise` (shared by both stages) |
| LoRAs | `lora_config` | `Power Lora Loader (rgthree)` (feeds stage 2 only — deliberate, same as the other variability workflows) |
| *(API/CLI only)* free-form model file | `model` | the ACTIVE branch only: `Qwen Image 2.1 Model` or `Chatrlabs Omni Model` |
| Modal: Increase randomness | `variability` | `Increase randomness` (`593`) → split step 0/1, `ManualSigmas` pair, Omni step count, stage-2 latent and stage-2 noise |
| Modal: Initial conditioning | `initial_conditioning` | `Initial conditioning` (same timestep-gated `ConditioningCombine` as `dit_var.json`) |
| — (per family) | — | `ConditioningTimestepThreshold`: 0.11 |
| — (per checkpoint) | — | `Custom Combo` index/choice from `base_models[name]`; the Omni branch's turbo LoRA (`Load LoRA`) stays wired |

Both routing switches are **`ImpactSwitch`** (Impact Pack, `GeneralSwitch`),
not `TwoWaySwitch`: every `inputN` is declared `lazy` and `check_lazy_status`
returns only the selected one, so with Qwen Image 2.1 the Omni checkpoint and
its `omni-turbo-8step` LoRA are never loaded (and vice versa).
`sel_mode: false` (select_on_execution) is what makes the choice dynamic at
run time. Laziness saves VRAM/time only: ComfyUI still validates every node of
the prompt, so both declared checkpoints and the LoRA must exist on the
server.

FLUX.2 writes the seed to `RandomNoise.noise_seed` and preserves the full
uint64 range. Every tool preserves the max of its target node (uint64 for
RandomNoise/KSampler, `2^50` for EasySeed, uint32 for SeedVR2). Stage 2 uses
`DisableNoise`, so it has no seed of its own.

**moss_t2i mapping** (MOSS Image — both modes, like Qwen):

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| Model dropdown | `family` (moss) | `Load VAE` / `Qwen 3.5 9B model` / `Qwen 3.5 4B model` |
| Modal: **Model** | `base_model` (exact filename) | `Load Diffusion Model` |
| Modal: **Text encoder** | `text_encoder` (name or file) | `Custom Combo` (index/choice) → `Math Int (+1)` → `Qwen 3.5 selector` (`TwoWaySwitch`) |
| Prompt | `prompt` | `Input prompt` (primitive) → `Positive Prompt` / `Negative Prompt` |
| AR dropdown | `aspect_ratio` (w:h) | `Aspect ratio` (`StringConcatenate` → `custom_aspect_ratio`) |
| MP stepper | `megapixel` (0.1–2.0) | `Flux Resolution Calc` → `Empty Flux 2 Latent` |
| 👣 Steps | `steps` (1–50; 0 = 8) | `Base steps` (primitive). With variability on, the request is the TOTAL and the node gets `steps - 1`: the `Steps selector` picks between `Base steps` and its `Math Int (+1)` |
| 🎚️ CFG | `cfg` (0–8, step 0.05; `null` = 1.0) | `CFG Guider 1` and `CFG Guider 2` (both stages) |
| Seed + 🎲 | `seed` (uint64) | `RandomNoise` (shared by both stages) |
| LoRAs | `lora_config` | `Power Lora Loader (rgthree)` (its `moss/` directory is the LoRA filter; it feeds stage 2 only). The UI splits the editor into step-distillation (DMD2 default) and regular LoRAs but merges both into this same array |
| Modal: Increase randomness | `variability` | `Increase randomness` (`662`) → `Initial step selector` (split step 0/1), `Steps selector`, `Second sampler latent selector`, `Second sampler noise selector` (`DisableNoise`) |
| Modal: Initial conditioning | `initial_conditioning` | `Initial conditioning` (same timestep-gated `ConditioningCombine` as the other variability graphs) |
| — (per family) | — | `ConditioningTimestepThreshold`: 0.11 |
| *(API/CLI only)* free-form model file | `model` | `Load Diffusion Model` |
| — (fixed in JSON) | — | euler/simple, `SkipLayerGuidanceDiTSimple` (stage 1 only); the negative prompt stays in the graph and is zeroed by `Conditioning Zero Out` |

Unlike Qwen's `ImpactSwitch`, the text-encoder selector is a `TwoWaySwitch`:
ComfyUI evaluates both inputs, so whichever encoder is selected, both CLIP
files must exist on the server (they are the same family assets). The TE
loaders keep distinct titles so the builder can address each branch; both
encoders are Qwen 3.5, so the 4B one is titled `Qwen 3.5 4B model` (the older
`Qwen 3 4B model` spelling is still accepted as an alias by
`resolve_moss_workflow()`).

The sampler/scheduler/shift/cfg and the model routing (stage 1 uses the raw
UNET, stage 2 the LoRA-adjusted one) are **fixed by the technique** and are
never overridden. `variability` for a family without a two-stage technique is
rejected (`400`).

### 5.2 Edit ✏️ — `edit_image.json` (FLUX.2) / `qwen_image_21_edit.json` (Qwen 2.1)

Two families run through `POST /api/edit`:

| Model dropdown | `family` | Workflow |
|---|---|---|
| FLUX.2 Klein | `flux2` (default) | `edit_image.json` |
| Qwen Image 2.1 | `qwen21` | `qwen_image_21_edit.json` |

| UI control (FRONTEND) | Backend parameter | Workflow node (title) |
|---|---|---|
| Model dropdown | `family` (flux2 / qwen21) | workflow selection + family model stack |
| Modal: **Model** | `base_model` (exact checkpoint file of the family; `""` = default) | `Load Diffusion Model` (FLUX.2) / the Qwen branch UNET + `Custom Combo` |
| 📁 Upload / 🔗 previous / URL field | `image` (filename or URL) | `Load Image (URL/Path)` |
| 🖌️ Edit / 🩹 Restore (buttons) | `mode` ("edit" / "restore") | restore: the backend only sets `Restore mode`; the graph adds its own restore prompt AND its restore LoRA — `Restore LoRA`, a dedicated `Power Lora Loader` whose single slot holds `flux2/Flux2-Klein-Image-RestoreV1.safetensors` (strength 1), picked by `Model selector` before the user's own `Power Lora Loader`. Using a Power Lora Loader (dynamic slots) rather than `LoraLoaderModelOnly` matters: a stale/mis-pathed name can never fail PROMPT validation, and the value is not enum-checked against the server list |
| 👣 Steps | `steps` (1–15, default 6) | `Flux2Scheduler` |
| 🌱 Seed + 🎲 | `seed` (0…2^64−1; 🎲 → random en cliente) | `RandomNoise` |
| 🎨 Color match | `color_match` (0–1; Edit default 0.25, Restore forces 0; 0 = off; step 0.01) | `Color Match` → `strength` |
| Modal: LoRA config | `lora_config` | `Power Lora Loader (rgthree)` |
| Prompt (bottom bar; optional in restore) | `prompt` | `Prompt` (primitive, injected verbatim, stripped) → `Prompt selector` → `CLIP Text Encode (Positive Prompt)`. No header, no scaffolding (same approach as the Qwen family) |
| 🩹 Restore composition (in the graph) | `mode` → `Restore mode` | `Restore prompt` constant + `StringConcatenate` (delimiter = a real blank line) + `Prompt selector`: edit passes `Prompt` through, restore yields `Restore prompt` + `"\n\n"` + prompt. The same boolean drives `Model selector`, which inserts the graph's `Restore LoRA` |

**UI behaviour**: pressing 🩹 Restore sends `color_match = 0` (Restore does
not use ColorMatch for now); changing an Extend padding with at least one
edge > 0 sets it to 0.5. The stepper advances 0.01 per click and accelerates
while held (0.01 → 0.05 → 0.1).

Sampling uses the **FLUX.2 guidance stack** (replacing the generic `KSampler`): `SamplerCustomAdvanced` + `Flux2Scheduler` (steps) + `CFGGuider` (cfg 1) + `KSamplerSelect` (euler) + `RandomNoise` (seed). The negative conditioning is the `ConditioningZeroOut` of the positive `ReferenceLatent` (no separate negative ReferenceLatent). The result goes **`VAE Decode` → `Color Match` → `Random Preview Image`**: `Color Match` uses the **original source** as `image_ref` and the decoded result as `image_target` (`method: mkl`, `strength` = `color_match`, `multithread: true`). The node ships at `strength 0.0` (a no-op) so API clients that omit `color_match` keep the previous visual behaviour; the UI sends 0.25 by default for Edit and 0 for Restore; for Extend it starts at the Edit default (0.25) but is forced to 0.5 whenever a padding changes. `strength 0` returns the decoded image unchanged. **Tuning note (Restore, API only)**: the UI disables it for Restore; if an API client enables it, a high strength also preserves the source's colour cast — which may be the degradation being repaired — so validate with faded/low-quality inputs. The previous `Upscale Image (using Model)` / `Load Upscale Model` (1xSkinContrast) stage was removed, so the result is no longer upscaled/skin-contrasted.

Other nodes: `Load Diffusion Model` (flux-2-klein), `Load VAE`, `VAE Encode/Decode`, `ReferenceLatent` (this is what anchors identity/composition — the conditioning is `ReferenceLatent` + the VAE-encoded source, and the sampler starts from an empty latent at the **scaled** source size), `Empty Flux 2 Latent`, `ImageScaleToTotalPixels` (source clamped to ~1 MP on the 16 px grid; unconditional, so small sources are upscaled too), `GetImage_(Width&Height) _O` (feeds `Flux2Scheduler`), `ConditioningZeroOut`, `ColorMatch`; output: `Random Preview Image`.

**✅ Seed supported**: the reference `edit_image/tool.py` exposes `seed` since v1.6 (UserValve, -1 = random, ≥0 = fixed, injected into `RandomNoise.noise_seed`).

**qwen_image_21_edit.json mapping** (Qwen Image 2.1, `family="qwen21"`):

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| 📁 Upload / 🔗 previous / URL field | `image` | `Load Image (URL/Path)` → `ImageScaleToTotalPixels` (`megapixels: 1`, `resolution_steps: 16`) → `TextEncodeQwenImage21.images.image_1` |
| Prompt | `prompt` | `Prompt` (primitive, injected verbatim) → `Text Encode Qwen Image 2.1.prompt`. No header, no scaffolding and nothing appended (no identity/preservation text). The encoder's `negative_prompt` is zeroed by `Conditioning Zero Out`, so no negative is injected |
| 🌱 Seed + 🎲 | `seed` | `RandomNoise` |
| Modal: Model | `base_model` (exact file) | `Custom Combo` index 0/1 → `Qwen 2.1 / Chatrlabs Omni (model)` (turbo UNET, or the step90000 finetune + its `omni-turbo-8step` LoRA) **and** `Qwen 2.1 / Chatrlabs Omni (sigmas)` (fixed `ManualSigmas` vs computed `Qwen21Sigmas`) |
| Modal: LoRA config | `lora_config` | `Power Lora Loader (rgthree)` (before the cache, so it applies to the single sampler) |
| 🩹 Restore | `mode="restore"` | **composed in the graph**: `Restore prompt` constant + `StringConcatenate` (delimiter = real blank line) + `Restore mode` (boolean) + `Prompt selector` choose between the plain prompt and `Restore prompt` + `"\n\n"` + prompt. The same boolean drives `Model selector`, which inserts `Restore LoRA` — a dedicated `Power Lora Loader` with a single slot (`qwen21/qwen-image-2.1-restore.safetensors`, strength 1) — before the user's `Power Lora Loader` slots. The backend only writes `Prompt` and flips `Restore mode` — it injects no text and no LoRA |
| 👣 Steps | **ignored** (stepper locked in the UI) | the schedules are the technique: `ManualSigmas` (8 steps) / `Qwen21Sigmas.steps = 8`; never overridden |
| 🎨 Color match | **not sent** (control disabled) | the graph has no `ColorMatch` node |
| 🧩 Extend (outpaint) | — | **not available** for this family (button + ⛶ chip disabled) |

The source image is scaled to ~1 MP before the encoder (`ImageScaleToTotalPixels`,
`megapixels: 1`, `resolution_steps: 16`), so the run happens at that size
instead of the input resolution. The node is **unconditional**: a source
below 1 MP is upscaled and a larger one downscaled (aspect ratio preserved,
width/height on the family's 16 px grid); it is a VRAM budget clamp, not an
"only if larger" rule.

The two routing switches are **`ImpactSwitch`** (Impact Pack,
`GeneralSwitch`), not `TwoWaySwitch`: their inputs are lazy, so only the
selected checkpoint (and, in Restore, the restore LoRA) is evaluated.

The workflow ships `qwen_image_2.1_vae_bf16.safetensors`; the builder always
overrides it with the family VAE
(`texture_fix_vae_for_qwen_image_2.1_bf16.safetensors`). `restore` is composed
entirely by the graph (its own sentence + blank line, and its own restore LoRA),
and `meta["restore_lora"]` is `True` in restore mode for both families — it
reports that the graph-side restore LoRA is in play, not that the backend added
one.

### 5.2.1 Extend 🧩 — `extend_image.json`

`POST /api/edit` with `mode="extend"` dispatches to `tools/extend.py` instead
of the Edit builder. It uses the **same FLUX.2 Klein 9B stack** as Edit and
ignores the Edit tab's `family`/`base_model` selectors: outpaint is FLUX.2-only
(the UI disables it for the Qwen family) and has no tab of its own.

| UI control (FRONTEND) | Backend parameter | Workflow node (title) |
|---|---|---|
| 📁 Upload / 🔗 previous / URL field | `image` (filename or URL) | `Load Image (URL/Path)` |
| ⛶ chip: ⬆️ Top | `top` (0–1024 px) | `Pad Image for Outpainting` → `top` |
| ⛶ chip: ⬇️ Bottom | `bottom` (0–1024 px) | `Pad Image for Outpainting` → `bottom` |
| ⛶ chip: ⬅️ Left | `left` (0–1024 px) | `Pad Image for Outpainting` → `left` |
| ⛶ chip: ➡️ Right | `right` (0–1024 px) | `Pad Image for Outpainting` → `right` |
| ⛶ chip: 🪶 Feathering | `feathering` (0–256, default 40) | `Pad Image for Outpainting` → `feathering` |
| Prompt (bottom bar; optional) | `prompt` | `Prompt` (`StringConcatenate`); appends after the built-in `"remove the green part"` |
| 👣 Steps | `steps` (1–15, default 6) | `Flux2Scheduler` |
| 🌱 Seed + 🎲 | `seed` (0…2^64−1) | `RandomNoise` |
| 🎨 Color match | `color_match` (0–1; initial 0.25 — the Edit default —, auto-set to 0.5 when a padding changes; 0 = off; step 0.01) | `Color Match` → `strength` |
| Modal: LoRA config | `lora_config` | `Power Lora Loader (rgthree)` |

Validation: all four paddings are integers in `[0, 1024]`; at least one edge
must be greater than 0; feathering is an integer in `[0, 256]`; `steps` uses
the same `[1, 15]` range as Edit; `color_match` is a float in `[0, 1]`
(0 = off).

**Workflow path**: the source is scaled to 1.5 MP, padded (`ImagePadForOutpaint`),
masked green (`DrawMaskOnImage`), scaled to the ~1 MP working size, encoded
and sampled with the FLUX.2 guidance stack. `ColorMatch` restores the source
coloring (`strength` comes from `color_match`; the workflow default is 0.5 —
the UI auto-sets it to 0.5 when a padding changes, so 0.5 is also the normal
UI value once the canvas is extended). The padding values are pixels
of the **1.5 MP working canvas**, not of the original image.

**Output size (automatic)**: when the source is larger than 1 MP, the
workflow measures the original, pre-padding and padded sizes and adds a final
`ImageScale` (`lanczos`) that restores the **source pixel density on the
extended canvas**:

```
target_width  = original_width  * padded_width  / pre_pad_width
target_height = original_height * padded_height / pre_pad_height
```

The branch is selected with `ImpactCompare` + `easy imageSwitch`; sources
≤ 1 MP keep the existing ~1 MP output. Final sides are clamped to 16384 px.

Other nodes: `ImageScaleToTotalPixels` (two clamps: the 1.5 MP pre-pad
working image and the 1 MP reference canvas, both on the 16 px grid),
`GetImageSize`, `EmptyFlux2LatentImage`, `VAE Encode/Decode`, `ReferenceLatent`,
`ConditioningZeroOut`, `SamplerCustomAdvanced`, `CFGGuider`, `KSamplerSelect`,
`ColorMatch`; output: `Random Preview Image`.

### 5.2.2 Crop — `crop_image.json`

Crop is a **deterministic pixel operation**, not a generative one. It uses
the same `Load Image (URL/Path)` source handling as the other tools, but its
workflow is only:

```text
Load Image (URL/Path) -> ImageCrop -> Random Preview Image
```

There is no model, sampler, scheduler, seed, LoRA or ColorMatch. The output
goes through the usual `Random Preview Image` node, so `/media`, the
galleries, source history and the deletion events work unchanged.

`POST /api/edit` with `mode="crop"` dispatches to `tools/crop.py` **before**
the edit seed/LoRA/color validation, so those fields are not required (and
are ignored if sent):

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| Image currently shown in the Edit pane | `image` (filename or URL) | `Load Image (URL/Path)` |
| Crop rectangle | `x`, `y` (0–16384) | `Crop Image` → `x`, `y` |
| Crop rectangle | `width`, `height` (1–16384) | `Crop Image` → `width`, `height` |

Example:

```json
POST /api/edit
{"mode": "crop", "image": "source.png", "x": 100, "y": 50, "width": 640, "height": 480}
```

Response: `{url, display, filename, type}` (no `seed`). Errors (invalid
types/ranges) are `400`.

**Validation**: `tools/crop.py` validates the four integers and their
ranges. It cannot know the source dimensions without downloading it, so the
UI clamps the rectangle to the loaded image; `ImageCrop` itself clamps `x`/`y`
to the image and may return a smaller image if `width`/`height` overflow.

**UI behavior** (`static/js/crop.js`): the crop button lives on the output
pane, next to ⛶ — not in the prompt action row. It opens the crop editor on
the image currently shown (active compare side, or the source preview/field).
Desktop (`≥1024px`) renders the editor inline inside the pane; the stacked /
vertical layout (`<1024px`) turns the same overlay into a fullscreen dialog
(fixed positioning + safe-area padding, larger touch targets). The editor
keeps the selection in source pixels, supports dragging the corners, moving
the box, aspect presets (`Keep`, `Free`, `1:1`; `Keep` uses the image's own
ratio and also resets to the full frame), keyboard
nudging, `Esc`/`Enter`, double-click-to-apply inside the selection and
click-outside-the-image-to-cancel. The bottom strip holds the live
dimensions/ratio, the presets centered and Cancel/Apply right-aligned; there
is no top title. The ratio is the nearest typical one, prefixed with `~`
unless it is exact (`~2:3` vs `1:1`). Applying submits the crop, closes the editor and
shows the usual `Original / Cropped` compare toggle; the result is appended
as `kind="crop"` with the `cropped` badge and recovered through the normal
Edit job marker.

`ImageCrop` is a core ComfyUI node (present in the validated 0.27.0 server);
`dev/check_env.py` and the environment check should verify `/object_info/ImageCrop`
when the server is upgraded.

### 5.2.3 Adjust — `adjust_image.json`

A deterministic post-process: **one** custom node applies brightness,
contrast and saturation in a single ComfyUI execution. There is no model,
sampler, seed or LoRA.

```text
Load Image (URL/Path) -> LayerColor: Brightness & Contrast -> Random Preview Image
```

`POST /api/edit` with `mode="adjust"` dispatches to `tools/adjust.py` before
the edit seed/LoRA/color validation:

| UI control | Backend parameter | Workflow node (title) |
|---|---|---|
| Image currently shown in the Edit pane | `image` (filename or URL) | `Load Image (URL/Path)` |
| Brightness slider | `brightness` (0–3, 1 = neutral) | `Adjust Color` → `brightness` |
| Contrast slider | `contrast` (0–3, 1 = neutral) | `Adjust Color` → `contrast` |
| Saturation slider | `saturation` (0–3, 1 = neutral) | `Adjust Color` → `saturation` |

The UI uses relative percent (`-100…+100`, 0 = neutral) and converts with
`factor = 1 + percent / 100`; the API accepts the factors directly. All three
values are sent in **one** request, injected into the same node and produce
one job/one result. Missing fields default to `1.0`.

**Node behaviour**: `LayerColor: Brightness & Contrast` (from
**ComfyUI_LayerStyle**) applies `brightness` → `contrast` → `saturation`,
using PIL `ImageEnhance` internally. Saturation is the PIL `Color` blend
between the grayscale version and the original: `0` = grayscale, `1` =
unchanged, `>1` = stronger; it preserves luminance and clips at the channel
limits. The node preserves alpha.

**UI behaviour** (`static/js/adjust.js`): the adjust button lives on the
output pane next to Crop/⛶, not in the prompt action row. It opens on the
image currently shown. Desktop renders the panel inline; the stacked layout
(`<1024px`) turns it into a fullscreen dialog. All controls are in the bottom
strip (sliders left, Reset/Cancel/Apply column right) with no top title.
Sliders (`-100…+100 %`, labelled with compact symbols and accessible
aria-labels) update a CSS preview (`brightness() contrast() saturate()`, same order as the node) and
`Apply` is disabled at the neutral `0/0/0`. The CSS preview is close
but not pixel-identical to PIL; the final result comes from ComfyUI. Apply
submits the three factors, closes the panel and shows the usual
`Original / Adjusted` compare toggle; the result is appended as
`kind="adjust"` with the `adjusted` badge and recovered through the normal
Edit job marker. The workflow requires the `LayerColor` node; `check_env`
reports it missing on environments that do not have the pack.

### 5.3 Upscale 🔍 — `seedvr2_upscale.json`

| UI control (FRONTEND) | Backend parameter | Workflow node (title) |
|---|---|---|
| 📁 Upload / 🔗 previous / URL field | `image` (filename or URL) | `Load Image (URL/Path)` |
| 🌱 Seed + 🎲 | `seed` (0…2^32−1; 🎲 → random en cliente) | `SeedVR2 Video Upscaler (v2.5.24)` |
| — (no control) | `resolution` 2048 | `SeedVR2 Video Upscaler` |
| — (no control) | `color_correction` "lab" | `SeedVR2 Video Upscaler` |
| — (no control) | `blend_factor` 0.15 | `Image Blend` |

Other nodes: `SeedVR2 (Down)Load DiT Model` → **`SeedVR2LoadDiTModel`**, `SeedVR2 (Down)Load VAE Model` → **`SeedVR2LoadVAEModel`**, `SeedVR2 Video Upscaler (v2.5.24)` → **`SeedVR2VideoUpscaler`** (exact names confirmed on the dev server; `dev/check_env.py` validates them); output: `Random Preview Image`.

**⚠️ Note vs the old design** (resolved decisions):
- `upscale_image/tool.py` exposes `seed` since v1.4 (UserValve, -1 = random, ≥0 = fixed, injected into `SeedVR2 Video Upscaler`).
- Resolution / blend / color correction stay **fixed in the workflow** (2048, 0.15, "lab") — not exposed in the UI. Decision: keep them as workflow defaults.
- No advanced modal: there are no tool-level advanced fields (the media base URL is a global setting, see §7).

### 5.4 Video 🎬 — `generate_video_multi.json` / `generate_video_wan22.json`

Wan 2.1 uses a single 4-segment chain (`generate_video_multi.json`). The
nominal duration selects how many fragments are executed: **5 s → 1**, **10 s
→ 2**, **15 s → 3**, **20 s → 4**. The final output switch is lazy, so only
the selected segments run. Wan 2.2 keeps the dual high/low workflow.

The CLIP-vision conditioning has an optional identity blend, **off by
default**. When off, all four segments use the original image's CLIP vision.
When on, S1 still uses the original image and S2–S4 blend the previous
segment's last frame (anchor) with the original image through
`WanVideoClipVisionEncode` (`combine_embeds = "sum"`). The project custom
node `WanClipEmbedsToCore` converts the resulting `WANVIDIMAGE_CLIPEMBEDS`
into the core `CLIP_VISION_OUTPUT` expected by `WanImageToVideo`, copying
`clip_embeds` to `penultimate_hidden_states`. `clip_blend` toggles the
feature and `clip_blend_weight` (0..1) is the original-image influence: the
workflow sets `anchor clip strength = 1 - weight` and
`original clip strength = weight`. Only the CLIP-vision node from
WanVideoWrapper is used; the diffusion model still loads through the core
`UNETLoader` / `KSamplerAdvanced` path, so the nvfp4 checkpoint remains
compatible.

| UI control (FRONTEND) | Backend parameter | Workflow node (title) |
|---|---|---|
| Model dropdown (Wan 2.1 / 2.2) | `model_version` (wan21 / wan22) | workflow file selection |
| 📁 Upload / 🔗 previous / URL field | `image` (filename or URL) | `Load Image (URL/Path)` |
| ⏳ Duration (5/10/15/20 s) | `duration` | `duration index (0=5s 1=10s 2=15s 3=20s)` |
| 🎞️ Frames per fragment (81–161, 4n+1) | `frames` | `S1 / I2V` … `S4 / I2V` (`length`) + anchor/tail `ImageFromBatch` |
| 🔀 Crossfade (1–16 frames) | `crossfade` | every `CrossFadeImages` (`transition_start_index=-N`, `transitioning_frames=N`) + `black pad` (`batch_size=N`) |
| 🌑 Through black | `seam_mode` (`dissolve` / `black`) | `seam mode (dip to black)` |
| 👣 Steps (4–10) | `steps` | `S1 / sampler` … `S4 / sampler` (wan22: HIGH/LOW) |
| 🌱 Seed + 🎲 | `seed` (0…2^50; 🎲 → random en cliente) | single `Seed` node shared by all four KSamplers (wan22: `EasySeed`) |
| Prompt fields | `prompts` (1/2/3/4 strings) | `P1` … `P4` |
| Negative Prompt (extra) | `negative_prompt` | `Negative Prompt` (concatenated with `Default Wan negative prompt`) |
| 🧬 Identity blend | `clip_blend` (bool, default false) | `clip blend (0=off 1=on)` + `S2/S3/S4 clip vision switch` |
| 🧬 Identity weight | `clip_blend_weight` (0..1, default 0.5) | `anchor clip strength` = 1-w; `original clip strength` = w |
| Modal: Diffusion model (JSON) | `diffusion` (object wan21 / array wan22 with `path`) | `Load Diffusion Model`(s) per `path` (high/low) |
| Modal: LoRA config (JSON) | `lora_config` (supports `path` high/low) | `Power Lora Loader (rgthree)` (filtered per path) |

Other nodes: `CLIPLoader (GGUF)`, `WanVideoNAG` ("NAG HIGH"),
`ModelSamplingSD3`, `SageAttention`, `WanVideoClipVisionEncode`
(anchor + original blend), `Wan Clip Embeds → Core CLIP Vision` (project
custom node), `VAE Decode`, `Frame Interpolate`, `RTX Video Super
Resolution`; output: `Output MP4` (VHS_VideoCombine). Wan 2.2 adds the dual
high/low path (two `Load Diffusion Model`, two `KSampler`, model sampling
shifts).

Wan 2.1 requires the project custom node `custom_nodes/wan_clip_bridge`
(`WanClipEmbedsToCore`) installed in ComfyUI's `custom_nodes` directory and a
ComfyUI restart. The node is required to load the workflow even when the
blend is off, because it is part of the graph. Without it the workflow reports
a missing node; without WanVideoWrapper's `WanVideoClipVisionEncode` the
blend path cannot be produced. The backend writes `clip blend (0=off 1=on)`
and the two `PrimitiveFloat` strengths from `clip_blend` /
`clip_blend_weight`.

**Model config**:
- **Wan 2.1 multi**: `Wan2.1-I2V-14B-480P-StepDistill-CfgDistill-Lightx2v-nvfp4.safetensors`, euler / simple, steps 4 (default), cfg 1.0, shift 3, NAG 11 / 0.25 / 2.5, `umt5-xxl-encoder-Q6_K.gguf`, `wan_2.1_vae.safetensors`.
- **Wan 2.2**: dual high/low path — `Wan2.2-I2V-A14B-Moe-Distill-Lightx2v-{high,low}-nvfp4.safetensors`; high: heun, start 0 / end 2, add noise; low: euler, start 2 / end 10000, no noise.

**Frames guardrail**: `_MIN_FRAMES=81`, `_MAX_FRAMES=161`, only 4n+1 valid;
snap to the **nearest** 4n+1 (`_common.snap_frames`, mirrored by
`snapVideoFrames` in the frontend). **Steps guardrail**: 4–10; Wan 2.2 rounds
odd→even. **Crossfade guardrail**: 1–16 frames and smaller than `frames`.

**Seed**: Wan 2.1 has ONE `Seed` node feeding all four KSamplers. The frontend
only chooses random (🎲) or a fixed user seed; no per-segment seeds are
derived. Wan 2.2 keeps its single `EasySeed`.

**Duration math** (frames per fragment `N`, crossfade `C`, fragments `K`):
- Dissolve: `raw_total = N + (K-1) × (N-C)`.
- Through black: `raw_total = K × N`.
- Output seconds = `raw_total / 16` (RIFE ×3 at 48 fps).

### 5.5 Face swap 👨🏻 — `face_swap.json`

Own workflow (not imported from `../../open-webui-comfy-tools`). The
head-swap logic (face segmentation → mask → crop → alpha → reference
latents) is fixed inside the JSON; the tool injects the two sources, the
sampling parameters (steps, CFG, seed, ColorMatch strength), the optional
extra prompt and the dedicated head-swap LoRA.

| UI control (FRONTEND) | Backend parameter | Workflow node (title) |
|---|---|---|
| 🖼️ Base image (upload / 🔗 / URL) | `image` (filename or URL) | `Load Image (URL/Path)` |
| 👨🏻 Face image (upload / URL) | `face` (filename or URL) | `Face Reference` |
| Prompt (optional) | `prompt` (appended after the built-in head-swap instructions) | `Prompt` → `Concat Prompt (Positive)` (StringConcatenate) |
| 🎚️ CFG (guidance) | `cfg` (0–8, step 0.1; 0 = no guidance) | `CFG Guider` |
| 👣 Steps | `steps` (1–15, default 6) | `Flux2Scheduler` |
| 🌱 Seed + 🎲 | `seed` (0…2^64−1; 🎲 → random en cliente) | `RandomNoise` |
| 🎨 Color match | `color_match` (0–1, UI default 0; 0 = off; step 0.01) | `Color Match` → `strength` |
| — (runtime) | dedicated head-swap LoRA | `Load LoRA` (name resolved against `GET /models/loras`) |

The swapped result goes **`VAE Decode` → `Color Match` → `Random Preview
Image`**, with the **base image** as `image_ref` and the decoded swap as
`image_target` (`mkl`). The node ships at `strength 0.0` (no-op) for API
clients that omit `color_match`; the UI sends 0 by default. **Tuning note**:
a full match can pull the new face's skin tone toward the base's average —
use a moderate value when the two pictures have very different lighting or
skin tones.

The workflow ends in TWO preview outputs — the swapped result (`Random
Preview Image`) and the extracted-face crop (`Random Preview Image
(face)`). Because the crop node runs BEFORE the sampler, the backend can
record its image early (see §2) and return it as `face_preview` on
`POST /api/face-swap` and `/api/last-result`.

### 5.6 Seed handling 🔢 — per-workflow

Each workflow stores the seed in a different node. The builders call
`_common.resolve_seed(seed, max_value=...)` with the max accepted by that
node, so a manually entered seed is never clamped more than necessary
(`seed == -1` generates a random value inside the same range). The API
resolves `-1`/the clamp before calling the tool and returns the exact injected
seed as a string (JSON numbers would lose precision in the browser).

| Workflow | Seed node (title) | Parameter | Max |
|---|---|---|---|
| `smart_generate_image.json` | `RandomNoise` | `noise_seed` | uint64 (`2^64−1`) |
| `dit_var.json` | `KSampler (Advanced) 1` | `noise_seed` | uint64 |
| `qwen_image_21.json` | `RandomNoise` | `noise_seed` | uint64 |
| `flux2_var.json` | `RandomNoise` | `noise_seed` | uint64 |
| `edit_image.json` | `RandomNoise` | `noise_seed` | uint64 |
| `qwen_image_21_edit.json` | `RandomNoise` | `noise_seed` | uint64 |
| `face_swap.json` | `RandomNoise` | `noise_seed` | uint64 |
| `generate_video_multi.json` / `generate_video_wan22.json` | `Seed` / `EasySeed` | `seed` | `2^50` (`1125899906842624`) |
| `seedvr2_upscale.json` | `SeedVR2 Video Upscaler (v2.5.24)` | `seed` | uint32 (`4294967295`) |

Notes:
- `dit_var.json` injects the seed only into stage 1; `KSampler (Advanced) 2`
  keeps `noise_seed=0` with `add_noise: disable`.
- `flux2_var.json` injects into `RandomNoise` (stage 1); stage 2 uses
  `DisableNoise` and has no seed.
- `qwen_image_21.json` has a single `RandomNoise` shared by both stages, so
the seed reaches both; with `Increase randomness` on, stage 2 switches to
`DisableNoise` and continues the stage-1 latent.
- Video uses one seed node: `Seed` in Wan 2.1 multi, feeding all four
  KSamplers; `EasySeed` in Wan 2.2, feeding both KSamplers.
- The frontend keeps seeds as **decimal strings** and parses/validates them
  with `BigInt` (`static/js/seed.js`): uint64 stays exact, unlike JS
  `Number` (safe only to `2^53−1`). The seed inputs are text fields, not
  `type="number"`.
- The 🎲 generates a random value in the target node's full range
  client-side (uint64 / `2^50` / uint32) and shows it in the field. Manual
  seeds must be `0…max`; `-1` is only the API/CLI random sentinel.
- The `/api/*` responses include the resolved `seed` (always a string) so a
  clamped or server-resolved value can never disagree with the executed
  workflow.

## 6. Chaining (context between tools)

- `lastGeneratedUrl` (per session): the output URL of the last IMAGE
generation (generate / edit / restore / face swap / upscale), built as
`{COMFYUI_MEDIA_BASE_URL}/view?filename=...&type=output`. **Persists across
  tab switches** so it can be used after generating in another tab.
- Consumers: 📋 (copy — click the hint URL) and 🔗 (fills the source URL
  field of Edit/Upscale/Video — and the **base** field of Face swap — with
  `lastGeneratedUrl`).
- Videos never become `lastGeneratedUrl`: all three consumers need an IMAGE
  source (img2img / img2vid), so a generated video is never chainable. In a
  session, `video.js`/`finalizeRecoveredJob` only record the URL in the
  video gallery, not in `lastGeneratedUrl`; after a refresh,
  `restoreLastGeneratedUrl` rebuilds it exclusively from
  `galleryGenerated` (never `galleryVideos`).
- The source URL field is the tool's `image` input: paste an external URL directly, or use 🔗/📁. When consumed as a source, pass the **filename** (not the full URL) to the `Load Image (URL/Path)` node; for external URLs pass the URL directly (scheme+netloc auto-detection, like the tools).
- If the field is empty on generate, the app should prompt for a source (upload via 📁, use 🔗, or paste a URL).

## 7. Global config (settings)

Global, not per-tool: there is exactly one server URL, one media base URL (`COMFYUI_MEDIA_BASE_URL`) and
one theme for the whole app (no override layers). Configured from the 🎨
dropdown and the settings defaults; the advanced modal only holds tool-level
fields (model, LoRA/diffusion config):

| Setting | Default | UI |
|---|---|---|
| server_url | `http://192.168.1.8` | 🎨 dropdown |
| COMFYUI_MEDIA_BASE_URL | derived from the server | 🎨 dropdown |
| theme | dark | 🎨 dropdown |
| model_family | zimage (backend) / krea2 (UI default) | settings / toolbar |
| lora_config (default) | `[]` | settings |
| diffusion_model (video) | `""` (built-in defaults) | modal (Video) |
| prompt_refiner_base_url | `""` (🪄 disabled) | 🎨 dropdown |
| prompt_refiner_model | `""` (auto = first non-excluded model) | 🎨 dropdown (🤖) |
| prompt_refiner_system_prompt | default system prompt | 🎨 dropdown |

### 7.1 Refiner model resolution (llama.cpp router)

The 🪄 refiner targets a llama.cpp **router** (one endpoint, several
models). Every chat request must carry a valid `model` name — the router
rejects requests without it (`400 model name is missing`) or with an
unknown id (`400 model 'x' not found`).

- `prompt_refiner.py::list_models()` — `GET {base}/v1/models` on the
  router; returns the served model ids (used by `GET /api/refiner-models`).
- `prompt_refiner.py::resolve_model()` — precedence:
  1. the model id in the request body (if provided),
  2. `settings.prompt_refiner_model` (what the 🤖 selector persists),
  3. **auto**: the first model from the router's list that does NOT match
     any substring in `settings.refiner_exclude` (env `REFINER_EXCLUDE`,
     comma-separated; default excludes the 9B models so refinement never
     lands on a heavy model). If all models are excluded, the first one is
     used anyway (better a model than a 400).
- The resolved model is injected into the `/v1/chat/completions` payload
  (streaming and non-streaming).

`GET /api/refiner-models` returns `{models: [id…], default: id}` where
`default` is what auto would pick (first non-excluded).

## 8. State and session

- Per-tab parameter state, independent; persists across tab switches (kept in the frontend's DOM — tabs are never rebuilt).
- Per-tab prompts (`promptsByTab`) — one prompt per generate/edit/video; Wan 2.1 video additionally has P2–P4 fragment fields (stored as `promptInputVideo2/3/4`). Upscale has none. Saved/restored on tab switch and persisted to localStorage.
- The advanced modal persists its values per tab for the session.
- Reset (↺) restores defaults, clears the tab's output and cancels any running job (see `cancelIfRunning`).
- Each tab's result persists for the session (not lost on tab switch).
- Session galleries (frontend), **persisted to localStorage**:
  `window.galleryGenerated` (generations + transformations),
  `window.galleryComparisons` (edited/restored/upscaled before/after pairs)
  and `window.galleryVideos` (generated videos) — see docs/FRONTEND.md §7.

## 9. Implementation notes

1. **LoRAs are managed exclusively via the advanced modal** (the visual row
   editor in Generate/Edit/Video — it derives the backend `lora_config`
   JSON array on save); there is no dynamic list in the params pane.
   `override_system_loras` does not exist (no override layers).
2. **Nodes with title != class** — `KSampler` (class KSamplerAdvanced) and `Output MP4` (VHS_VideoCombine) in video; always resolve by `_meta.title`.
3. **Cache busting** — static assets are served with `Cache-Control: no-cache` (revalidate, `NoCacheStaticFiles`) AND versioned in the HTML shell (`?v=<hash>` from `ASSET_VERSION`, a sha1 of static path+mtimes), so a browser reload always runs the current JS/CSS. The HTML itself is `Cache-Control: no-store` — a stale index could pin old `?v=` URLs.

# Comfy Tools

Web application with five image and video tools powered by ComfyUI:

| Tab | Tool | What it does |
|---|---|---|
| 🖼️ Generate | Image generation | Creates an image from a text description (model, resolution, steps, seed). |
| ✏️ Edit | Image editing | Modifies an existing image (background, style…). The 🩹 Restore mode recovers damaged or low-quality images. The 🧩 Extend mode adds canvas on any side (outpainting). The Crop action trims the image from the output pane, and Adjust changes brightness, contrast and saturation. |
| 👨🏻 Face swap | Face swap | Swaps the face of a base image (Picture 1) with the face taken from a second image (Picture 2). |
| 🔍 Upscale | Quality enhancement | Doubles the resolution of an image (SeedVR2). |
| 🎬 Video | Video generation | Turns an image into an animated video (Wan 2.1 chained sequences / Wan 2.2). |

## Requirements

- A **ComfyUI** server reachable over the network (the models and nodes for
  all the workflows must be installed). The Edit/Restore/Extend and Face swap
  workflows use the `ColorMatch` node from **ComfyUI-KJNodes**, which requires
  the `color-matcher` package; Crop uses the core `ImageCrop` node and Adjust
  uses `LayerColor: Brightness & Contrast` from **ComfyUI_LayerStyle**.
  `dev/check_env.py` validates all workflow nodes.
- For the Wan 2.1 video flow, install the project custom node
  `custom_nodes/wan_clip_bridge` into ComfyUI's `custom_nodes` directory
  (symlink or copy) and restart ComfyUI. It bridges the
  `WANVIDIMAGE_CLIPEMBEDS` from WanVideoWrapper's `WanVideoClipVisionEncode`
  to the core `CLIP_VISION_OUTPUT` consumed by `WanImageToVideo`. It is
  required by `generate_video_multi.json` even when the optional identity
  blend is disabled, because the node is part of the graph.
- Python 3.10+ to run the application.

## Getting started

1. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Start the application server:

   ```bash
   uvicorn server:app --host 0.0.0.0 --port 8000
   ```

3. Open the browser at `http://<machine-ip>:8000`.

4. The first time, configure the ComfyUI connection from the ☰ menu (top-left) → **Server URL**. The default URL is `http://192.168.1.8`; it can be changed at any time from the same menu. Settings are saved automatically.

## Basic usage

- **Generate an image**: type a description in the prompt field (bottom
  bar in portrait, params pane in landscape) and press ✨.
- **Edit / restore / extend**: upload an image (📁), paste a URL, or use 🔗 to take the last generated image. Describe the change and press 🖌️ (edit) or 🩹 (restore). To add canvas on any side, set the padding in the ⛶ chip and press 🧩 (extend).
- **Crop**: press the crop button over the image (next to ⛶), drag the corner handles or choose an aspect preset, then Apply. The crop editor is inline on desktop and fullscreen on the vertical/mobile layout. The result joins the gallery as `Cropped` and can be chained with 🔗.
- **Adjust**: press the adjust button over the image, move the brightness/contrast/saturation sliders (0% = neutral) and Apply. It is one ComfyUI node/one job; the result joins the gallery as `Adjusted`.
- **Face swap**: set the **base image** (🖼️ or 🔗) and the **face image** (👨🏻), optionally add extra instructions, and press 🔄.
- **Upscale**: set the source image and press 🔍.
- **Generate a video**: set the source image, choose the duration (5/10/15/20 s), write one prompt per fragment, and press 🎬. In the 🎞️ chip, **🧬 Identity blend** is optional (off by default); when enabled, S1 uses the original image and S2–S4 mix the previous frame with the original (⚖️ weight, default 0.3 original / 0.7 previous) to keep identity while following the chain.

### Source images (Edit, Face swap, Upscale, Video)

- **📁** uploads a file from your computer.
- **🔗** uses the last generated image.
- **Paste a URL** and confirm with **✓** to validate and preview the image before processing.
- **Face swap** uses two independent sources (base and face), each with its own field and upload button.
- **🕘** opens the recent-source history for the active tool: the last 8
  uploads/URLs/chained generations, plus every newly generated image result.
  Face swap stores base+face pairs and base-only images; selecting an entry
  refills the field(s) and reloads the preview.

### Color matching (Edit, Extend, Face swap)

The **🎨** control in the 👣 step & seed popover matches the result palette to
the source/base image (`0` = off, `1` = full; step 0.01, hold to accelerate).
Edit defaults to 0.25; Restore forces 0; setting an Extend padding (with at
least one edge > 0) forces 0.5; Face swap defaults to 0.

### During a generation

- The **progress row** shows **live progress** (current node and completed
  steps) plus the **⏱ elapsed time** (1-second precision) while it runs;
  when finished it keeps the **total generation time** (1-decimal
  precision, e.g. `⏱ 12.4s`).
- The **⏹** button (the action button, transformed) stops the running
  generation.
- While a generation runs the prompt field is **locked** and the action and
  🪄 refine buttons are **disabled** (you cannot start another job, refine,
  or type mid-generation).
- When finished, the result URL appears in the hint row next to the ⏱
  duration — **click the URL to copy it** (a confirmation box shows the
  copied URL).

### Settings

- **☰** (top-left): light/dark theme, ComfyUI connection settings (server
  URL and results URL) and the prompt-refiner settings (Refiner URL,
  **model selector** and system prompt for the 🪄 button).
- **⚙️** (per tab): advanced options — model, LoRAs, video negative prompt (extra, concatenated with the built-in Wan negative).
  In **Generate**, the MOSS Image family adds a **Text encoder** dropdown
  (Qwen 3.5 4B + adapter — default — or Qwen 3.5 9B), and
  `Increase randomness` (Z-Image Turbo, Krea 2, FLUX.2, Qwen Image 2.1 and
  MOSS Image)
  switches to a two-stage workflow that makes the seed affect the image much
  more; below it, `Initial conditioning` optionally sets the text conditioning
  used on the first sampler step (enabled only while the checkbox is on).

### Prompt refiner model (llama.cpp router)

The 🪄 refiner talks to a llama.cpp server in **router mode** (several
models behind one endpoint). The model used for refinement is chosen in the
☰ menu → **Prompt Refiner → 🤖 Model**, listing what the router serves via
`GET /v1/models` (auto-refreshed when the refiner URL changes). The choice
is persisted in the config file (`prompt_refiner_model`).

- **Auto (router default)**: the router's first model that is not flagged
  as too heavy for refinement (configurable via `REFINER_EXCLUDE`, by
  default the 9B models are skipped so a light 4B/E4B model is used).
- Explicit models are always selectable; the refiner sends the chosen
  `model` id in every request (llama.cpp rejects requests without a model
  name).

### ComfyUI cleanup (old generations)

ComfyUI removes old generations (for example, a `find … -delete` cron that
keeps the last 60 minutes). The app **never guesses by age and never
polls**: each result is served through the app's own proxy, so when
ComfyUI reports a file as missing the app knows it is really gone and
removes it everywhere at once — gallery counters, pane navigation and the
🕘 history. A tab that was closed during the cleanup checks the entries it
is about to show when it reopens (one cheap existence probe, on demand).

There is nothing to configure. Optionally, the cleanup task can announce
the files it deletes, which avoids even that first failed request:

```bash
curl -X POST http://localhost:8000/api/media-deleted \
     -H 'Content-Type: application/json' \
     -d '{"filenames": ["ComfyUI_00042_.png"]}'
```

Set `MEDIA_DELETED_TOKEN` on the app and send it as `X-Media-Token` if the
hook is reachable from outside the machine.

## Troubleshooting

- **"Could not reach the URL"**: check that the ComfyUI server is running and that the URL is correct (☰ menu).
- **The source image is not valid**: the URL does not point to an accessible image; use 📁 or a direct image URL.
- Results appear in the browser and can take from a few seconds (images) to several minutes (videos).

## Technical documentation

- `docs/BACKEND.md` — architecture and ComfyUI integration.
- `docs/FRONTEND.md` — interface specification.
- `docs/DESIGN.md` — design overview.
- `docs/PLAN.md` — implementation plan status.
- `docs/mockup.html` — design template/spec (never edited for functionality).

## License

Internal project, no specific license.

"""Backend API server — serves the modular frontend (templates/ + static/).

The UI (a working copy of the mockup, split into Jinja2 partials + static
CSS/JS) is rendered at `/`; its JS actions call these endpoints, which run
the validated tools in `tools/`. Images/videos are proxied through
`/media/...` so the browser never talks to the ComfyUI host directly (no
CORS/host validation issues).

Endpoints:
    GET  /                        the UI (templates/index.html)
    GET  /health                  server + ComfyUI health
    POST /api/generate            Generate tab
    POST /api/edit                Edit tab
    POST /api/upscale             Upscale tab
    POST /api/video               Video tab
    POST /api/upload              upload an image to ComfyUI (temp)
    GET  /media/{filename}?type=  proxy a result file from ComfyUI
    GET  /api/image-info          technical parameters embedded in a PNG
    POST /api/check-image         validate that a URL/filename is an image
    GET/POST /api/settings        global settings (for the 🎨 menu)
    WS   /ws/progress             live generation progress push (frontend no longer polls)
    POST /api/media-deleted       ComfyUI cleanup hook: files just deleted
    WS   /ws/events               pushes {"deleted": [...]} to open browsers

Run:  .venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import struct
import threading
import time
import zlib
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

import comfy_client
from config import Settings
from tools import _common
from tools.adjust import adjust_image
from tools.crop import crop_image
from tools.edit import edit_image, MODES
from tools.extend import extend_image
from tools.face_swap import FACE_OUTPUT_TITLE, face_swap_image
from tools.generate import (
    DEFAULT_TEXT_ENCODERS,
    FAMILY_CONFIGS,
    FAMILY_OPTIONS,
    FAMILY_TEXT_ENCODERS,
    GenerateError,
    generate_image,
    installed_family_models,
)
from tools.upscale import upscale_image
from tools.video import MODEL_VERSIONS, generate_video

REPO = Path(__file__).resolve().parent

# Modular frontend: docs/mockup.html stays as the design template/spec, the
# working copy is split into Jinja2 partials (templates/) + static assets.
TEMPLATES = Jinja2Templates(directory=REPO / "templates")
STATIC_DIR = REPO / "static"

app = FastAPI(title="Comfy Tools")


class NoCacheStaticFiles(StaticFiles):
    """StaticFiles that always revalidates (Cache-Control: no-cache) so a
    stale browser tab never keeps running old JS/CSS after a deploy — the
    gallery bug that surfaced as "only the last generated image shows" was
    the browser running the pre-fix gallery.js from cache.
    """

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers.setdefault("Cache-Control", "no-cache")
        return resp


app.mount("/static", NoCacheStaticFiles(directory=STATIC_DIR), name="static")


def _asset_version() -> str:
    """A short hash of the static assets (path + mtime), so the UI can
    cache-bust script/css URLs (?v=...) — a reload ALWAYS fetches the
    current JS/CSS, even from a tab that cached the old page heuristically.
    Changes whenever any file under static/ changes.
    """
    import hashlib

    h = hashlib.sha1()
    try:
        entries = sorted((p.relative_to(STATIC_DIR).as_posix(), p.stat().st_mtime_ns)
                         for p in STATIC_DIR.rglob("*") if p.is_file())
    except OSError:
        entries = []
    for name, mtime in entries:
        h.update(name.encode("utf-8", "replace"))
        h.update(str(mtime).encode())
    return h.hexdigest()[:10]


ASSET_VERSION = _asset_version()


def _settings() -> Settings:
    return Settings()


def _filename_from_url(url: str) -> tuple[str, str]:
    """(filename, type) parsed from a ComfyUI result URL."""
    query = url.rsplit("?", 1)[-1]
    parts = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
    return parts.get("filename", ""), parts.get("type", "output")


# --------------------------------------------------------------------------- #
# Live progress (B5-lite) — pushed over WebSocket, /api/progress as fallback
#
# Every queue_prompt fires a hook (see comfy_client.register_prompt_hook) that
# spawns a daemon thread: it opens a WebSocket to ComfyUI with the SAME
# clientId used for POST /prompt, follows that prompt's events (executing /
# progress / executed / execution_success) and updates an in-memory job store.
# Every mutation of the store (stage, step value/max, per-step preview,
# completion) is PUSHED to the browser over /ws/progress (see _broadcast_progress),
# so the frontend no longer polls. GET /api/progress remains as the payload
# source for the polling fallback (WS down) and for the tests.
# --------------------------------------------------------------------------- #
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_MAX_JOBS = 20

# Which tool/prompt is about to be queued — set by the API handlers BEFORE
# calling the generate_* tool (which queues the workflow and fires the hook).
# The hook reads these to tag the resulting prompt_id with its tool/prompt
# (the result is then recorded with the right tool/prompt in history).
# Thread-safe (GIL-atomic dict ops); the single-user app has one request at a
# time, and the value is consumed by the hook synchronously.
_pending_tool: str = ""
_pending_prompt: str = ""

live_job_tool: dict[str, str] = {}
live_job_prompt: dict[str, str] = {}


def _node_titles(workflow: dict) -> dict[str, str]:
    """node_id -> _meta.title (or class_type) for readable progress labels."""
    out: dict[str, str] = {}
    for nid, node in workflow.items():
        if isinstance(node, dict):
            out[str(nid)] = node.get("_meta", {}).get("title") or node.get("class_type", str(nid))
    return out


def _handle_ws_binary(raw: bytes, prompt_id: str) -> None:
    """Parse a binary WS message and store the per-step latent preview.

    ComfyUI streams previews as binary frames (only when the client declared
    ``supports_preview_metadata`` on connect AND the prompt was queued with
    ``extra_data.preview_method``):

        event 4 (PREVIEW_IMAGE_WITH_METADATA):
            >I(4) + >I(len_json) + JSON{node_id, prompt_id, ...} + JPEG
        event 1 (legacy PREVIEW_IMAGE):
            >I(4) + >I(image_type: 1=jpeg, 2=png) + bytes

    Only the LAST preview per job is kept (each frame overwrites the
    previous), so memory stays bounded: one job holds at most one ~50KB
    JPEG. The preview is dropped when the job finishes (see _mark_job_result)
    — it is ephemeral and intentionally lost on cancel.
    """
    try:
        event = struct.unpack(">I", raw[:4])[0]
        payload = raw[4:]
        jpg: bytes | None = None
        if event == 4:  # PREVIEW_IMAGE_WITH_METADATA
            mlen = struct.unpack(">I", payload[:4])[0]
            jpg = payload[4 + mlen :]
        elif event == 1:  # legacy PREVIEW_IMAGE
            jpg = payload[4:]  # drop the >I image_type
        else:
            return
        if not jpg:
            return
        with _jobs_lock:
            job = _jobs.get(prompt_id)
            if job is not None:
                job["preview"] = jpg
        if job is not None:
            _broadcast_progress(job)  # push the new preview frame to the UI
    except Exception:
        pass  # best-effort: never let a malformed frame kill the listener


def _listen_job_ws(base_url: str, client_id: str, prompt_id: str, titles: dict[str, str]) -> None:
    """Daemon thread: follow one job's events on the ComfyUI WebSocket."""
    try:
        from websockets.sync.client import connect

        ws_url = (
            base_url.replace("http://", "ws://").replace("https://", "wss://")
            + f"/ws?clientId={client_id}"
        )
        with connect(ws_url, open_timeout=10, close_timeout=3) as ws:
            # Declare preview support as the FIRST message: the server only
            # sends preview images to clients that opt in per-connection
            # (same handshake the ComfyUI web frontend does).
            try:
                ws.send(json.dumps({"type": "feature_flags", "data": {"supports_preview_metadata": True}}))
            except Exception:
                pass
            for raw in ws:
                if isinstance(raw, (bytes, bytearray)):
                    _handle_ws_binary(bytes(raw), prompt_id)
                    continue
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                data = msg.get("data") or {}
                if str(data.get("prompt_id", "")) != prompt_id:
                    continue
                t = msg.get("type")
                with _jobs_lock:
                    job = _jobs.get(prompt_id)
                    if job is None:
                        continue
                    if t == "executing":
                        node = data.get("node")
                        job["stage"] = "running" if node is not None else "finishing"
                        job["node"] = node
                        job["node_title"] = (
                            titles.get(str(node), str(node)) if node is not None else None
                        )
                    elif t == "progress":
                        job["value"] = data.get("value")
                        job["max"] = data.get("max")
                    elif t == "executed":
                        # A node finished. For the Face swap workflow, the
                        # extracted-face preview node executes BEFORE the
                        # sampling: capture its output image so the UI can
                        # show the extraction as soon as it exists (see
                        # applyProgress in the frontend) instead of waiting
                        # for the full result.
                        if titles.get(str(data.get("node"))) == FACE_OUTPUT_TITLE:
                            out = data.get("output")
                            images = (
                                (out.get("images") if isinstance(out, dict) else None)
                                or (isinstance(out, dict) and (out.get("ui") or {}).get("images"))
                            )
                            if isinstance(images, list) and images:
                                rec = images[0]
                                if isinstance(rec, dict) and rec.get("filename"):
                                    job["face_preview"] = (
                                        f"/media/{rec['filename']}"
                                        f"?type={rec.get('type', 'output')}"
                                    )
                    elif t == "execution_success":
                        job["done"] = True
                    elif t == "execution_error":
                        job["done"] = True
                        job["error"] = str(data.get("exception_message", "execution error"))[:300]
                # Record the result URL OUTSIDE the lock, in a SEPARATE
                # thread. _record_job_output acquires _jobs_lock itself (via
                # _mark_job_result) and threading.Lock is NOT reentrant —
                # calling it while holding the lock deadlocked the listener
                # thread (and every other thread that needed the lock,
                # including the API handlers and the completion broadcast)
                # the moment a job finished. A separate thread also keeps a
                # slow history fetch (up to 60s) from stalling the WS recv
                # loop (keepalive pings) or the done broadcast below.
                if t == "execution_success":
                    threading.Thread(
                        target=_record_job_output,
                        args=(prompt_id, live_job_tool.get(prompt_id, "")),
                        kwargs={
                            "prompt": live_job_prompt.get(prompt_id, ""),
                            "titles": titles,
                        },
                        daemon=True,
                    ).start()
                _broadcast_progress(job)  # push the stage/value/preview update
                if t in ("execution_success", "execution_error"):
                    break
    except Exception as e:  # WS is best-effort — polling still finishes the job
        with _jobs_lock:
            job = _jobs.get(prompt_id)
            if job is not None:
                job["ws_error"] = str(e)[:200]


def _start_job_listener(client_id: str, prompt_id: str, workflow: dict) -> None:
    """Register the job and spawn its WS listener thread."""
    base = _settings().comfyui_base_url.rstrip("/")
    with _jobs_lock:
        if len(_jobs) >= _MAX_JOBS:  # prune oldest jobs
            for k in sorted(_jobs, key=lambda k: _jobs[k].get("started", 0))[: len(_jobs) - _MAX_JOBS + 1]:
                _jobs.pop(k, None)
        _jobs[prompt_id] = {
            "prompt_id": prompt_id,
            "started": time.time(),
            "stage": "queued",
            "node": None,
            "node_title": None,
            "value": None,
            "max": None,
            "done": False,
            "error": None,
            "tool": live_job_tool.get(prompt_id, ""),
            "prompt": live_job_prompt.get(prompt_id, ""),
        }
    threading.Thread(
        target=_listen_job_ws,
        args=(base, client_id, prompt_id, _node_titles(workflow)),
        daemon=True,
    ).start()
    with _jobs_lock:
        _broadcast_progress(_jobs.get(prompt_id))  # push the "queued" state


def _record_job_output(
    prompt_id: str, tool: str = "", prompt: str = "", titles: dict | None = None
) -> None:
    """Best-effort: record a completed job's result URL from ComfyUI history.

    Called from a dedicated thread spawned by the job's WS listener on
    execution_success, so the result is recorded even when the HTTP handler's
    wait_for_output timed out (videos can outlive it) or the client
    disconnected mid-job. The handler's _mark_latest_done remains as a second,
    idempotent record path — whichever runs first wins, and _mark_job_result
    is safe to call twice.

    ``titles`` is the node_id -> title map of the submitted workflow (the WS
    listener has it); the Face swap workflow ends in TWO preview nodes, so
    its result must be resolved by node title — never the first image
    (the extracted-face preview is recorded first).

    WARNING: must never be called while holding _jobs_lock — it acquires the
    lock itself (via _mark_job_result) and threading.Lock is not reentrant;
    calling it under the lock deadlocks the whole backend (the caller holds
    the lock forever and every other thread that needs it blocks).
    """
    try:
        from comfy_client import ComfyClient
        from tools import _common

        with ComfyClient(settings=_settings()) as c:
            # History is normally already populated when execution_success
            # fires; the generous timeout covers any tiny write lag.
            outputs = c.wait_for_output(prompt_id, timeout=60, poll=1)
            rec = None
            face_url = None
            if tool == "face_swap":
                try:
                    from tools.face_swap import select_result_images

                    main, face = select_result_images(outputs, titles or {})
                    if main is not None:
                        rec = main
                    if face is not None:
                        face_url = c.result_url(face["filename"], face.get("type", "output"))
                except Exception:
                    rec = None  # fall back to the generic pick below
            if rec is None:
                try:
                    rec = _common.find_output_image(outputs)
                except _common.WorkflowError:
                    rec = _common.find_output_video(outputs)
            url = c.result_url(rec["filename"], rec.get("type", "output"))
        _mark_job_result(prompt_id, url, tool=tool, prompt=prompt, face_url=face_url)
    except Exception:
        pass  # best-effort — the handler's _mark_latest_done is the fallback


def _mark_job_result(
    prompt_id: str, url: str, tool: str = "", prompt: str = "", face_url: str | None = None
) -> None:
    """Mark a job done and attach its result URL.

    The per-step preview is dropped here (and on cancel, where url=None):
    previews are ephemeral — once the real result is ready (or the job was
    cancelled) keeping them would only hold memory. Later calls are
    idempotent. ``face_url`` is the Face swap's extracted-face preview URL
    (None clears it — e.g. on cancel), so the recovery endpoint can hand
    both to the frontend.
    """
    new_result = False
    with _jobs_lock:
        job = _jobs.get(prompt_id)
        if job is not None:
            new_result = bool(url) and not job.get("url")
            job["done"] = True
            job["url"] = url
            job["face_url"] = face_url
            job.pop("preview", None)
    if job is not None:
        _broadcast_progress(job)  # push "active: null" — the job settled


# --------------------------------------------------------------------------- #
# Live progress push (WebSocket)
#
# The frontend used to poll GET /api/progress every second; instead the
# backend now PUSHES every job update over /ws/progress. The push channel is
# fed from the same places that mutate _jobs — the per-job ComfyUI WS
# listener threads, the binary preview handler and the result marker — via
# loop.call_soon_threadsafe, so updates from any thread land on the event
# loop and are fanned out to every connected client. The frontend keeps the
# 1s polling as an automatic fallback when the WS fails (proxy/old server).
# --------------------------------------------------------------------------- #
_progress_clients: dict[WebSocket, asyncio.Queue] = {}
_progress_clients_lock = threading.Lock()
_ws_loop: asyncio.AbstractEventLoop | None = None
_WS_SENTINEL = object()


def _progress_payload(job: dict | None) -> dict:
    """The wire payload for one job state, shared by GET /api/progress and
    the /ws/progress push: {"active": {...}} while a job runs (the per-step
    preview included when the job requested previews, and the Face swap's
    extracted-face preview once its output node executed), {"active": None}
    otherwise — plus {"error": msg} when the job ended in a ComfyUI
    execution error (terminal: no result will ever come)."""
    if job is None:
        return {"active": None}
    if job.get("done"):
        err = job.get("error")
        if err:
            return {"active": None, "error": err}
        return {"active": None}
    active = {k: job.get(k) for k in ("prompt_id", "stage", "node", "node_title", "value", "max")}
    pv = job.get("preview")
    if pv:
        active["preview"] = "data:image/jpeg;base64," + base64.b64encode(pv).decode("ascii")
    # The face extraction (Face swap): same-origin /media path of the
    # workflow's second output node, available from the moment it executed
    # (long before the sampled result finishes).
    fp = job.get("face_preview")
    if fp:
        active["face_preview"] = fp
    return {"active": active}


def _broadcast_progress(job: dict | None) -> None:
    """Push the current job state to every connected /ws/progress client.

    Safe to call from ANY thread (the per-job ComfyUI listener threads call
    it): the payload is queued onto the event loop via call_soon_threadsafe
    and each client's sender task serializes the sends, so concurrent
    updates can never interleave on one socket.
    """
    if not _progress_clients:
        return
    loop = _ws_loop
    if loop is None:
        return
    payload = _progress_payload(job)
    with _progress_clients_lock:
        clients = list(_progress_clients.values())
    for q in clients:
        try:
            loop.call_soon_threadsafe(q.put_nowait, payload)
        except RuntimeError:
            pass  # the loop closed between the check and the call


@app.websocket("/ws/progress")
async def ws_progress(ws: WebSocket) -> None:
    """Push channel for live generation progress.

    On connect the client immediately receives the current job snapshot
    ({"active": {...}} or {"active": null}); every subsequent job update
    (stage, step value/max, per-step preview, completion) is pushed as it
    happens — the frontend no longer needs to poll. The connection stays
    open until the client disconnects; if it drops, the frontend falls back
    to polling and reconnects on the next job.
    """
    global _ws_loop
    await ws.accept()
    _ws_loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    with _progress_clients_lock:
        _progress_clients[ws] = q
    # Snapshot immediately so the client does not wait for the next update.
    try:
        await ws.send_json(_progress_payload(_latest_job()))
    except Exception:
        pass

    async def sender() -> None:
        while True:
            payload = await q.get()
            if payload is _WS_SENTINEL:
                break
            try:
                await ws.send_json(payload)
            except Exception:
                break

    task = asyncio.create_task(sender())
    try:
        while True:
            await ws.receive_text()  # client sends nothing — wait for disconnect
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        task.cancel()
        with _progress_clients_lock:
            _progress_clients.pop(ws, None)


# --------------------------------------------------------------------------- #
# Media deletion events (ComfyUI cleanup -> browser, pushed over /ws/events)
# --------------------------------------------------------------------------- #
# The ComfyUI cleanup task deletes generated files when they get old. The
# browser must stop showing them, but WITHOUT polling and WITHOUT hiding a
# file that still exists. The task POSTs /api/media-deleted with the exact
# filenames it removed; every connected browser receives {"deleted": [...]}
# and drops those entries through the same path as the gallery's 🗑️ button
# (dropMedia in gallery.js) — counters, pane navigation and the 🕘 grid
# included. With MEDIA_DELETED_TOKEN unset the hook is open (local app).
_event_clients: dict[WebSocket, asyncio.Queue] = {}
_event_clients_lock = threading.Lock()
_event_loop: asyncio.AbstractEventLoop | None = None
_MAX_DELETED_PER_CALL = 500


def _broadcast_event(payload: dict) -> None:
    """Fan out one payload to every /ws/events client. Safe from any thread."""
    loop = _event_loop
    if loop is None or loop.is_closed() or not _event_clients:
        return
    with _event_clients_lock:
        clients = list(_event_clients.values())
    for q in clients:
        try:
            loop.call_soon_threadsafe(q.put_nowait, payload)
        except RuntimeError:
            pass  # the loop closed between the check and the call


@app.post("/api/media-deleted")
def api_media_deleted(
    body: dict, x_media_token: str | None = Header(default=None)
) -> dict:
    """ComfyUI cleanup hook: announce the files that were just deleted.

    Body: ``{"filenames": ["ComfyUI_00012_.png", ...]}`` (``{"deleted": ...}``
    is accepted too). Returns ``{"ok": true, "count": n}``. 400 on malformed
    input, 401 when ``MEDIA_DELETED_TOKEN`` is set and ``X-Media-Token`` does
    not match, 413 above 500 names. Only files the task REALLY removed are
    announced, so the UI never hides anything that still exists.
    """
    token = _settings().media_deleted_token
    if token and x_media_token != token:
        raise HTTPException(401, "invalid media-deleted token")
    raw = body.get("filenames", body.get("deleted"))
    if not isinstance(raw, list):
        raise HTTPException(400, "filenames must be a list")
    names: list[str] = []
    seen: set[str] = set()
    for value in raw:
        if not isinstance(value, str):
            raise HTTPException(400, "filenames must be strings")
        name = value.strip()
        if not name or len(name) > 512 or any(ord(c) < 32 for c in name):
            raise HTTPException(400, "invalid filename")
        if name not in seen:
            seen.add(name)
            names.append(name)
    if len(names) > _MAX_DELETED_PER_CALL:
        raise HTTPException(413, f"at most {_MAX_DELETED_PER_CALL} filenames per call")
    if names:
        _broadcast_event({"deleted": names})
    return {"ok": True, "count": len(names)}


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket) -> None:
    """Push channel for media-deletion events — no snapshot, no polling.

    The client only reacts to ``{"deleted": [...]}``; the connection stays
    open for the whole page lifetime and reconnects with backoff on drop.
    """
    global _event_loop
    await ws.accept()
    _event_loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    with _event_clients_lock:
        _event_clients[ws] = q

    async def sender() -> None:
        while True:
            payload = await q.get()
            if payload is _WS_SENTINEL:
                break
            try:
                await ws.send_json(payload)
            except Exception:
                break

    task = asyncio.create_task(sender())
    try:
        while True:
            await ws.receive_text()  # client sends nothing — wait for disconnect
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        task.cancel()
        with _event_clients_lock:
            _event_clients.pop(ws, None)


def _latest_job() -> dict | None:
    with _jobs_lock:
        if not _jobs:
            return None
        return max(_jobs.values(), key=lambda j: j.get("started", 0))


def _mark_latest_done(
    url: str, tool: str = "", prompt: str = "", face_url: str | None = None
) -> None:
    """Attach the result URL to the most recent job (single-user app)."""
    job = _latest_job()
    if job is not None:
        _mark_job_result(job["prompt_id"], url, tool=tool, prompt=prompt, face_url=face_url)


def _on_prompt_queued(client_id: str, prompt_id: str, workflow: dict) -> None:
    # Tag the job with the tool/prompt that queued it (set by the API
    # handler just before calling the generate_* tool). The result is then
    # recorded in history with the right tool/prompt.
    live_job_tool[prompt_id] = _pending_tool
    live_job_prompt[prompt_id] = _pending_prompt
    _start_job_listener(client_id, prompt_id, workflow)


comfy_client.register_prompt_hook(_on_prompt_queued)


# --------------------------------------------------------------------------- #
# UI + health
# --------------------------------------------------------------------------- #
@app.get("/")
def index(request: Request) -> Response:
    resp = TEMPLATES.TemplateResponse(request, "index.html", {"asset_version": ASSET_VERSION})
    # The HTML shell must never be cached: a stale index (heuristic cache)
    # could keep a tab on old ?v= URLs. Static assets themselves are
    # revalidated (NoCacheStaticFiles) AND versioned below, so a refresh
    # always runs the current JS/CSS.
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/health")
def health() -> dict:
    s = _settings()
    try:
        from comfy_client import ComfyClient

        with ComfyClient(settings=s) as c:
            stats = c.health()
            version = stats["system"]["comfyui_version"]
        return {
            "ok": True,
            "comfyui_version": version,
            "comfyui_base_url": s.comfyui_base_url,
            "media_base_url": s.media_base_url,
        }
    except Exception as e:
        return {"ok": False, "error": str(e), "comfyui_base_url": s.comfyui_base_url}


@app.get("/api/progress")
def api_progress() -> dict:
    """Live progress of the most recent job (single-user app).

    Returns ``{"active": {...}}`` while a job runs, ``{"active": null}``
    otherwise. While the job runs, ``active.preview`` carries the latest
    per-step latent preview (data URL, image/jpeg) when the job's workflow
    requested previews (Generate / Edit / Video) — the frontend shows it
    only in the tab that started the generation. The preview is dropped as
    soon as the job finishes, so it is never served stale.

    The primary channel for the frontend is the /ws/progress push; this
    endpoint stays as the payload source for the polling fallback (WS
    unavailable) and the tests.
    """
    return _progress_payload(_latest_job())


@app.get("/api/last-result")
def api_last_result() -> dict:
    """URL of the last COMPLETED job (single-user app).

    Used to recover a result when the browser suspended/throttled the
    frontend (background tab) and the in-flight fetch was aborted: the
    backend keeps running and finishes the job, so the frontend can poll
    this after regaining focus and resolve the result URL it missed.
    Returns ``{"url": ..., "face_preview": ...}`` (face_preview is the
    Face swap's extracted-face preview URL, null when absent or when no
    job has completed) or ``{"url": null}``.
    """
    job = _latest_job()
    if job is None or not job.get("done"):
        return {"url": None}
    return {"url": job.get("url") or None, "face_preview": job.get("face_url") or None}


@app.post("/api/cancel")
def api_cancel() -> dict:
    """Cancel the most recent job: interrupt what is running and remove it
    from the pending queue. Marks the job done so /api/progress goes idle
    and the frontend restores the copy button.
    """
    from comfy_client import ComfyClient

    s = _settings()
    job = _latest_job()
    pid = job["prompt_id"] if job else None
    result = {"ok": True, "prompt_id": pid, "interrupt": False, "delete": False}
    with ComfyClient(settings=s) as c:
        try:
            c.interrupt()
            result["interrupt"] = True
        except Exception:
            pass  # nothing running — fine
        if pid:
            try:
                c.cancel_prompt(pid)
                result["delete"] = True
            except Exception:
                pass  # already finished — fine
    if job is not None:
        _mark_job_result(pid, None)  # done, no result URL
    return result


@app.get("/api/loras")
def api_loras() -> dict:
    """List LoRA models from ComfyUI (GET {COMFYUI_BASE_URL}/models/loras)."""
    s = _settings()
    try:
        from comfy_client import ComfyClient

        with ComfyClient(settings=s) as c:
            loras = c.list_loras()
        return {"loras": loras}
    except Exception as e:
        raise HTTPException(502, f"Could not fetch LoRAs from ComfyUI: {e}") from e


@app.get("/api/diffusion-models")
def api_diffusion_models(family: str | None = None) -> dict:
    """List diffusion models from ComfyUI (GET {COMFYUI_BASE_URL}/models/diffusion_models).

    With ``?family=`` only that family's checkpoints are returned — the ones
    declared in FAMILY_CONFIGS[...]["base_models"] that the server ACTUALLY
    has (exact filename match), plus which declared files are missing. This is
    what fills the Generate ⚙️ "Model" dropdown.
    """
    s = _settings()
    try:
        from comfy_client import ComfyClient

        with ComfyClient(settings=s) as c:
            models = c.list_diffusion_models()
    except Exception as e:
        raise HTTPException(502, f"Could not fetch diffusion models from ComfyUI: {e}") from e
    if family is None:
        return {"models": models}
    try:
        result = installed_family_models(family, models)
    except GenerateError as e:
        raise HTTPException(400, str(e)) from e
    # Families with a selectable text encoder (MOSS-Image) publish the list
    # together with their checkpoints, so the advanced modal can build both
    # dropdowns from one family-scoped response. Families with a single
    # encoder keep the original payload unchanged.
    encoders = FAMILY_TEXT_ENCODERS.get(family) or []
    if encoders:
        result["text_encoders"] = [
            {"name": name, "file": FAMILY_CONFIGS[family]["text_encoders"][name]["file"]}
            for name in encoders
        ]
        result["default_text_encoder"] = DEFAULT_TEXT_ENCODERS[family]
    return result


# --------------------------------------------------------------------------- #
# Tool endpoints
# --------------------------------------------------------------------------- #
# Seed ranges differ per workflow node. The API resolves the sentinel and
# clamps to the same max the tool uses, so the response can report the exact
# seed that was injected (uint64 must be serialized as a string in JSON).
_SEED_MAX_BY_TOOL = {
    "generate": _common.UINT64_SEED_MAX,
    "edit": _common.UINT64_SEED_MAX,
    "face_swap": _common.UINT64_SEED_MAX,
    "video": _common.EASY_SEED_MAX,
    "upscale": _common.COMFY_SEED_MAX,
}
_SEED_DECIMAL_RE = re.compile(r"-?\d+")


def _parse_seed(value: object) -> int:
    """Parse a seed from the JSON body (integer or decimal string).

    The frontend sends uint64 seeds as strings; Python int() keeps them exact.
    Reject floats with a fractional part, booleans, arbitrary strings and
    seeds below -1 so the API cannot silently truncate a value.
    """
    if isinstance(value, bool):
        raise ValueError("seed must be a whole number")
    if isinstance(value, int):
        seed = value
    elif isinstance(value, float):
        if not value.is_integer():
            raise ValueError("seed must be a whole number")
        seed = int(value)
    elif isinstance(value, str):
        raw = value.strip()
        if not _SEED_DECIMAL_RE.fullmatch(raw):
            raise ValueError("seed must be a whole number")
        # uint64 max has 20 digits; strip leading zeros before the length
        # check so a zero-padded value is not rejected. This also keeps
        # Python's int() away from pathologically long strings (Python 3.11+
        # has a digit limit).
        negative = raw.startswith("-")
        digits = raw.lstrip("-").lstrip("0") or "0"
        if len(digits) > 20:
            raise ValueError("seed is too large")
        seed = -int(digits) if negative else int(digits)
    else:
        raise ValueError("seed must be a whole number")
    if seed < -1:
        raise ValueError("seed must be -1 or a non-negative integer")
    return seed


def _resolve_request_seed(body: dict, tool: str) -> int:
    """Resolve -1/clamp for one tool and return the exact injected seed."""
    return _common.resolve_seed(
        _parse_seed(body.get("seed", -1)),
        max_value=_SEED_MAX_BY_TOOL[tool],
    )


def _tool_response(url: str, seed: int | None = None) -> dict:
    filename, type_ = _filename_from_url(url)
    resp = {
        "url": url,          # direct ComfyUI URL (for copy / chaining)
        "display": f"/media/{filename}?type={type_}",  # same-origin proxy
        "filename": filename,
        "type": type_,
    }
    # String: a uint64 value would lose precision if parsed as a JS Number.
    if seed is not None:
        resp["seed"] = str(seed)
    return resp


@app.post("/api/generate")
def api_generate(body: dict) -> dict:
    s = _settings()
    try:
        global _pending_tool, _pending_prompt
        _pending_tool = "generate"
        _pending_prompt = str(body.get("prompt", ""))
        seed = _resolve_request_seed(body, "generate")
        cfg_raw = body.get("cfg")
        url = generate_image(
            s,
            family=str(body.get("family", "zimage")),
            prompt=str(body.get("prompt", "")),
            aspect_ratio=str(body.get("aspect_ratio", "2:3")),
            megapixel=float(body.get("megapixel", 1.0)),
            steps=int(body.get("steps", 0)),
            seed=seed,
            lora_config=str(body.get("lora_config", "[]")),
            model=str(body.get("model", "")),
            base_model=str(body.get("base_model", "")),
            text_encoder=str(body.get("text_encoder", "")),
            variability=bool(body.get("variability", False)),
            initial_conditioning=str(body.get("initial_conditioning", "")),
            cfg=float(cfg_raw) if cfg_raw not in (None, "") else None,
        )
        _mark_latest_done(url, tool="generate", prompt=str(body.get("prompt", "")))
    except TimeoutError as e:
        # The backend's own wait timed out — the job may still be
        # running on ComfyUI, so this is RECOVERABLE (408): the
        # frontend keeps waiting and the WS listener records the
        # result if it completes. Other errors (e.g. CUDA OOM) are
        # terminal 400s — the job is dead.
        raise HTTPException(408, str(e)) from e
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    return _tool_response(url, seed)


@app.post("/api/edit")
def api_edit(body: dict) -> dict:
    s = _settings()
    try:
        global _pending_tool, _pending_prompt
        _pending_tool = "edit"
        _pending_prompt = str(body.get("prompt", ""))
        mode = str(body.get("mode", "edit")).strip().lower()
        if mode == "crop":
            # Crop is deterministic and does not use a seed/LoRA/step stack,
            # so it must not validate the edit seed fields. The result is
            # still recorded under the Edit tool for recovery/gallery.
            url = crop_image(
                s,
                image=str(body.get("image", "")),
                width=body.get("width"),
                height=body.get("height"),
                x=body.get("x", 0),
                y=body.get("y", 0),
            )
            _mark_latest_done(url, tool="edit")
            return _tool_response(url)
        if mode == "adjust":
            # Same deterministic path as crop: one node applies all three
            # factors in a single ComfyUI execution.
            url = adjust_image(
                s,
                image=str(body.get("image", "")),
                brightness=body.get("brightness", 1.0),
                contrast=body.get("contrast", 1.0),
                saturation=body.get("saturation", 1.0),
            )
            _mark_latest_done(url, tool="edit")
            return _tool_response(url)
        seed = _resolve_request_seed(body, "edit")
        if mode == "extend":
            url = extend_image(
                s,
                image=str(body.get("image", "")),
                left=body.get("left", 0),
                top=body.get("top", 0),
                right=body.get("right", 0),
                bottom=body.get("bottom", 0),
                feathering=body.get("feathering", 40),
                prompt=str(body.get("prompt", "")),
                steps=body.get("steps", 0),
                seed=seed,
                lora_config=str(body.get("lora_config", "[]")),
                color_match=body.get("color_match"),
            )
        else:
            url = edit_image(
                s,
                image=str(body.get("image", "")),
                mode=mode,
                family=str(body.get("family", "flux2")),
                base_model=str(body.get("base_model", "")),
                prompt=str(body.get("prompt", "")),
                steps=int(body.get("steps", 0)),
                seed=seed,
                lora_config=str(body.get("lora_config", "[]")),
                color_match=body.get("color_match"),
            )
        _mark_latest_done(url, tool="edit", prompt=str(body.get("prompt", "")))
    except TimeoutError as e:
        # The backend's own wait timed out — the job may still be
        # running on ComfyUI, so this is RECOVERABLE (408): the
        # frontend keeps waiting and the WS listener records the
        # result if it completes. Other errors (e.g. CUDA OOM) are
        # terminal 400s — the job is dead.
        raise HTTPException(408, str(e)) from e
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    return _tool_response(url, seed)


@app.post("/api/face-swap")
def api_face_swap(body: dict) -> dict:
    """Face swap: replace the head of `image` (base) with the face from
    `face` (Picture 2). An optional `prompt` is appended after the
    workflow's built-in head_swap instructions. The response carries the
    extracted-face preview too when the workflow produced one
    (``face_preview``: same shape as the main result). See tools/face_swap.py."""
    s = _settings()
    try:
        global _pending_tool, _pending_prompt
        _pending_tool = "face_swap"
        _pending_prompt = str(body.get("prompt", ""))
        cfg_raw = body.get("cfg")
        seed = _resolve_request_seed(body, "face_swap")
        url, face_url = face_swap_image(
            s,
            image=str(body.get("image", "")),
            face=str(body.get("face", "")),
            prompt=_pending_prompt,
            steps=int(body.get("steps", 0)),
            cfg=float(cfg_raw) if cfg_raw not in (None, "") else None,
            seed=seed,
            color_match=body.get("color_match"),
        )
        _mark_latest_done(url, tool="face_swap", prompt=_pending_prompt, face_url=face_url)
        resp = _tool_response(url, seed)
        if face_url:
            resp["face_preview"] = _tool_response(face_url)
        return resp
    except TimeoutError as e:
        # The backend's own wait timed out — the job may still be
        # running on ComfyUI, so this is RECOVERABLE (408): the
        # frontend keeps waiting and the WS listener records the
        # result if it completes. Other errors (e.g. CUDA OOM) are
        # terminal 400s — the job is dead.
        raise HTTPException(408, str(e)) from e
    except Exception as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/upscale")
def api_upscale(body: dict) -> dict:
    s = _settings()
    try:
        global _pending_tool, _pending_prompt
        _pending_tool = "upscale"
        _pending_prompt = ""
        seed = _resolve_request_seed(body, "upscale")
        url = upscale_image(
            s,
            image=str(body.get("image", "")),
            seed=seed,
        )
        _mark_latest_done(url, tool="upscale")
    except TimeoutError as e:
        # The backend's own wait timed out — the job may still be
        # running on ComfyUI, so this is RECOVERABLE (408): the
        # frontend keeps waiting and the WS listener records the
        # result if it completes. Other errors (e.g. CUDA OOM) are
        # terminal 400s — the job is dead.
        raise HTTPException(408, str(e)) from e
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    return _tool_response(url, seed)


@app.post("/api/video")
def api_video(body: dict) -> dict:
    s = _settings()
    try:
        global _pending_tool, _pending_prompt
        _pending_tool = "video"
        prompts_raw = body.get("prompts")
        prompts = None
        if isinstance(prompts_raw, list):
            prompts = [str(p) for p in prompts_raw]
        prompt = str(body.get("prompt", ""))
        if prompts:
            prompt = prompts[0]
        _pending_prompt = prompt
        clip_blend_raw = body.get("clip_blend", False)
        if isinstance(clip_blend_raw, str):
            clip_blend = clip_blend_raw.strip().lower() in {"1", "true", "yes", "on"}
        else:
            clip_blend = bool(clip_blend_raw)
        clip_blend_weight = float(body.get("clip_blend_weight", 0.5))
        seed = _resolve_request_seed(body, "video")
        url = generate_video(
            s,
            image=str(body.get("image", "")),
            model_version=str(body.get("model_version", "wan21")),
            prompt=prompt,
            prompts=prompts,
            negative_prompt=str(body.get("negative_prompt", "")),
            frames=int(body.get("frames", 81)),
            steps=int(body.get("steps", 0)),
            duration=int(body.get("duration", 5)),
            crossfade=int(body.get("crossfade", 6)),
            seam_mode=str(body.get("seam_mode", "dissolve")),
            clip_blend=clip_blend,
            clip_blend_weight=clip_blend_weight,
            seed=seed,
            lora_config=str(body.get("lora_config", "[]")),
            diffusion=str(body.get("diffusion", "")),
        )
        _mark_latest_done(url, tool="video", prompt=prompt)
    except TimeoutError as e:
        # The backend's own wait timed out — the job may still be
        # running on ComfyUI, so this is RECOVERABLE (408): the
        # frontend keeps waiting and the WS listener records the
        # result if it completes. Other errors (e.g. CUDA OOM) are
        # terminal 400s — the job is dead.
        raise HTTPException(408, str(e)) from e
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    return _tool_response(url, seed)

# --------------------------------------------------------------------------- #
# Upload + media proxy + image validation
# --------------------------------------------------------------------------- #
@app.post("/api/check-image")
async def api_check_image(body: dict) -> dict:
    """Validate that a source value (external URL or ComfyUI temp filename)
    resolves to an image, by checking its Content-Type.

    The browser cannot read cross-origin headers, so the check runs here
    (server-side, no CORS). Returns ``{"ok": true, "content_type": ...}``
    or ``{"ok": false, "error": ...}`` — always 200 so the UI can
    distinguish "not an image" from a transport failure.
    """
    from urllib.parse import urlencode

    from tools._common import normalize_source

    s = _settings()
    value = str(body.get("url", "")).strip()
    if not value:
        return {"ok": False, "error": "No URL provided"}
    # Same filename-vs-URL auto-detection the tools use (configure_image_node):
    # external URL -> source="url" (use as-is); anything else -> a ComfyUI
    # temp filename (uploaded via 📁) -> media base /view?type=temp.
    value, kind = normalize_source(value)
    if kind == "url":
        url = value
    else:
        url = f"{s.media_base_url}/view?{urlencode({'filename': value, 'type': 'temp'})}"
    try:
        # GET with a stream: read only the headers + first bytes, never the body
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code >= 400:
                    return {"ok": False, "error": f"HTTP {resp.status_code}"}
                ctype = (resp.headers.get("content-type") or "").lower()
                # Magic-byte sniffing as a fallback: some servers serve images as
                # application/octet-stream with no useful Content-Type.
                head = b""
                async for chunk in resp.aiter_bytes(1024):
                    head += chunk
                    break
                is_image = ctype.startswith("image/") or _looks_like_image(head)
                if not is_image:
                    return {
                        "ok": False,
                        "error": f"Not an image (Content-Type: {ctype or 'unknown'})",
                    }
                return {"ok": True, "content_type": ctype}
    except Exception as e:
        return {"ok": False, "error": f"Could not reach the URL: {e}"}


def _looks_like_image(head: bytes) -> bool:
    """Sniff the file signature of the first bytes (PNG/JPEG/GIF/WebP/BMP/TIFF)."""
    if not head:
        return False
    if head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")):
        return True
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return True
    if head.startswith(b"BM"):
        return True
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return True
    return False


# --------------------------------------------------------------------------- #
# Media existence check (for persisted galleries)
# --------------------------------------------------------------------------- #
@app.get("/api/media-exists")
def api_media_exists(filename: str, type: str = "output") -> dict:
    """Lightweight check that a result file still exists on the ComfyUI host.

    Used when restoring persisted galleries from localStorage: entries whose
    file has been deleted (ComfyUI prunes old generations) must not be shown.
    Implemented as a HEAD to the upstream /view (no body transferred); a HEAD
    404 is final, and the GET with ``Range: bytes=0-0`` fallback is only for
    servers that reject HEAD. Never proxies the body — this is deliberately
    the cheapest possible probe.

    A transport failure is reported as ``{"exists": true, "unknown": true}``:
    the caller keeps the entry, because "cannot ask" is not "deleted".
    """
    from urllib.parse import urlencode

    s = _settings()
    url = f"{s.media_base_url}/view?{urlencode({'filename': filename, 'type': type})}"
    try:
        with httpx.Client(timeout=10) as client:
            # HEAD first (cheapest). ComfyUI answers HEAD correctly
            # (200/206 vs 404), so both are FINAL and cost one request; the
            # GET+Range fallback is only for servers that reject HEAD (405 /
            # 501) or answer something unexpected.
            try:
                r = client.head(url, headers={"Accept": "*/*"})
                if r.status_code in (200, 206):
                    return {"exists": True, "status": r.status_code}
                if r.status_code in (404, 410):
                    return {"exists": False, "status": r.status_code}
            except Exception:
                pass  # fall through to GET+Range
            try:
                r = client.get(url, headers={"Range": "bytes=0-0"})
                if r.status_code in (200, 206):
                    return {"exists": True, "status": r.status_code}
                if r.status_code in (404, 410):
                    return {"exists": False, "status": r.status_code}
                # 401/403 (auth) or 5xx: ambiguous — only 404/410 prove that
                # the file is gone, so keep the entry.
                return {"exists": True, "unknown": True, "status": r.status_code}
            except Exception:
                # Inconclusive: MUST NOT be reported as "missing" — the UI
                # would drop entries that may still exist (e.g. ComfyUI is
                # temporarily unreachable). `unknown` = keep.
                return {"exists": True, "unknown": True}
    except Exception:
        return {"exists": True, "unknown": True}


# --------------------------------------------------------------------------- #
# Image technical metadata (fullscreen gallery ℹ️)
# --------------------------------------------------------------------------- #
# ComfyUI embeds the API prompt (and the UI workflow) in PNG tEXt chunks
# ("prompt" / "workflow"). Reading that chunk is the most reliable source:
# it describes exactly what produced the file, even for entries restored
# from localStorage in a later session (where the request parameters are no
# longer in memory). We only need a tiny PNG chunk parser, so no Pillow.
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_image_info(data: bytes) -> tuple[int, int, dict[str, str]]:
    """Return ``(width, height, text_chunks)`` from a PNG byte string.

    Handles tEXt, zTXt and iTXt chunks (ComfyUI uses tEXt). Unknown chunks
    are skipped; a non-PNG payload returns zeros and no chunks.
    """
    width = height = 0
    chunks: dict[str, str] = {}
    if not data.startswith(_PNG_SIGNATURE):
        return width, height, chunks
    pos = len(_PNG_SIGNATURE)
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        start = pos + 8
        end = start + length
        if end > len(data):
            break
        payload = data[start:end]
        if ctype == b"IHDR" and length >= 8:
            width, height = struct.unpack(">II", payload[:8])
        elif ctype == b"tEXt":
            key, _, value = payload.partition(b"\x00")
            chunks[key.decode("latin-1", "replace")] = value.decode("utf-8", "replace")
        elif ctype == b"zTXt":
            key, _, rest = payload.partition(b"\x00")
            value = b""
            if len(rest) > 1:
                try:
                    value = zlib.decompress(rest[1:])
                except zlib.error:
                    value = b""
            chunks[key.decode("latin-1", "replace")] = value.decode("utf-8", "replace")
        elif ctype == b"iTXt":
            key, _, rest = payload.partition(b"\x00")
            value = b""
            if len(rest) >= 2:
                compressed, rest = rest[0], rest[2:]
                _lang, _, rest = rest.partition(b"\x00")
                _translated, _, text = rest.partition(b"\x00")
                if compressed:
                    try:
                        text = zlib.decompress(text)
                    except zlib.error:
                        text = b""
                value = text
            chunks[key.decode("latin-1", "replace")] = value.decode("utf-8", "replace")
        elif ctype == b"IEND":
            break
        pos = end + 4  # skip the 4-byte CRC
    return width, height, chunks


def _prompt_node_inputs(node: dict) -> dict:
    inputs = node.get("inputs") if isinstance(node, dict) else None
    return inputs if isinstance(inputs, dict) else {}


def _prompt_node_class(node: dict) -> str:
    return str(node.get("class_type") or "") if isinstance(node, dict) else ""


def _prompt_linked_node(prompt: dict, value: object) -> dict | None:
    """Follow an API-prompt link ``[node_id, output_index]`` to its node."""
    if isinstance(value, (list, tuple)) and value:
        node = prompt.get(str(value[0]))
        return node if isinstance(node, dict) else None
    return None


def _prompt_value(prompt: dict, value: object, depth: int = 0) -> object:
    """Resolve a widget value, following links through primitive nodes.

    ComfyUI's API prompt uses ``["node_id", output]`` for linked inputs. A
    value such as the Generate workflow's steps lives in an ``easy int``
    node (``inputs.value``), so resolving the link is required.
    """
    if depth > 12:
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        node = _prompt_linked_node(prompt, value)
        if not node:
            return None
        inputs = _prompt_node_inputs(node)
        for key in ("value", "int", "float", "string", "seed", "noise_seed"):
            if key in inputs:
                return _prompt_value(prompt, inputs[key], depth + 1)
        for candidate in inputs.values():
            if not isinstance(candidate, (list, tuple, dict)):
                return candidate
        return None
    return value


def _prompt_active_scheduler_node(prompt: dict) -> dict | None:
    """Pick the scheduler node the Generate workflow's SIGMAS switch selects.

    smart_generate_image.json carries BOTH BasicScheduler and Flux2Scheduler;
    an ``ImpactSwitch`` titled ``Switch (SIGMAS)`` picks one (1 = Basic,
    2 = Flux2). Returning only the active one avoids reporting the unused
    node's scheduler (e.g. "simple" for a FLUX.2 run).
    """
    for node in prompt.values():
        if not isinstance(node, dict):
            continue
        cls = _prompt_node_class(node)
        meta = node.get("_meta") if isinstance(node.get("_meta"), dict) else {}
        title = str(meta.get("title") or "").upper()
        inputs = _prompt_node_inputs(node)
        if (cls == "ImpactSwitch" or "SIGMA" in title) and "input1" in inputs and "input2" in inputs:
            try:
                select = int(float(_prompt_value(prompt, inputs.get("select")) or 1))
            except (TypeError, ValueError):
                select = 1
            return _prompt_linked_node(prompt, inputs.get("input2" if select == 2 else "input1"))
    return None


def _is_scheduler_node(node: dict) -> bool:
    cls = _prompt_node_class(node).lower()
    return "scheduler" in cls or ("ksampler" in cls and "scheduler" in _prompt_node_inputs(node))


def _as_int(value: object) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _as_number(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _unique(values: list) -> list:
    out = []
    for value in values:
        if value not in out:
            out.append(value)
    return out


def _contains_filename(value: object, filename: str, depth: int = 0) -> bool:
    """Deep-search a ComfyUI history ``outputs`` tree for a filename."""
    if depth > 10:
        return False
    if isinstance(value, dict):
        if str(value.get("filename") or "") == filename:
            return True
        return any(_contains_filename(v, filename, depth + 1) for v in value.values())
    if isinstance(value, list):
        return any(_contains_filename(v, filename, depth + 1) for v in value)
    return False


def _history_prompt_for_filename(filename: str) -> dict | None:
    """Find the API prompt that produced ``filename`` in ComfyUI history.

    Fallback for save nodes that do not embed the ``prompt`` chunk in the
    PNG. ComfyUI keeps the queued API prompt in every history entry (the
    entry whose outputs contain the file), so the original technical
    parameters are still recoverable without touching the save node.
    """
    if not filename:
        return None
    try:
        from comfy_client import ComfyClient

        with ComfyClient(settings=_settings(), timeout=30) as client:
            history = client.history(max_items=200)
    except Exception:
        return None
    if not isinstance(history, dict):
        return None
    for entry in history.values():
        if not isinstance(entry, dict):
            continue
        outputs = entry.get("outputs")
        if isinstance(outputs, dict) and _contains_filename(outputs, filename):
            prompt = entry.get("prompt")
            # Standard ComfyUI history shape: [number, prompt_id, prompt, ...]
            if isinstance(prompt, list) and len(prompt) >= 3:
                prompt = prompt[2]
            return prompt if isinstance(prompt, dict) else None
    return None


def _image_prompt_metadata(prompt: dict) -> dict:
    """Extract the technical parameters from a ComfyUI API prompt."""
    nodes = [n for n in prompt.values() if isinstance(n, dict)]
    selected_scheduler = _prompt_active_scheduler_node(prompt)
    scheduler_nodes = [selected_scheduler] if selected_scheduler else [
        n for n in nodes if _is_scheduler_node(n)
    ]

    steps: list[int] = []
    samplers: list[str] = []
    schedulers: list[str] = []
    models: list[str] = []
    loras: list[dict] = []

    # Steps: from the ACTIVE scheduler when the workflow exposes a switch;
    # otherwise from every KSampler/scheduler node (multi-stage video or
    # variability workflows share the same value).
    for node in scheduler_nodes:
        raw = _prompt_value(prompt, _prompt_node_inputs(node).get("steps"))
        number = _as_int(raw)
        if number is not None:
            steps.append(number)
    if not steps:
        for node in nodes:
            cls = _prompt_node_class(node).lower()
            inputs = _prompt_node_inputs(node)
            if ("ksampler" in cls or "scheduler" in cls) and "steps" in inputs:
                number = _as_int(_prompt_value(prompt, inputs.get("steps")))
                if number is not None:
                    steps.append(number)

    for node in nodes:
        cls = _prompt_node_class(node)
        low = cls.lower()
        inputs = _prompt_node_inputs(node)
        if "sampler_name" in inputs and ("ksampler" in low or "samplerselect" in low):
            raw = _prompt_value(prompt, inputs.get("sampler_name"))
            if isinstance(raw, str) and raw.strip():
                samplers.append(raw.strip())

        # Diffusion model(s): UNETLoader / CheckpointLoader / DiT loaders.
        if any(hint in low for hint in ("unet", "checkpoint", "ditmodel", "diffusion")):
            for key in ("unet_name", "ckpt_name", "model", "model_name", "diffusion_model", "base_model"):
                raw = _prompt_value(prompt, inputs.get(key))
                if isinstance(raw, str) and raw.strip():
                    models.append(raw.strip())
                    break

        # LoRAs: rgthree Power Lora Loader slots + standard LoraLoader nodes.
        if "power lora loader" in low:
            for key, item in inputs.items():
                if not key.startswith("lora_") or not isinstance(item, dict):
                    continue
                name = item.get("lora")
                enabled = item.get("on", True)
                if isinstance(enabled, str):
                    enabled = enabled.strip().lower() not in ("0", "false", "off")
                if not enabled or not isinstance(name, str) or not name.strip():
                    continue
                weight = _as_number(_prompt_value(prompt, item.get("strength")))
                loras.append({"name": name.strip(), "weight": weight})
        elif "loraloader" in low:
            name = _prompt_value(prompt, inputs.get("lora_name"))
            if isinstance(name, str) and name.strip():
                raw_weight = inputs.get("strength_model", inputs.get("strength", 1))
                weight = _as_number(_prompt_value(prompt, raw_weight))
                loras.append({"name": name.strip(), "weight": weight})

    # Scheduler label(s): the ACTIVE scheduler node's explicit value, or the
    # node class when it has no "scheduler" input (e.g. Flux2Scheduler).
    for node in scheduler_nodes:
        inputs = _prompt_node_inputs(node)
        raw = _prompt_value(prompt, inputs.get("scheduler")) if "scheduler" in inputs else None
        if isinstance(raw, str) and raw.strip():
            schedulers.append(raw.strip())
        else:
            cls = _prompt_node_class(node)
            if cls:
                schedulers.append(cls)

    # Deduplicate while preserving execution order; exact duplicate LoRAs
    # (same name+weight in two slots) are dropped.
    seen_loras = set()
    unique_loras = []
    for lora in loras:
        key = (lora["name"], lora["weight"])
        if key not in seen_loras:
            seen_loras.add(key)
            unique_loras.append(lora)

    return {
        "steps": _unique(steps),
        "samplers": _unique(samplers),
        "schedulers": _unique(schedulers),
        "models": _unique(models),
        "loras": unique_loras,
    }


@app.get("/api/image-info")
def api_image_info(filename: str, type: str = "output", skip_media: bool = False) -> dict:
    """Technical metadata of a generated image or video.

    The fullscreen gallery's ℹ️ button calls this with the ComfyUI filename
    of the currently shown entry. The API prompt is read from the PNG
    metadata ComfyUI's default save node embeds; when the save node does not
    write it (custom save nodes), the prompt is recovered from ComfyUI's
    ``/history`` by matching the filename in the outputs. Either way the
    reported steps/sampler/scheduler/model/LoRAs describe the ACTUAL
    execution — not the parameters of the tab today.

    ``skip_media=1`` skips fetching the file body (videos can be huge): the
    gallery already knows the video dimensions from the <video> element, so
    only the history metadata is needed.
    """
    from urllib.parse import urlencode

    width = height = 0
    chunks: dict[str, str] = {}
    if not skip_media:
        s = _settings()
        url = f"{s.media_base_url}/view?{urlencode({'filename': filename, 'type': type})}"
        try:
            with httpx.Client(timeout=30) as client:
                resp = client.get(url)
                if resp.status_code in (404, 410):
                    raise HTTPException(404, f"{filename} is no longer available")
                resp.raise_for_status()
                data = resp.content
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(502, f"Could not fetch {url}: {e}") from e
        width, height, chunks = _png_image_info(data)
    metadata = {"steps": [], "samplers": [], "schedulers": [], "models": [], "loras": []}
    try:
        prompt = json.loads(chunks.get("prompt", ""))
    except (TypeError, ValueError):
        prompt = None
    source = "png" if isinstance(prompt, dict) else None
    if not isinstance(prompt, dict):
        # The save node may not embed PNG metadata (custom save nodes). The
        # queued API prompt is still in ComfyUI's history, keyed by outputs
        # that reference this filename.
        prompt = _history_prompt_for_filename(filename)
        if isinstance(prompt, dict):
            source = "history"
    if isinstance(prompt, dict):
        metadata = _image_prompt_metadata(prompt)

    return {
        "ok": True,
        "width": width,
        "height": height,
        "has_metadata": isinstance(prompt, dict),
        "metadata_source": source,
        **metadata,
    }


# --------------------------------------------------------------------------- #
# Upload + media proxy
# --------------------------------------------------------------------------- #
@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)) -> dict:
    s = _settings()
    data = await file.read()
    tmp = REPO / "tmp_uploads"
    tmp.mkdir(exist_ok=True)
    path = tmp / (file.filename or "upload.png")
    path.write_bytes(data)
    try:
        from comfy_client import ComfyClient

        with ComfyClient(settings=s) as c:
            filename = c.upload_image(path)
        return {"filename": filename}
    finally:
        path.unlink(missing_ok=True)


@app.get("/media/{filename}")
async def media(filename: str, type: str = "output", range: str | None = Header(default=None)) -> Response:
    """Same-origin proxy of ComfyUI results.

    Streams the body (no full-buffer) and honors HTTP Range headers — a
    <video> element issues range requests to seek/buffer progressively, and
    a full-buffer proxy (previous implementation) made videos unplayable
    until the whole file was downloaded (Wan MP4s are 20MB+, painful on
    vertical/mobile). Videos/images now start rendering while streaming.

    The upstream client must stay ALIVE until Starlette has streamed the
    whole body: the previous implementation returned the StreamingResponse
    inside ``async with httpx.AsyncClient(...)``/``client.stream(...)``
    blocks, which exited (closing the stream and the client) the moment the
    handler returned — BEFORE Starlette iterated ``aiter_bytes()`` — so the
    transfer died mid-body with ``httpx.StreamClosed`` (the browser showed
    NS_ERROR_NET_PARTIAL_NETWORK_TRANSFER even though the upstream served
    the file fully). The client is now created without a context manager and
    closed via BackgroundTask once the response finishes streaming.

    An upstream **404/410** is a real deletion: the response is a **404**
    (never a 502, which is reserved for outages) and the filename is
    broadcast as ``{"deleted": [...]}`` on /ws/events so every open browser
    drops the entry (see gallery.js dropMedia).
    """
    s = _settings()
    url = f"{s.media_base_url}/view?filename={filename}&type={type}"
    headers = {"Range": range} if range else None
    client = httpx.AsyncClient(timeout=120)
    try:
        request = client.build_request("GET", url, headers=headers)
        resp = await client.send(request, stream=True)
    except Exception as e:
        await client.aclose()
        raise HTTPException(502, f"Could not fetch {url}: {e}") from e
    if resp.status_code in (404, 410):
        # ComfyUI's cleanup really removed this file. Answer 404 (NOT 502:
        # an outage and a deletion must stay distinguishable) and tell every
        # open browser, so the galleries' counters, the pane ‹ › navigation
        # and the 🕘 grid drop the entry at once (dropMedia in gallery.js).
        await resp.aclose()
        await client.aclose()
        _broadcast_event({"deleted": [filename]})
        raise HTTPException(404, f"{filename} is no longer available")
    if resp.status_code >= 400:
        await resp.aclose()
        await client.aclose()
        raise HTTPException(502, f"Could not fetch {url}: {resp.status_code}")
    ctype = resp.headers.get("content-type", "application/octet-stream")
    content_range = resp.headers.get("content-range")
    resp_headers = {"Cache-Control": "no-store", "Content-Type": ctype}
    if content_range:
        resp_headers["Content-Range"] = content_range
    if resp.headers.get("accept-ranges"):
        resp_headers["Accept-Ranges"] = resp.headers.get("accept-ranges")
    # Forward the upstream Content-Length so the browser gets a known-size
    # response (not chunked) — needed for <video> seeking/progress. When a
    # Range was requested and the upstream answered 206, this is the length
    # of the partial body (paired with Content-Range above).
    if resp.headers.get("content-length"):
        resp_headers["Content-Length"] = resp.headers["content-length"]
    return StreamingResponse(
        resp.aiter_bytes(),
        status_code=resp.status_code,  # 206 for ranges, 200 otherwise
        media_type=ctype,
        headers=resp_headers,
        background=BackgroundTask(client.aclose),  # close once streaming finishes
    )


# --------------------------------------------------------------------------- #
# Settings (for the 🎨 menu — B4 persists from here)
# --------------------------------------------------------------------------- #
@app.get("/api/settings")
def api_settings() -> dict:
    s = _settings()
    return {
        "comfyui_base_url": s.comfyui_base_url,
        "media_base_url": s.media_base_url,
        "has_api_key": bool(s.api_key),
        "prompt_refiner_base_url": s.prompt_refiner_base_url,
        "prompt_refiner_model": s.prompt_refiner_model,
        "prompt_refiner_system_prompt": s.prompt_refiner_system_prompt,
    }


@app.post("/api/settings")
def api_settings_update(body: dict) -> dict:
    """Persist global settings from the 🎨 dropdown (B4).

    Accepts any subset of {comfyui_base_url, comfyui_media_base_url,
    prompt_refiner_base_url, prompt_refiner_model,
    prompt_refiner_system_prompt}; empty strings
    clear the override (media falls back to the server URL; the refiner
    base URL empty disables the 🪄 refine button; an empty model selects
    the router's first model).
    """
    s = _settings()
    if "comfyui_base_url" in body:
        value = str(body["comfyui_base_url"]).strip()
        if not value:
            raise HTTPException(400, "comfyui_base_url must not be empty")
        s.set_base_url(value)
    if "comfyui_media_base_url" in body:
        s.set_media_base_url(str(body["comfyui_media_base_url"]).strip())
    if "prompt_refiner_base_url" in body:
        s.set_refiner_base_url(str(body["prompt_refiner_base_url"]).strip())
    if "prompt_refiner_model" in body:
        s.set_refiner_model(str(body["prompt_refiner_model"]).strip())
    if "prompt_refiner_system_prompt" in body:
        s.set_refiner_system_prompt(str(body["prompt_refiner_system_prompt"]))
    return {
        "comfyui_base_url": s.comfyui_base_url,
        "media_base_url": s.media_base_url,
        "has_api_key": bool(s.api_key),
        "prompt_refiner_base_url": s.prompt_refiner_base_url,
        "prompt_refiner_model": s.prompt_refiner_model,
        "prompt_refiner_system_prompt": s.prompt_refiner_system_prompt,
    }


@app.get("/api/refiner-models")
def api_refiner_models() -> dict:
    """Model ids served by the llama.cpp router (GET /v1/models proxy).

    Returns ``{"models": [...], "default": "first id"}`` where default
    is what the refiner uses when the model setting is empty (the first
    model NOT flagged in REFINER_EXCLUDE). ``models`` is [] when the
    refiner is not configured; other failures bubble as a 400.
    """
    from prompt_refiner import RefinerError, RefinerUnavailable, list_models, resolve_model

    s = _settings()
    try:
        models = list_models(s)
        default = resolve_model(s) if models else ""
    except RefinerUnavailable:
        return {"models": [], "default": ""}
    except RefinerError as e:
        raise HTTPException(400, str(e)) from e
    return {"models": models, "default": default}


@app.post("/api/refine-prompt")
def api_refine_prompt(body: dict):
    """Refine a prompt via the llama-server refiner (OpenAI-compatible).

    Body: ``{"prompt": "...", "system_prompt": "..."?, "stream": bool?}``.
    With ``stream`` true it returns a Server-Sent-Events stream of the
    refined prompt deltas (``data: {\"delta\": \"...\"}``) so the UI can
    show the refinement evolving live and cancel mid-stream; otherwise it
    returns ``{"refined": "..."}``. Failures are a 400 with a user-facing
    message.
    """
    from prompt_refiner import RefinerError, RefinerUnavailable, refine_prompt, stream_refine_prompt

    s = _settings()
    prompt = str(body.get("prompt", ""))
    system_prompt = body.get("system_prompt")
    if body.get("stream"):
        try:
            gen = stream_refine_prompt(s, prompt, system_prompt)
        except (RefinerUnavailable, RefinerError) as e:
            raise HTTPException(400, str(e)) from e
        return StreamingResponse(_refine_event_stream(gen), media_type="text/event-stream")
    try:
        refined = refine_prompt(s, prompt, system_prompt)
    except RefinerUnavailable as e:
        raise HTTPException(400, str(e)) from e
    except RefinerError as e:
        raise HTTPException(400, str(e)) from e
    return {"refined": refined}


def _refine_event_stream(gen):
    """Yield an SSE event stream from a refine delta generator.

    Each delta/meta item becomes a ``data: {...}`` event; a final
    ``{"done": true}`` closes the stream; a RefinerError mid-stream
    becomes a ``{"error": ...}`` event. GeneratorExit (client disconnect /
    cancel) closes the underlying llama stream.
    """
    try:
        for item in gen:
            if isinstance(item, dict) and "delta" in item:
                yield f"data: {json.dumps({'delta': item['delta']})}\n\n"
            elif isinstance(item, dict) and "meta" in item:
                yield f"data: {json.dumps({'meta': item['meta']})}\n\n"
        yield f"data: {json.dumps({'done': True})}\n\n"
    except RefinerError as e:
        yield f"data: {json.dumps({'error': str(e)[:300]})}\n\n"
    except GeneratorExit:
        gen.close()  # client disconnected / cancelled — close llama stream
        raise



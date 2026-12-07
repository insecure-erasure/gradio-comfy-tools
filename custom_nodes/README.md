# Project-linked ComfyUI custom nodes

This directory holds ComfyUI custom nodes that are linked to this project but
kept as independent git repositories (subrepos). Each child directory is its
own repo, so its history and remote can evolve separately from the web app.

Currently:

- `wan_clip_bridge/` — bridges `WANVIDIMAGE_CLIPEMBEDS` to the core
  `CLIP_VISION_OUTPUT` used by the core Wan `WanImageToVideo` node.

## Install

Symlink or copy the child folder into ComfyUI's custom nodes directory and
restart ComfyUI:

```bash
ln -s /path/to/project/custom_nodes/wan_clip_bridge \
      /path/to/ComfyUI/custom_nodes/wan_clip_bridge
```

The parent repository tracks each child as a gitlink. Cloning the parent does
not fetch the child repository: clone or update each subrepo separately from
its own remote.

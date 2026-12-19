"""Small helpers for the live Bot screen window.

The bot stores the latest JPEG frame and one action line in memory.  The UI
polls that snapshot once per second and asks Pillow to decode the JPEG only on
the Tk thread.  No frame is written to disk.
"""

import io

LIVE_REFRESH_MS = 1000
LIVE_ACTION_LIMIT = 160


def clean_action(value, limit=LIVE_ACTION_LIMIT):
    line = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    if limit and len(line) > int(limit):
        line = line[: max(1, int(limit) - 1)] + "…"
    return line


def format_live_status(snapshot, tr):
    """One readable line for the popup: action, idle note or frame state."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    action = clean_action(snapshot.get("action"))
    if action:
        return action
    if snapshot.get("running"):
        return tr("live.screen.action_working")
    if snapshot.get("browser_ready"):
        return tr("live.screen.idle")
    return tr("live.screen.waiting")


def frame_fit_size(source_width, source_height, box_width, box_height):
    """Size of the frame on screen: fit the box, never upscale the source."""
    try:
        source_w = int(source_width)
        source_h = int(source_height)
        box_w = int(box_width)
        box_h = int(box_height)
    except (TypeError, ValueError):
        return 0, 0
    if source_w <= 0 or source_h <= 0:
        return 0, 0
    if box_w <= 0 or box_h <= 0:
        return source_w, source_h
    factor = min(box_w / source_w, box_h / source_h, 1.0)
    width = max(1, min(source_w, int(round(source_w * factor))))
    height = max(1, min(source_h, int(round(source_h * factor))))
    return width, height


def decode_frame(frame_bytes, max_width=720, max_height=420):
    """Decode one PNG/JPEG frame and fit it to the display box, never upscale.

    Downscaling always uses Lanczos so small text stays sharp.  A source that
    is already smaller than the display box keeps its own pixels.
    """
    if not frame_bytes:
        return None
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(frame_bytes))
        image.load()
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGB")
        target = frame_fit_size(image.width, image.height, max_width, max_height)
        if target[0] > 0 and target != image.size:
            resampling = getattr(Image, "Resampling", Image)
            image = image.resize(target, resampling.LANCZOS)
        return image
    except Exception:
        return None

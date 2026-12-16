"""Small helpers for the live Bot screen window.

The bot stores the latest JPEG frame and one action line in memory.  The UI
polls that snapshot once per second and asks Pillow to decode the JPEG only on
the Tk thread.  No frame is written to disk.
"""

import io

LIVE_REFRESH_MS = 1000
LIVE_FRAME_TIMEOUT = 3.0
LIVE_FRAME_QUALITY = 55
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


def decode_frame(frame_bytes, max_width=720, max_height=420):
    """Decode one JPEG/PNG frame and fit it to the popup, or return ``None``."""
    if not frame_bytes:
        return None
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(frame_bytes))
        image.load()
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGB")
        if max_width and max_height:
            image.thumbnail((int(max_width), int(max_height)))
        return image
    except Exception:
        return None

"""Entry point used by PyInstaller (and `python main.py` during development)."""

import sys

# Set process DPI awareness before any Tk/CTk import touches the display so the
# whole process renders at real pixels on 125%, 150% and 200% Windows scaling.
from client.orbit import ui as _ui

_ui.enable_windows_dpi_awareness()

from client.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

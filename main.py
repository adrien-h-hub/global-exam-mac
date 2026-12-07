"""Entry point used by PyInstaller (and `python main.py` during development)."""

import sys

from client.app import main

if __name__ == "__main__":
    sys.exit(main())

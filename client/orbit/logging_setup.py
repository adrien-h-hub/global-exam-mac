"""Rotating file log for the packaged app and the support bundle.

A ``--windowed`` .app has no console, so ``config.emit`` used to discard every
diagnostic line. When logging is configured its sink tees output to
``~/Library/Application Support/OrbitAutoPilot/orbitautopilot.log``, keeping the
last few hundred kilobytes available for "Export Support Bundle".
"""

import logging
import os
from logging.handlers import RotatingFileHandler

from . import config

LOGGER_NAME = "orbitautopilot"
DEFAULT_FILENAME = "orbitautopilot.log"
DEFAULT_MAX_BYTES = 512 * 1024
DEFAULT_BACKUPS = 3


class _PrivateRotatingFileHandler(RotatingFileHandler):
    """Rotating handler that keeps the active log file owner-only."""

    def _open(self):
        stream = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return stream


def configure(
    directory=None,
    filename=DEFAULT_FILENAME,
    level=logging.INFO,
    max_bytes=DEFAULT_MAX_BYTES,
    backups=DEFAULT_BACKUPS,
):
    """Install a rotating handler and tee ``config.emit`` into it.

    Returns the log path. Calling it again replaces the previous handler instead
    of duplicating every line.
    """
    directory = directory or os.path.dirname(config.LOG_PATH)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    path = os.path.join(directory, filename)

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    handler = _PrivateRotatingFileHandler(
        path, maxBytes=int(max_bytes), backupCount=int(backups), encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)

    def sink(line):
        if line:
            logger.info(line)

    config.set_log_sink(sink)
    return path


def shutdown():
    """Remove the sink and close handlers (used by tests and orderly exits)."""
    config.set_log_sink(None)
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

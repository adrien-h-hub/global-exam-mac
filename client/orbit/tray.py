"""System tray (Windows) / menu bar (macOS) icon for background mode.

Uses the free ``pystray`` package with Pillow (already a dependency).  Both
imports are lazy so the unit suite and ``--self-test`` keep working on a
machine without a tray, and any backend error leaves the app usable with the
explicit Quit button.
"""

import os

from . import config, i18n

TRAY_ID = "global-exam-bot"


def _label(tr, key, fallback):
    try:
        return str(tr(key))
    except Exception:
        return fallback


def tray_image():
    """App logo when bundled, otherwise a simple generated orange mark."""
    try:
        from PIL import Image, ImageDraw

        candidates = (
            ("assets", "icon_1024.png"),
            ("assets", "launcher_logo.png"),
            ("icon_1024.png",),
            ("client", "assets", "icon_1024.png"),
        )
        for parts in candidates:
            path = config.resolve_resource_path(*parts)
            if path and os.path.isfile(path):
                try:
                    return Image.open(path).convert("RGBA")
                except Exception:
                    continue
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((4, 4, 60, 60), fill=(22, 33, 43, 255))
        draw.ellipse((13, 13, 51, 51), outline=(242, 140, 40, 255), width=5)
        draw.rectangle((28, 20, 36, 44), fill=(255, 255, 255, 255))
        return image
    except Exception:
        return None


def build_menu(pystray_module, on_show, on_quit, tr=None):
    """Create the tray menu with Show and Quit items."""
    tr = tr or i18n.t
    show_label = _label(tr, "tray.show", "Show Global Exam Bot")
    quit_label = _label(tr, "tray.quit", "Quit")
    menu_cls = getattr(pystray_module, "Menu", None)
    item_cls = getattr(pystray_module, "MenuItem", None)
    if menu_cls is None or item_cls is None:
        return None

    def show(icon=None, item=None):
        try:
            on_show()
        except Exception:
            pass

    def quit_app(icon=None, item=None):
        try:
            on_quit()
        except Exception:
            pass

    return menu_cls(
        item_cls(show_label, show, default=True),
        item_cls(quit_label, quit_app),
    )


class TrayController:
    """Owns one pystray icon and forwards Show/Quit safely to the app."""

    def __init__(
        self,
        on_show,
        on_quit,
        *,
        title=None,
        tr=None,
        image_factory=None,
        icon_id=TRAY_ID,
    ):
        self.on_show = on_show
        self.on_quit = on_quit
        self.title = title or config.DISPLAY_NAME
        self.tr = tr or i18n.t
        self.image_factory = image_factory or tray_image
        self.icon_id = icon_id
        self._icon = None
        self.error = ""

    @property
    def running(self):
        return self._icon is not None

    def start(self, pystray_module=None):
        if self._icon is not None:
            return True
        try:
            if pystray_module is None:
                import pystray as pystray_module
        except Exception as exc:
            self.error = f"pystray unavailable: {exc.__class__.__name__}"
            return False
        try:
            image = self.image_factory()
            if image is None:
                self.error = "tray image unavailable"
                return False
            menu = build_menu(pystray_module, self.on_show, self.on_quit, self.tr)
            icon_cls = getattr(pystray_module, "Icon", None)
            if icon_cls is None:
                self.error = "pystray Icon unavailable"
                return False
            icon = icon_cls(self.icon_id, image, self.title, menu)
            try:
                icon.run_detached()
            except AttributeError:
                icon.run()
            self._icon = icon
            return True
        except Exception as exc:
            self.error = f"{exc.__class__.__name__}: {exc}"
            self._icon = None
            return False

    def stop(self):
        icon = self._icon
        self._icon = None
        if icon is None:
            return False
        try:
            icon.stop()
        except Exception:
            pass
        return True

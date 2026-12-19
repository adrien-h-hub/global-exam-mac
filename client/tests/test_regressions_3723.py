"""Regression tests for 3.7.23: crisp live view and result-page pop-in."""

import asyncio
import io
import sys
import types
from pathlib import Path

from PIL import Image

from client import app
from client.orbit import globalexam, liveview
from client.tests.test_engine_recovery import make_controller

RESULT_URL = "https://general.global-exam.com/activity/12/result"
ACTIVITY_URL = "https://general.global-exam.com/activity/12/content/3"


def _no_sleep(_seconds):
    async def done():
        return None

    return done()


def _png_bytes(width=1440, height=900):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (240, 240, 240)).save(buffer, format="PNG")
    return buffer.getvalue()


# -- 1. Live view: real pixels, high-quality downscale only -------------------


def test_frame_fit_size_never_upscales_and_keeps_aspect_ratio():
    assert liveview.frame_fit_size(1440, 900, 960, 600) == (960, 600)
    assert liveview.frame_fit_size(1440, 900, 2880, 1800) == (1440, 900)
    assert liveview.frame_fit_size(40, 30, 400, 400) == (40, 30)
    assert liveview.frame_fit_size(1440, 900, 0, 0) == (1440, 900)
    assert liveview.frame_fit_size(0, 0, 100, 100) == (0, 0)


def test_decode_frame_downscales_with_lanczos_and_never_upscales():
    frame = _png_bytes()
    small = liveview.decode_frame(frame, max_width=672, max_height=420)
    assert small is not None and small.size == (672, 420)
    native = liveview.decode_frame(frame, max_width=2880, max_height=1800)
    assert native is not None and native.size == (1440, 900)


def test_capture_live_frame_uses_lossless_png_and_keeps_the_frame():
    controller = make_controller()
    seen = []

    class Page:
        url = ACTIVITY_URL

        async def screenshot(self, **kwargs):
            seen.append(dict(kwargs))
            if kwargs.get("type") == "png":
                return b"png-frame"
            raise RuntimeError("PNG must be requested first")

    controller.page = Page()
    assert asyncio.run(controller.capture_live_frame()) is True
    assert seen[0]["type"] == "png"
    assert "quality" not in seen[0]
    assert controller.live_view_snapshot()["frame"] == b"png-frame"


def test_capture_live_frame_falls_back_to_high_quality_jpeg():
    controller = make_controller()
    seen = []

    class Page:
        url = ACTIVITY_URL

        async def screenshot(self, **kwargs):
            seen.append(dict(kwargs))
            if kwargs.get("type") == "png":
                raise RuntimeError("png unsupported")
            if kwargs.get("type") == "jpeg":
                return b"jpeg-frame"
            raise RuntimeError("unexpected")

    controller.page = Page()
    assert asyncio.run(controller.capture_live_frame()) is True
    assert [item.get("type") for item in seen] == ["png", "jpeg"]
    assert seen[1]["quality"] >= 90
    assert controller.live_view_snapshot()["frame"] == b"jpeg-frame"


def test_live_paint_decodes_at_the_real_label_size_and_redraws_on_resize(monkeypatch):
    calls = []

    def fake_decode(frame, max_width=0, max_height=0):
        calls.append(
            {"frame": frame, "max_width": max_width, "max_height": max_height}
        )
        return types.SimpleNamespace(id=len(calls), size=(max_width, max_height))

    import PIL

    fake_image_tk = types.ModuleType("PIL.ImageTk")
    fake_image_tk.PhotoImage = lambda image: f"photo:{image.id}"
    monkeypatch.setitem(sys.modules, "PIL.ImageTk", fake_image_tk)
    monkeypatch.setattr(PIL, "ImageTk", fake_image_tk, raising=False)
    monkeypatch.setattr(liveview, "decode_frame", fake_decode)

    class FrameLabel:
        def __init__(self):
            self.width = 960
            self.height = 600
            self.kwargs = {}

        def winfo_width(self):
            return self.width

        def winfo_height(self):
            return self.height

        def configure(self, **kwargs):
            self.kwargs.update(kwargs)

    label = FrameLabel()
    dashboard = types.SimpleNamespace(
        _live_frame_lbl=label,
        _live_action_lbl=None,
        _live_photo=None,
        _live_frame_data=None,
        _live_frame_key=None,
        _tr=lambda key, **kwargs: key,
    )
    for name in ("_paint_live_snapshot", "_live_frame_box"):
        setattr(
            dashboard,
            name,
            types.MethodType(getattr(app.GlobalExamDashboard, name), dashboard),
        )

    dashboard._paint_live_snapshot({"frame": b"frame"})
    assert calls == [
        {"frame": b"frame", "max_width": 960, "max_height": 600}
    ]
    assert label.kwargs["image"] == "photo:1"

    # Same frame and same box: no decode again.
    dashboard._paint_live_snapshot({"frame": b"frame"})
    assert len(calls) == 1

    # Window resize: decode again for the new real size.
    label.width, label.height = 1200, 700
    dashboard._paint_live_snapshot({"frame": b"frame"})
    assert calls[-1] == {"frame": b"frame", "max_width": 1200, "max_height": 700}
    assert dashboard._live_photo == "photo:2"


def test_live_view_window_and_dpi_wiring():
    root = Path(__file__).resolve().parents[2]
    app_source = (root / "client" / "app.py").read_text(encoding="utf-8")
    assert "def _live_frame_box" in app_source
    assert "winfo_width" in app_source
    assert '"live.screen", 1280, 900, 640, 480' in app_source
    assert "ui.enable_windows_dpi_awareness()" in app_source
    launcher_source = (root / "launcher.py").read_text(encoding="utf-8")
    assert "SetProcessDpiAwarenessContext" in launcher_source
    live_source = (root / "client" / "orbit" / "liveview.py").read_text(
        encoding="utf-8"
    )
    assert "def frame_fit_size" in live_source
    assert "LANCZOS" in live_source
    engine_source = (root / "client" / "orbit" / "engine.py").read_text(
        encoding="utf-8"
    )
    assert '"type": "png"' in engine_source
    assert "quality=55" not in engine_source


class FakeAwareness:
    def __init__(self, result=True, raises=False):
        self.result = result
        self.raises = raises
        self.calls = []
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        self.calls.append(args)
        if self.raises:
            raise OSError("unsupported")
        return self.result


def test_launcher_dpi_awareness_prefers_per_monitor_v2_then_falls_back(monkeypatch):
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "launcher.py"
    spec = importlib.util.spec_from_file_location("root_installer_launcher", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    context = FakeAwareness(True)
    shcore = FakeAwareness(True)
    user32 = types.SimpleNamespace(
        SetProcessDpiAwarenessContext=context,
        SetProcessDPIAware=FakeAwareness(True),
    )
    fake_ctypes = types.SimpleNamespace(
        windll=types.SimpleNamespace(
            user32=user32, shcore=types.SimpleNamespace(SetProcessDpiAwareness=shcore)
        ),
        c_void_p=lambda value: ("ptr", value),
        c_bool=bool,
    )
    monkeypatch.setattr(module.platform, "system", lambda: "Windows")
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    module.enable_dpi_awareness()
    assert context.calls == [(("ptr", -4),)]
    assert shcore.calls == []

    context2 = FakeAwareness(raises=True)
    shcore2 = FakeAwareness(True)
    fake_ctypes.windll.user32.SetProcessDpiAwarenessContext = context2
    fake_ctypes.windll.shcore.SetProcessDpiAwareness = shcore2
    module.enable_dpi_awareness()
    assert shcore2.calls == [(2,)]


# -- 2. Result page guide pop-in ---------------------------------------------


class ResultPopupPage:
    """Models the result page with a 'Passer à la suite' guide pop-in."""

    def __init__(self, url=RESULT_URL):
        self.url = url
        self.dismissed = False
        self.payloads = []

    async def evaluate(self, script, payload=None):
        assert script == globalexam._POPUP_CLOSE_SCRIPT
        self.payloads.append(dict(payload or {}))
        if payload and payload.get("resultPage") and not self.dismissed:
            self.dismissed = True
            return {
                "closed": True,
                "selector": "result-skip",
                "label": "passer a la suite",
            }
        return {"closed": False}


def test_dismiss_result_popups_clicks_passer_a_la_suite_on_result_page():
    logs = []
    page = ResultPopupPage()
    closed = asyncio.run(
        globalexam.dismiss_result_popups(page, log=logs.append, sleep=_no_sleep)
    )
    assert closed == 1
    assert page.dismissed is True
    assert page.payloads[0].get("resultPage") is True
    assert page.payloads[0].get("protectActivity") is True
    assert any("Passer" in line or "passer" in line for line in logs)

    # The regular pop-up pass keeps the page-level result skip for later,
    # after the result page has been counted.
    page2 = ResultPopupPage()
    asyncio.run(globalexam.close_popups(page2, sleep=_no_sleep))
    assert page2.payloads[0].get("resultPage") is None
    assert page2.dismissed is False


def test_dismiss_result_popups_never_runs_on_an_activity_page():
    page = ResultPopupPage(url=ACTIVITY_URL)
    assert (
        asyncio.run(globalexam.dismiss_result_popups(page, sleep=_no_sleep)) == 0
    )
    assert page.payloads == []


def test_engine_dismiss_result_popups_wiring():
    logs = []
    controller = make_controller(logs=logs)
    controller.page = ResultPopupPage()
    assert asyncio.run(controller.dismiss_result_popups()) == 1
    assert controller.page.dismissed is True

    controller.page = ResultPopupPage(url=ACTIVITY_URL)
    assert asyncio.run(controller.dismiss_result_popups()) == 0

    source = open("client/orbit/engine.py", encoding="utf-8").read()
    assert "async def dismiss_result_popups" in source
    assert "await self.dismiss_result_popups()" in source
    popup_source = open("client/orbit/globalexam.py", encoding="utf-8").read()
    assert "RESULT_POPUP_LABELS" in popup_source
    assert "RESULT_RETURN_LABELS" in popup_source
    assert popup_source.count("passer a la suite") >= 2


def test_result_page_popup_script_handles_popin_and_passer_a_la_suite():
    script = globalexam._POPUP_CLOSE_SCRIPT
    assert "resultPage" in script
    assert "passer a la suite" in script
    assert "popin-tuto-skip" in script
    assert "result-skip" in script
    assert "dialogLooksLikePopup" in script
    assert "question" in script


class ResultBackPage:
    def __init__(self):
        self.url = RESULT_URL

    def locator(self, _selector):
        return types.SimpleNamespace(count=lambda: 0)

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    async def evaluate(self, script, payload=None):
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            return {"closed": False}
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            labels = list((payload or {}).get("labels") or [])
            if "Retour au parcours" in labels:
                self.url = globalexam.LEVELS_URL
                return {
                    "clicked": True,
                    "text": "Retour au parcours",
                    "selector": "",
                }
            return {"clicked": False}
        return None


def test_open_levels_page_clicks_retour_au_parcours_from_result_page():
    logs = []
    page = ResultBackPage()
    assert (
        asyncio.run(globalexam._open_levels_page(page, log=logs.append, sleep=_no_sleep))
        is True
    )
    assert page.url == globalexam.LEVELS_URL
    assert any("Retour au parcours" in line for line in logs)

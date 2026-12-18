"""High-DPI helpers: Windows awareness, window scaling, geometry and canvases."""

import sys
import types

import pytest

from client import app
from client.orbit import cadran_widgets, ui


class FakeAwarenessFunction:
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


def _fake_ctypes(context=None, shcore=None, system_aware=None):
    user32 = types.SimpleNamespace()
    if context is not None:
        user32.SetProcessDpiAwarenessContext = context
    if system_aware is not None:
        user32.SetProcessDPIAware = system_aware
    shcore_ns = types.SimpleNamespace()
    if shcore is not None:
        shcore_ns.SetProcessDpiAwareness = shcore
    return types.SimpleNamespace(
        windll=types.SimpleNamespace(user32=user32, shcore=shcore_ns),
        c_void_p=lambda value: ("ptr", value),
        c_bool=bool,
    )


def test_windows_dpi_awareness_prefers_per_monitor_v2(monkeypatch):
    context = FakeAwarenessFunction(True)
    shcore = FakeAwarenessFunction(True)
    system_aware = FakeAwarenessFunction(True)
    fake = _fake_ctypes(context=context, shcore=shcore, system_aware=system_aware)
    monkeypatch.setattr(ui.platform, "system", lambda: "Windows")
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    assert ui.enable_windows_dpi_awareness() is True
    assert len(context.calls) == 1
    assert context.calls[0] == (("ptr", -4),)
    assert context.argtypes == [fake.c_void_p]
    assert context.restype is fake.c_bool
    assert shcore.calls == []
    assert system_aware.calls == []


def test_windows_dpi_awareness_falls_back_to_shcore_then_system(monkeypatch):
    context = FakeAwarenessFunction(raises=True)
    shcore = FakeAwarenessFunction(True)
    system_aware = FakeAwarenessFunction(True)
    fake = _fake_ctypes(context=context, shcore=shcore, system_aware=system_aware)
    monkeypatch.setattr(ui.platform, "system", lambda: "Windows")
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    assert ui.enable_windows_dpi_awareness() is True
    assert shcore.calls == [(2,)]
    assert system_aware.calls == []

    context2 = FakeAwarenessFunction(False)
    shcore2 = FakeAwarenessFunction(raises=True)
    system_aware.calls.clear()
    fake2 = _fake_ctypes(
        context=context2, shcore=shcore2, system_aware=system_aware
    )
    monkeypatch.setitem(sys.modules, "ctypes", fake2)
    assert ui.enable_windows_dpi_awareness() is True
    assert shcore2.calls == [(2,)]
    assert system_aware.calls == [()]


def test_windows_dpi_awareness_not_used_on_other_platforms(monkeypatch):
    monkeypatch.setattr(ui.platform, "system", lambda: "Darwin")
    assert ui.enable_windows_dpi_awareness() is False
    monkeypatch.setattr(ui.platform, "system", lambda: "Linux")
    assert ui.enable_windows_dpi_awareness() is False


def test_window_scale_reads_ctk_scaling_and_sanitises():
    class Root:
        def __init__(self, value):
            self.value = value

        def _get_window_scaling(self):
            if isinstance(self.value, Exception):
                raise self.value
            return self.value

    assert ui.window_scale(None) == 1.0
    for value in (1.0, 1.25, 1.5, 2.0):
        assert ui.window_scale(Root(value)) == value
    assert ui.window_scale(Root(0)) == 1.0
    assert ui.window_scale(Root(-2)) == 1.0
    assert ui.window_scale(Root(float("nan"))) == 1.0
    assert ui.window_scale(Root(99)) == 4.0
    assert ui.window_scale(Root(RuntimeError("no"))) == 1.0


def test_geometry_origin_scaling_round_trip():
    assert ui.scale_geometry_origin("1120x760+100+50", 1.0) == "1120x760+100+50"
    assert ui.scale_geometry_origin("1120x760+100+50", 1.25) == "1120x760+125+62"
    assert ui.scale_geometry_origin("920x481+10+14", 2.0) == "920x481+20+28"
    assert ui.unscale_geometry_origin("1120x760+125+62", 1.25) == "1120x760+100+50"
    assert ui.unscale_geometry_origin("920x481+20+28", 2.0) == "920x481+10+14"
    assert ui.unscale_geometry_origin("broken", 2.0) is None
    assert ui.scale_geometry_origin("broken", 2.0) is None


@pytest.mark.parametrize(
    "screen, scale, expected_full, expected_min",
    [
        ((1920, 1080), 1.0, (1120, 760), (1080, 620)),
        ((1920, 1080), 1.25, (1120, 760), (1080, 620)),
        ((1920, 1080), 1.5, (1120, 641), (1080, 620)),
        ((1920, 1080), 2.0, (920, 481), (920, 481)),
        ((2560, 1440), 2.0, (1120, 661), (1080, 620)),
        ((1366, 768), 1.25, (1053, 520), (1053, 520)),
    ],
)
def test_dashboard_geometry_fits_the_logical_screen_at_each_scale(
    screen, scale, expected_full, expected_min
):
    screen_w, screen_h = screen
    full, minimum, normal = app.dashboard_geometry(screen_w, screen_h, scale=scale)
    assert full == expected_full
    assert minimum == expected_min
    parsed = ui.parse_geometry(normal)
    assert parsed is not None
    assert parsed["width"] <= full[0] and parsed["height"] <= full[1]
    # Physical window must stay on screen: width/height scale, origin is physical.
    physical_w = parsed["width"] * scale
    physical_h = parsed["height"] * scale
    assert parsed["x"] >= 0 and parsed["y"] >= 0
    assert parsed["x"] + physical_w <= screen_w + 1
    assert parsed["y"] + physical_h <= screen_h + 1


def test_dashboard_geometry_keeps_saved_logical_position_at_new_scale():
    full, minimum, normal = app.dashboard_geometry(
        1920, 1080, "1100x630+60+40", scale=1.5
    )
    parsed = ui.parse_geometry(normal)
    assert parsed["width"] == 1100 and parsed["height"] == 630
    assert parsed["x"] == 90 and parsed["y"] == 45
    assert full == (1120, 641) and minimum == (1080, 620)
    assert parsed["x"] + parsed["width"] * 1.5 <= 1920 + 1
    assert parsed["y"] + parsed["height"] * 1.5 <= 1080 + 1
    # A saved size too large for this screen is clamped in logical units.
    _, minimum2, normal2 = app.dashboard_geometry(
        1920, 1080, "2000x1200+9999+9999", scale=2.0
    )
    parsed2 = ui.parse_geometry(normal2)
    assert minimum2 == (920, 481)
    assert parsed2["width"] <= 920 and parsed2["height"] <= 481
    assert parsed2["x"] >= 0 and parsed2["y"] >= 0
    assert parsed2["x"] + parsed2["width"] * 2.0 <= 1920 + 1
    assert parsed2["y"] + parsed2["height"] * 2.0 <= 1080 + 1


def test_canvas_scaled_fonts_use_pixel_sizes_like_ctk():
    font = ("DejaVu Sans", 11, "bold")
    assert cadran_widgets._scaled_font(font, 1.0) == ("DejaVu Sans", -11, "bold")
    assert cadran_widgets._scaled_font(font, 1.25) == ("DejaVu Sans", -14, "bold")
    assert cadran_widgets._scaled_font(font, 1.5) == ("DejaVu Sans", -16, "bold")
    assert cadran_widgets._scaled_font(font, 2.0) == ("DejaVu Sans", -22, "bold")
    assert cadran_widgets._scaled_font("bad", 2.0) == "bad"
    assert app._scaled_canvas_font("body", 10, "bold", 2.0)[1] == -20


def test_scaled_canvas_layout_options_follow_widget_scale():
    canvas = object.__new__(cadran_widgets._ScaledCanvas)
    canvas._scale = 1.5
    packed = canvas._scaled_layout_kwargs({"padx": (0, 6), "pady": 4, "fill": "x"})
    assert packed["padx"] == (0.0, 9.0)
    assert packed["pady"] == 6.0
    assert packed["fill"] == "x"
    placed = canvas._scaled_layout_kwargs(
        {"x": 12, "y": 8, "width": 48, "height": 40, "anchor": "nw"}, placement=True
    )
    assert placed == {
        "x": 18.0,
        "y": 12.0,
        "width": 72,
        "height": 60,
        "anchor": "nw",
    }
    scaled_text = canvas._scaled_layout_kwargs({"padx": "bad", "x": None})
    assert scaled_text["padx"] == "bad" and scaled_text["x"] is None


def test_window_geometry_save_uses_logical_origin():
    class Window:
        def __init__(self, geometry, scale):
            self._geometry = geometry
            self._scale = scale

        def geometry(self):
            return self._geometry

        def _get_window_scaling(self):
            return self._scale

    assert app._logical_window_geometry(Window("1120x760+150+60", 1.5)) == (
        "1120x760+100+40"
    )
    assert app._logical_window_geometry(Window("920x481+20+28", 2.0)) == (
        "920x481+10+14"
    )
    assert app._logical_window_geometry(Window("broken", 2.0)) == "broken"

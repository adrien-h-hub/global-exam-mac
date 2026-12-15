import json
import stat

import pytest

from client.orbit import macos, ui


class Result:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def test_state_aliases_map_to_badge_states():
    assert ui.normalise_state("online") == "ok"
    assert ui.normalise_state("DEGRADED") == "warn"
    assert ui.normalise_state("working") == "busy"
    assert ui.normalise_state("offline") == "error"
    assert ui.normalise_state("something odd") == "idle"
    assert ui.normalise_state(None) == "idle"


def test_invalid_appearance_and_state_fall_back():
    assert ui.normalise_appearance("sepia") == "dark"
    assert ui.normalise_appearance("LIGHT") == "light"
    assert ui.badge_palette("nonsense", "dark") == ui.badge_palette("idle", "dark")


def test_every_badge_state_has_distinct_colours():
    for appearance in ui.APPEARANCES:
        palettes = {state: ui.badge_palette(state, appearance) for state in ("ok", "warn", "error", "idle", "busy")}
        assert len({tuple(sorted(palette.items())) for palette in palettes.values()}) == 5
        for palette in palettes.values():
            assert set(palette) == {"dot", "text", "background", "border"}
            assert all(value.startswith("#") for value in palette.values())


def test_text_colours_are_readable_per_appearance():
    assert ui.text_color("success", "dark") == "#5AD6A1"
    assert ui.text_color("success", "light") == "#0F8A62"
    assert ui.text_color("unknown-role", "light") == ui.text_color("muted", "light")


def test_resolve_appearance_uses_user_choice_then_system():
    assert ui.resolve_appearance("light", runner=lambda *a, **k: Result("Dark"), is_mac=True) == "light"
    assert ui.resolve_appearance("dark", runner=lambda *a, **k: Result("Light"), is_mac=True) == "dark"
    assert ui.resolve_appearance("system", runner=lambda *a, **k: Result("Dark"), is_mac=True) == "dark"
    assert ui.resolve_appearance("nonsense", runner=lambda *a, **k: Result("Dark"), is_mac=True) == "dark"


def test_detect_appearance_prefers_the_environment_override(monkeypatch):
    monkeypatch.setenv("ORBIT_APPEARANCE", "light")
    assert ui.detect_appearance(is_mac=True, environ={"ORBIT_APPEARANCE": "light"}) == "light"


def test_detect_appearance_returns_dark_off_mac():
    assert ui.detect_appearance(runner=lambda *a, **k: Result("Dark"), is_mac=False) == "dark"


def test_detect_appearance_reads_the_macos_defaults_domain():
    assert ui.detect_appearance(runner=lambda *a, **k: Result("Dark\n"), is_mac=True) == "dark"
    # A missing AppleInterfaceStyle key exits non-zero; that means light mode.
    assert ui.detect_appearance(runner=lambda *a, **k: Result("", 1), is_mac=True) == "light"


def test_detect_appearance_survives_a_missing_defaults_binary():
    def runner(*args, **kwargs):
        raise OSError("defaults missing")

    assert ui.detect_appearance(runner=runner, is_mac=True) == "dark"


def test_ease_out_cubic_clamps_and_ends_at_one():
    assert ui.ease_out_cubic(-1) == 0.0
    assert ui.ease_out_cubic(0) == 0.0
    assert ui.ease_out_cubic(1) == 1.0
    assert ui.ease_out_cubic(2) == 1.0
    assert ui.ease_out_cubic("nope") == 0.0
    midpoint = ui.ease_out_cubic(0.5)
    assert 0.8 < midpoint < 0.9


def test_progress_steps_start_end_and_monotonic():
    steps = ui.progress_steps(0.0, 1.0, 8)
    assert len(steps) == 9
    assert steps[0] == 0.0
    assert steps[-1] == 1.0
    assert steps == sorted(steps)
    assert ui.progress_steps(0.4, 0.4, 5) == [0.4]
    assert ui.progress_steps(0, 1, 0) == [1.0]
    assert ui.progress_steps("bad", 1, 3) == [0.0]


@pytest.mark.parametrize(
    "seconds, expected",
    [(0, "0s"), (9, "9s"), (60, "1m 0s"), (75, "1m 15s"), (3600, "1h 0m 0s"), (-5, "0s"), ("x", "0s")],
)
def test_format_duration(seconds, expected):
    assert ui.format_duration(seconds) == expected


def test_window_minimums_never_exceed_the_window():
    assert ui.window_minimums(680, 780) == (640, 600)
    assert ui.window_minimums(500, 420) == (500, 420)


def test_center_geometry_places_the_window_above_center():
    assert ui.center_geometry(680, 780, 1280, 800) == "680x780+300+28"
    assert ui.center_geometry(400, 400, 1440, 900) == "400x400+520+166"


def test_dpi_changed_ignores_small_fluctuations():
    assert ui.dpi_changed(None, 144)
    assert ui.dpi_changed(72, 144)
    assert not ui.dpi_changed(144, 146)
    assert not ui.dpi_changed("bad", 144)


def test_parse_geometry_accepts_offsets():
    assert ui.parse_geometry("680x780+10-20") == {"width": 680, "height": 780, "x": 10, "y": -20}
    assert ui.parse_geometry("680x780") is None
    assert ui.parse_geometry(None) is None


def test_clamp_geometry_keeps_a_remembered_window_on_screen():
    clamped = ui.clamp_geometry("2000x1200+900+700", 1280, 800, 640, 600)
    parsed = ui.parse_geometry(clamped)
    assert parsed["width"] == 1240
    assert parsed["height"] == 682
    assert parsed["x"] == 40
    assert parsed["y"] == 28
    assert ui.clamp_geometry("broken", 1280, 800) is None


def test_window_geometry_roundtrip(tmp_path):
    path = tmp_path / "window.json"
    assert ui.load_window_geometry(str(path)) is None
    assert ui.save_window_geometry(str(path), "700x800+12+34") is True
    assert ui.load_window_geometry(str(path)) == "700x800+12+34"
    assert json.loads(path.read_text()) == {"geometry": "700x800+12+34"}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert ui.save_window_geometry(str(path), "not geometry") is False


def test_window_geometry_ignores_corrupt_state(tmp_path):
    path = tmp_path / "window.json"
    path.write_text("{nope")
    assert ui.load_window_geometry(str(path)) is None
    assert ui.load_window_geometry("") is None


def test_load_window_geometry_rejects_a_malformed_value(tmp_path):
    path = tmp_path / "window.json"
    path.write_text(json.dumps({"geometry": "big"}))
    assert ui.load_window_geometry(str(path)) is None


def test_preferred_font_family_prefers_san_francisco():
    families = ["Helvetica Neue", "SF Pro Text", "Menlo"]
    assert ui.preferred_font_family(families) == "SF Pro Text"
    assert ui.preferred_font_family(families, is_mac=False) is None
    assert ui.preferred_font_family(["Comic Sans"]) is None
    assert ui.preferred_font_family(None) is None


def test_describe_widget_sets_focus_and_accessible_names():
    class Widget:
        def configure(self, **kwargs):
            self.configured = kwargs

    widget = Widget()
    assert ui.describe_widget(widget, "Start bot", "Start the queue") is widget
    assert widget.configured == {"takefocus": True}
    assert widget._a11y_name == "Start bot"
    assert widget._a11y_description == "Start the queue"


def test_describe_widget_tolerates_a_widget_without_configure():
    class Widget:
        def configure(self, **kwargs):
            raise ValueError("unsupported option")

    ui.describe_widget(Widget(), "Label")


def test_menu_spec_contains_the_native_macos_menus():
    spec = ui.menu_spec("OrbitAutoPilot", "3.4.8", is_mac=True)
    titles = [section["title"] for section in spec]
    assert titles == ["OrbitAutoPilot", "Automation", "Edit", "Window"]
    items = {item["label"]: item for section in spec for item in section["items"] if "label" in item}
    assert items["About OrbitAutoPilot 3.4.8"]["command"] == "about"
    assert items["Quit OrbitAutoPilot"]["accelerator"] == "⌘Q"
    assert items["Copy"]["accelerator"] == "⌘C"
    assert items["Close Window"]["accelerator"] == "⌘W"
    assert items["Export Support Bundle…"]["command"] == "export-support"
    commands = {item.get("command") for section in spec for item in section["items"]}
    assert {"cut", "copy", "paste", "select-all", "minimize", "zoom"} <= commands


def test_menu_spec_off_mac_keeps_file_automation_and_tools():
    spec = ui.menu_spec("OrbitAutoPilot", "3.4.8", is_mac=False)
    assert [section["title"] for section in spec] == ["File", "Automation", "Updates"]
    assert spec[0]["items"][-1]["command"] == "quit"
    commands = {item.get("command") for section in spec for item in section["items"]}
    assert {"start-bot", "pause-bot", "check-updates", "restart-engine", "about"} <= commands
    assert spec[1]["items"][0]["accelerator"] == "Ctrl+R"


def test_detect_appearance_reads_the_windows_registry():
    def light(argv, **kwargs):
        assert argv[0] == "reg"
        return Result(stdout="AppsUseLightTheme    REG_DWORD    0x1\n")

    def dark(argv, **kwargs):
        return Result(stdout="AppsUseLightTheme    REG_DWORD    0x0\n")

    assert ui.detect_appearance(runner=light, is_mac=False, is_windows=True) == "light"
    assert ui.detect_appearance(runner=dark, is_mac=False, is_windows=True) == "dark"


def test_preferred_font_family_prefers_segoe_on_windows():
    families = ["Tahoma", "Segoe UI", "Consolas"]
    assert ui.preferred_font_family(families, is_mac=False, is_windows=True) == "Segoe UI"
    assert ui.preferred_font_family(families, is_mac=False) is None


class FakeMenu:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.commands = []
        self.separators = 0
        self.cascades = []

    def add_command(self, **kwargs):
        self.commands.append(kwargs)

    def add_separator(self):
        self.separators += 1

    def add_cascade(self, **kwargs):
        self.cascades.append(kwargs)


def test_build_menu_wires_callbacks_and_sections():
    fired = []
    bar, cascades = ui.build_menu(
        FakeMenu, ui.menu_spec("OrbitAutoPilot", "3.4.8"), {"quit": lambda: fired.append("quit")}
    )
    assert isinstance(bar, FakeMenu)
    assert [cascade["label"] for cascade in bar.cascades] == [
        "OrbitAutoPilot",
        "Automation",
        "Edit",
        "Window",
    ]
    assert len(cascades) == 4
    assert cascades[0].separators >= 2
    quit_item = [item for item in cascades[0].commands if item["label"].startswith("Quit")][0]
    quit_item["command"]()
    assert fired == ["quit"]


def test_build_menu_missing_callback_is_a_noop():
    _bar, cascades = ui.build_menu(FakeMenu, ui.menu_spec("X", "1.0"), {})
    for menu in cascades:
        for item in menu.commands:
            assert callable(item["command"])
            item["command"]()


def test_card_tokens_are_consistent_in_both_appearances():
    dark = ui.card_style("dark")
    light = ui.card_style("light")
    assert set(dark) == {"surface", "border", "muted"}
    assert dark["surface"] != light["surface"]
    assert all(value.startswith("#") for value in dark.values())
    assert ui.muted_text("dark") == ui.TEXT_COLORS["dark"]["muted"]
    assert ui.muted_text("sepia") == ui.TEXT_COLORS["dark"]["muted"]


def _contrast(first, second):
    def channel(value):
        value = int(value.lstrip("#"), 16) / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    def luminance(color):
        return 0.2126 * channel(color[1:3]) + 0.7152 * channel(color[3:5]) + 0.0722 * channel(color[5:7])

    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_button_styles_are_readable_in_both_appearances():
    for appearance in ui.APPEARANCES:
        for role in ("primary", "success", "danger", "neutral", "secondary", "secondary_danger"):
            style = ui.button_style(role, appearance)
            assert set(style) == {"fg_color", "hover_color", "text_color"}
            assert _contrast(style["fg_color"], style["text_color"]) >= 4.5
            assert _contrast(style["hover_color"], style["text_color"]) >= 4.5


def test_unknown_button_role_falls_back_to_secondary():
    assert ui.button_style("glow", "light") == ui.button_style("secondary", "light")
    assert ui.button_style(None, "dark") == ui.button_style("secondary", "dark")


def test_action_states_never_enable_both_buttons():
    assert ui.action_states(False, False) == {"start": "normal", "pause": "disabled"}
    assert ui.action_states(True, False) == {"start": "disabled", "pause": "normal"}
    assert ui.action_states(False, True) == {"start": "disabled", "pause": "normal"}
    assert ui.action_states(True, True) == {"start": "disabled", "pause": "normal"}


def test_dashboard_tokens_are_readable_in_both_appearances():
    for appearance in ui.APPEARANCES:
        style = ui.dashboard_style(appearance)
        assert _contrast(style["bg"], style["text"]) >= 7.0
        assert _contrast(style["surface"], style["muted"]) >= 4.5
        assert set(style) >= {"bg", "text", "muted", "faint", "line", "track", "accent", "ok", "danger"}


def test_unknown_dashboard_appearance_falls_back_to_dark():
    assert ui.dashboard_style("sepia") == ui.dashboard_style("dark")


def test_refresh_description_updates_the_accessible_copy():
    class Widget:
        pass

    widget = Widget()
    ui.refresh_description(widget, "Engine stopped")
    assert widget._a11y_description == "Engine stopped"
    ui.refresh_description(None, "ignored")


def test_shortcuts_include_start_and_pause_on_mac_and_elsewhere():
    mac = macos.shortcut_bindings(is_mac=True)
    other = macos.shortcut_bindings(is_mac=False)
    assert mac["<Command-r>"] == macos.START_WINDOW
    assert mac["<Command-Shift-p>"] == macos.PAUSE_WINDOW
    assert other["<Control-r>"] == macos.START_WINDOW
    assert other["<Control-Shift-p>"] == macos.PAUSE_WINDOW


def test_menu_adds_setup_history_preferences_and_automation_commands():
    spec = ui.menu_spec("OrbitAutoPilot", "3.5.0", is_mac=True, language="en")
    commands = {item.get("command") for section in spec for item in section["items"]}
    assert {
        "preferences",
        "setup-check",
        "history",
        "rollback",
        "start-bot",
        "pause-bot",
    } <= commands
    items = {
        item["label"]: item for section in spec for item in section["items"] if "label" in item
    }
    assert items["Batch History…"]["accelerator"] == "⌘Y"
    assert items["Start / Resume"]["accelerator"] == "⌘R"

    windows = ui.menu_spec("OrbitAutoPilot", "3.5.0", is_mac=False, language="en")
    windows_commands = {
        item.get("command") for section in windows for item in section["items"]
    }
    assert "rollback" in windows_commands


def test_menu_is_localised_in_french():
    spec = ui.menu_spec("OrbitAutoPilot", "3.5.0", is_mac=True, language="fr")
    assert [section["title"] for section in spec] == [
        "OrbitAutoPilot",
        "Automatisation",
        "Édition",
        "Fenêtre",
    ]
    labels = [item.get("label") for section in spec for item in section["items"]]
    assert "Préférences…" in labels
    assert "Historique des lots…" in labels

    file_menu = ui.menu_spec("OrbitAutoPilot", "3.5.0", is_mac=False, language="fr")
    assert file_menu[0]["title"] == "Fichier"
    assert file_menu[0]["items"][-1]["label"] == "Quitter"

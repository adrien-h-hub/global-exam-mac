import tkinter

import pytest

from client.orbit import macos


def test_mac_bindings_cover_copy_paste_cut_select_all_and_quit():
    bindings = macos.shortcut_bindings(is_mac=True)
    assert bindings["<Command-c>"] == "<<Copy>>"
    assert bindings["<Command-v>"] == "<<Paste>>"
    assert bindings["<Command-x>"] == "<<Cut>>"
    assert bindings["<Command-a>"] == "<<SelectAll>>"
    assert bindings[macos.QUIT_SEQUENCE_MAC] is None
    assert not any(key.startswith("<Control") for key in bindings)


def test_non_mac_bindings_use_control_keys():
    bindings = macos.shortcut_bindings(is_mac=False)
    assert bindings["<Control-c>"] == "<<Copy>>"
    assert bindings["<Control-v>"] == "<<Paste>>"
    assert bindings["<Control-x>"] == "<<Cut>>"
    assert bindings["<Control-a>"] == "<<SelectAll>>"
    assert bindings["<Control-q>"] is None
    assert "<Command-q>" not in bindings


def test_bindings_are_a_fresh_mapping():
    bindings = macos.shortcut_bindings(is_mac=True)
    bindings["<Command-c>"] = "mutated"
    assert macos.shortcut_bindings(is_mac=True)["<Command-c>"] == "<<Copy>>"


@pytest.mark.parametrize(
    "dpi, is_mac, expected",
    [
        (144, True, 2.0),
        (192, True, 2.0),
        (72, True, 1.0),
        (96, True, 1.0),
        (144, False, 1.0),
        ("not a number", True, 1.0),
        (None, True, 1.0),
    ],
)
def test_desired_tk_scaling(dpi, is_mac, expected):
    assert macos.desired_tk_scaling(dpi, is_mac=is_mac) == expected


def test_fit_window_size_keeps_small_windows():
    assert macos.fit_window_size(680, 600, 1440, 900) == (680, 600)


def test_fit_window_size_clamps_a_macbook_display():
    width, height = macos.fit_window_size(680, 780, 1280, 800)
    assert width == 680
    assert height == 682


def test_fit_window_size_has_a_floor():
    width, height = macos.fit_window_size(680, 780, 200, 300)
    assert width == 320
    assert height == 420


class FakeTk:
    def __init__(self):
        self.calls = []

    def call(self, *args):
        self.calls.append(args)


class FakeRoot:
    def __init__(self, dpi):
        self.dpi = dpi
        self.tk = FakeTk()

    def winfo_fpixels(self, value):
        return str(self.dpi)


def test_apply_scaling_pins_retina_to_2x():
    root = FakeRoot(144)
    assert macos.apply_scaling(tkinter, root, is_mac=True) == 2.0
    assert root.tk.calls == [("tk", "scaling", 2.0)]


def test_apply_scaling_leaves_non_retina_untouched():
    root = FakeRoot(72)
    assert macos.apply_scaling(tkinter, root, is_mac=True) == 1.0
    assert root.tk.calls == []


def test_apply_scaling_is_a_noop_off_mac():
    root = FakeRoot(144)
    assert macos.apply_scaling(tkinter, root, is_mac=False) == 1.0
    assert root.tk.calls == []


def test_apply_scaling_tolerates_a_broken_root():
    class Broken:
        def winfo_fpixels(self, value):
            raise tkinter.TclError("no display")

    assert macos.apply_scaling(tkinter, Broken(), is_mac=True) == 1.0


def test_apply_scaling_tolerates_a_failing_tk_call():
    class Failing(FakeRoot):
        def __init__(self):
            super().__init__(144)
            self.tk = type("TK", (), {"call": lambda self, *a: (_ for _ in ()).throw(tkinter.TclError("x"))})()

    assert macos.apply_scaling(tkinter, Failing(), is_mac=True) == 1.0


def test_mac_bindings_include_close_and_minimize():
    bindings = macos.shortcut_bindings(is_mac=True)
    assert bindings["<Command-w>"] == macos.CLOSE_WINDOW
    assert bindings["<Command-m>"] == macos.MINIMIZE_WINDOW
    assert macos.CLOSE_WINDOW not in (None, "<<Close>>")
    assert macos.MINIMIZE_WINDOW not in (None, "<<Minimize>>")


def test_non_mac_bindings_have_no_window_shortcuts():
    bindings = macos.shortcut_bindings(is_mac=False)
    assert "<Command-w>" not in bindings
    assert "<Command-m>" not in bindings


def test_refresh_scaling_reapplies_when_the_display_changes():
    root = FakeRoot(72)
    assert macos.refresh_scaling(tkinter, root, None, is_mac=True) == 72.0
    assert root.tk.calls == []

    root.dpi = 144
    assert macos.refresh_scaling(tkinter, root, 72.0, is_mac=True) == 144.0
    assert root.tk.calls == [("tk", "scaling", 2.0)]

    calls = len(root.tk.calls)
    assert macos.refresh_scaling(tkinter, root, 144.0, is_mac=True) == 144.0
    assert len(root.tk.calls) == calls


def test_refresh_scaling_is_a_noop_off_mac_and_survives_a_broken_root():
    root = FakeRoot(144)
    assert macos.refresh_scaling(tkinter, root, 72.0, is_mac=False) == 72.0
    assert root.tk.calls == []

    class Broken:
        def winfo_fpixels(self, value):
            raise tkinter.TclError("no display")

    assert macos.refresh_scaling(tkinter, Broken(), 96.0, is_mac=True) == 96.0

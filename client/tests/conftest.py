"""Headless test bootstrap.

`customtkinter` needs a real Tk installation to import. CI installs python3-tk,
but a headless Linux container (and the build sandbox) may not have one, so a
minimal stub is installed *before* anything imports `client.app`. The stubbed
modules only need to satisfy attribute access at import time: no widget is ever
instantiated by the tests.
"""

import sys
import types

import pytest


def _module_with_fallback(name):
    """Module whose unknown attributes resolve to a dummy class."""
    module = types.ModuleType(name)

    def __getattr__(attribute):
        if attribute.startswith("__"):
            raise AttributeError(attribute)
        dummy = type(attribute, (object,), {"__init__": lambda self, *a, **k: None})
        setattr(module, attribute, dummy)
        return dummy

    module.__getattr__ = __getattr__
    return module


def _install_tkinter_stub():
    class TclError(Exception):
        pass

    class Tcl:
        def __init__(self, *args, **kwargs):
            pass

        def eval(self, script):
            return "8.6.13"

    tkinter = _module_with_fallback("tkinter")
    tkinter.TclError = TclError
    tkinter.Tcl = Tcl
    tkinter.Tk = type("Tk", (object,), {"__init__": lambda self, *a, **k: None})
    sys.modules["tkinter"] = tkinter

    messagebox = types.ModuleType("tkinter.messagebox")
    messagebox.showerror = lambda *a, **k: None
    messagebox.showinfo = lambda *a, **k: None
    messagebox.showwarning = lambda *a, **k: None
    messagebox.askyesno = lambda *a, **k: True
    sys.modules["tkinter.messagebox"] = messagebox
    tkinter.messagebox = messagebox

    # Submodules `from tkinter import X` may touch.
    for submodule in ("ttk", "filedialog", "font"):
        module = types.ModuleType(f"tkinter.{submodule}")
        sys.modules[f"tkinter.{submodule}"] = module
        setattr(tkinter, submodule, module)


def _install_customtkinter_stub():
    ctk = _module_with_fallback("customtkinter")
    ctk.__version__ = "5.2.2"
    ctk.set_appearance_mode = lambda mode: None
    ctk.set_default_color_theme = lambda theme: None
    sys.modules["customtkinter"] = ctk


try:  # pragma: no cover - depends on the machine
    import tkinter  # noqa: F401
except Exception:  # pragma: no cover
    _install_tkinter_stub()

try:  # pragma: no cover
    import customtkinter  # noqa: F401
except Exception:  # pragma: no cover
    _install_customtkinter_stub()


@pytest.fixture(autouse=True)
def english_ui_language():
    """Keep assertions deterministic; the app resolves the real language at start."""
    from client.orbit import i18n

    i18n.set_language("en")
    yield


@pytest.fixture(autouse=True)
def isolate_engine_error(tmp_path, monkeypatch):
    """A simulated engine failure must not write into the real data folder."""
    from client.orbit import engine

    monkeypatch.setattr(engine, "ENGINE_ERROR_PATH", str(tmp_path / "engine_error.json"))
    yield


@pytest.fixture
def completed():
    """Build a fake subprocess.CompletedProcess."""

    def _make(returncode=0, stdout="", stderr=""):
        class Result:
            pass

        result = Result()
        result.returncode = returncode
        result.stdout = stdout
        result.stderr = stderr
        return result

    return _make

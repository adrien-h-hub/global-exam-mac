"""The real Windows update check must follow the version in client/VERSION."""

import importlib.util
import re
from pathlib import Path


def _load_script():
    path = Path(__file__).resolve().parents[2] / "scripts" / "verify_windows_real_update.py"
    spec = importlib.util.spec_from_file_location("verify_windows_real_update", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_no_literal_version_gate_remains():
    path = Path(__file__).resolve().parents[2] / "scripts" / "verify_windows_real_update.py"
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"new_version\s*!=\s*['\"]\d", text)
    assert not re.search(r"OLD_VERSION\s*=\s*['\"]\d", text)
    assert not re.search(r"expected client/VERSION \d", text)


def test_previous_release_is_the_newest_older_windows_release():
    script = _load_script()
    releases = [
        {"tag_name": "v3.9.0", "assets": [
            {"name": "Global-Exam-Bot-3.9.0-windows-x64.zip"},
            {"name": "manifest.json"},
        ]},
        {"tag_name": "v3.8.2", "assets": [
            {"name": "Global-Exam-Bot-3.8.2-windows-x64.zip"},
            {"name": "manifest.json"},
        ]},
        {"tag_name": "v3.7.4", "assets": [
            {"name": "Global-Exam-Bot-3.7.4-windows-x64.zip"},
            {"name": "manifest.json"},
        ]},
        {"tag_name": "v3.7.3", "assets": [{"name": "manifest.json"}]},
        {"tag_name": "v3.7.1", "draft": True, "assets": [
            {"name": "Global-Exam-Bot-3.7.1-windows-x64.zip"},
            {"name": "manifest.json"},
        ]},
    ]
    assert script.select_previous_release("3.9.0", releases) == "3.8.2"
    assert script.select_previous_release("3.8.3", releases) == "3.8.2"
    assert script.select_previous_release("3.7.4", releases) is None
    assert script.select_previous_release("3.0.0", releases) is None


def test_current_version_comes_from_client_version(tmp_path, monkeypatch):
    script = _load_script()
    version_file = tmp_path / "VERSION"
    version_file.write_text("9.8.7\n", encoding="utf-8")
    monkeypatch.setattr(script, "VERSION_FILE", version_file)
    assert script.current_version() == "9.8.7"


def test_release_download_url_uses_the_supplied_version():
    script = _load_script()
    url = script.release_download_url("9.8.7", "manifest.json")
    assert url.endswith("/releases/download/v9.8.7/manifest.json")

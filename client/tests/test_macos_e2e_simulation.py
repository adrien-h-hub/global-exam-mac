"""End-to-end macOS simulation.

Unlike the other suites, these tests do not stub the modules under test: they run
the real client code against a fabricated macOS machine. ``ioreg``,
``system_profiler``, ``security``, ``hdiutil``, ``ditto``, ``xattr`` and ``open``
are executable shims on ``PATH`` that keep real state (a Keychain store, zip-backed
DMGs, a launch log), so subprocess calls, file formats, permissions and the
detached update helper all run for real. Only the Darwin kernel is simulated.
"""

import functools
import http.server
import ipaddress
import json
import os
import plistlib
import shutil
import ssl
import stat
import subprocess
import sys
import threading
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from client import app as app_module
from client import launcher
from client.orbit import auth, config, engine, hwid, macos, session, support

PLATFORM_UUID = "C0FFEE00-1234-5678-9ABC-DEF012345678"
PROFILER_UUID = "11111111-2222-3333-4444-555555555555"

DISPATCHER = """#!__PYTHON__
import json
import os
import shutil
import sys
import zipfile

STATE = __STATE__
args = sys.argv[1:]
name = os.path.basename(sys.argv[0])


def log():
    with open(os.path.join(STATE, "calls.jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"cli": name, "argv": args}) + "\\n")


def unzip(archive, destination):
    os.makedirs(destination, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(destination)
        for info in bundle.infolist():
            target = os.path.join(destination, info.filename)
            mode = (info.external_attr >> 16) & 0o777
            if mode and os.path.isfile(target):
                os.chmod(target, mode)


log()

if name == "ioreg":
    if "-c" in args:
        print('    "IOPlatformUUID" = "__UUID__"')
        sys.exit(0)
    sys.exit(1)

if name == "system_profiler":
    print("Hardware:")
    print("    Hardware UUID: __PROFILER__")
    sys.exit(0)

if name == "security":
    store = os.path.join(STATE, "keychain.json")
    items = {}
    if os.path.exists(store):
        with open(store, encoding="utf-8") as handle:
            items = json.load(handle)
    action = args[0]
    key = args[args.index("-s") + 1] + "::" + args[args.index("-a") + 1]
    if action == "find-generic-password":
        if key not in items:
            sys.exit(44)
        print(items[key])
        sys.exit(0)
    if action == "add-generic-password":
        items[key] = args[args.index("-w") + 1]
        with open(store, "w", encoding="utf-8") as handle:
            json.dump(items, handle)
        sys.exit(0)
    if action == "delete-generic-password":
        items.pop(key, None)
        with open(store, "w", encoding="utf-8") as handle:
            json.dump(items, handle)
        sys.exit(0)
    sys.exit(2)

if name == "hdiutil":
    if args and args[0] == "attach":
        mount = args[args.index("-mountpoint") + 1]
        unzip(args[-1], mount)
        sys.exit(0)
    if args and args[0] == "detach":
        sys.exit(0)
    sys.exit(2)

if name == "ditto":
    if "-c" in args:
        source, output = args[-2], args[-1]
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as bundle:
            base = os.path.dirname(os.path.abspath(source))
            for root, _directories, files in os.walk(source):
                for item in files:
                    path = os.path.join(root, item)
                    bundle.write(path, os.path.relpath(path, base))
        sys.exit(0)
    if "-x" in args:
        unzip(args[-2], args[-1])
        sys.exit(0)
    shutil.copytree(args[-2], args[-1], symlinks=True, dirs_exist_ok=True)
    sys.exit(0)

if name == "xattr":
    sys.exit(0)

if name == "open":
    with open(os.path.join(STATE, "opened.jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(args) + "\\n")
    sys.exit(0)

sys.exit(2)
"""


class MacSimulation:
    """A throwaway fake Mac: home, /Applications, CLI shims and call log."""

    def __init__(self, root):
        self.root = root
        self.home = root / "home"
        self.apps = root / "Applications"
        self.bin = root / "bin"
        self.state = root / "state"
        for directory in (self.home, self.apps, self.bin, self.state):
            directory.mkdir(parents=True)

    def install_shims(self):
        dispatcher = self.bin / "_mac_cli"
        body = (
            DISPATCHER.replace("__PYTHON__", sys.executable)
            .replace("__STATE__", repr(str(self.state)))
            .replace("__UUID__", PLATFORM_UUID)
            .replace("__PROFILER__", PROFILER_UUID)
        )
        dispatcher.write_text(body, encoding="utf-8")
        dispatcher.chmod(0o755)
        for name in (
            "ioreg",
            "system_profiler",
            "security",
            "hdiutil",
            "ditto",
            "xattr",
            "open",
        ):
            link = self.bin / name
            if not link.exists():
                os.symlink(dispatcher, link)

    def calls(self, cli):
        path = self.state / "calls.jsonl"
        if not path.exists():
            return []
        entries = [json.loads(line) for line in path.read_text().splitlines() if line]
        return [entry for entry in entries if entry["cli"] == cli]

    def opened(self):
        path = self.state / "opened.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line]


@pytest.fixture
def sim(tmp_path, monkeypatch):
    simulation = MacSimulation(tmp_path)
    simulation.install_shims()
    monkeypatch.setenv("HOME", str(simulation.home))
    monkeypatch.setenv("PATH", f"{simulation.bin}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(simulation.root / "ms-playwright"))
    monkeypatch.setattr(config, "IS_MAC", True)
    return simulation


def make_browser(apps_dir, name, executable=None):
    bundle = apps_dir / f"{name}.app"
    if executable:
        target = bundle / "Contents" / "MacOS" / executable
        target.parent.mkdir(parents=True)
        target.write_text("#!/bin/sh\n")
        target.chmod(0o755)
    else:
        bundle.mkdir(parents=True)
    return bundle


def build_app_tree(destination, version):
    """A minimal but realistic .app bundle carrying a marker version."""
    app = destination / "OrbitAutoPilot.app"
    binary = app / "Contents" / "MacOS" / "OrbitAutoPilot"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text(f"#!/bin/sh\necho {version}\n", encoding="utf-8")
    binary.chmod(0o755)
    (app / "Contents" / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleShortVersionString": version})
    )
    (app / "marker.txt").write_text(version, encoding="utf-8")
    return app


def build_dmg(workdir, version):
    stage = workdir / f"stage-{version}"
    app = build_app_tree(stage, version)
    dmg = workdir / f"OrbitAutoPilot-{version}-universal2.dmg"
    completed = subprocess.run(
        ["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app), str(dmg)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return dmg


def dead_pid():
    process = subprocess.Popen(["/bin/true"])
    process.wait()
    return process.pid


# ---------------------------------------------------------------------------
# TLS test server: the launcher only accepts https:// manifest URLs.
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def tls_material(tmp_path_factory):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    directory = tmp_path_factory.mktemp("tls")
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=5))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(hours=2))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = directory / "cert.pem"
    key_path = directory / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep pytest output readable
        pass


def serve_https(directory, cert_path, key_path):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(directory))
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert_path), str(key_path))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def https_opener(cert_path):
    context = ssl.create_default_context(cafile=str(cert_path))
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))
    return lambda url, timeout=30: opener.open(url, timeout=timeout)


# ---------------------------------------------------------------------------
# 1. Cold first run: data directory, HWID, legacy migration, session storage.
# ---------------------------------------------------------------------------
def test_cold_start_provisions_the_macos_data_dir_and_platform_hwid(sim):
    candidates = config.candidate_data_dirs()
    expected = os.path.join(
        str(sim.home), "Library", "Application Support", "OrbitAutoPilot"
    )
    assert candidates[0] == expected

    chosen = config.pick_writable_dir(candidates)
    assert chosen == expected
    assert stat.S_IMODE(os.stat(chosen).st_mode) == 0o700
    assert not os.path.exists(os.path.join(chosen, ".write_probe"))

    platform_uuid, source = hwid.read_platform_uuid(is_mac=True)
    assert (platform_uuid, source) == (PLATFORM_UUID, "ioreg")

    primary = hwid.compute_hwid(is_mac=True)
    assert primary == hwid.fingerprint(PLATFORM_UUID)
    assert primary.startswith("mac-") and len(primary) == 20

    values = hwid.candidate_hwids(is_mac=True)
    assert values == [primary, hwid.legacy_hwid()]
    assert values[0] != values[1]


def test_hwid_falls_back_to_system_profiler_when_ioreg_is_unavailable(sim):
    ioreg = sim.bin / "ioreg"
    os.rename(ioreg, sim.bin / "ioreg.disabled")
    try:
        platform_uuid, source = hwid.read_platform_uuid(is_mac=True)
    finally:
        os.rename(sim.bin / "ioreg.disabled", ioreg)
    assert (platform_uuid, source) == (PROFILER_UUID, "system_profiler")
    assert sim.calls("system_profiler"), "the fallback probe was never executed"


class _Result:
    def __init__(self, data):
        self.data = data


class _Table:
    """Minimal Supabase table stand-in with filtering and updates."""

    def __init__(self, client, name):
        self.client = client
        self.name = name
        self.filters = {}
        self.values = None

    def select(self, *columns):
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def update(self, values):
        self.values = dict(values)
        return self

    def execute(self):
        rows = self.client.blacklist if self.name == "hwid_blacklist" else self.client.licenses
        matched = [
            row for row in rows if all(row.get(k) == v for k, v in self.filters.items())
        ]
        if self.values is not None:
            self.client.updates.append((self.name, dict(self.values), dict(self.filters)))
            for row in matched:
                row.update(self.values)
        return _Result(matched)


class FakeSupabase:
    def __init__(self, licenses=None, blacklist=None):
        self.licenses = licenses or []
        self.blacklist = blacklist or []
        self.updates = []

    def table(self, name):
        return _Table(self, name)


def test_legacy_login_migrates_the_hwid_and_the_session_survives_corruption(sim):
    data_dir = config.pick_writable_dir(config.candidate_data_dirs())
    primary = hwid.compute_hwid(is_mac=True)
    legacy = hwid.legacy_hwid()

    row = {
        "license_key": "KEY-1",
        "app_username": "student",
        "app_password": "pw",
        "hwid": legacy,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
        "ge_email": "student@example.com",
    }
    client = FakeSupabase([row])
    license_data = auth.authenticate_license(
        client, "student", "pw", "KEY-1", hwid.candidate_hwids(is_mac=True)
    )
    assert license_data["ge_email"] == "student@example.com"
    assert row["hwid"] == primary
    assert client.updates == [("licenses", {"hwid": primary}, {"license_key": "KEY-1"})]

    session_path = os.path.join(data_dir, "session.bin")
    payload = {"username": "student", "license_key": "KEY-1"}
    store = session.SessionStore(hwid=primary, path=session_path, is_mac=True, keychain=True)
    assert store.save(payload) is True
    assert store.backend == "keychain"

    keychain = json.loads((sim.state / "keychain.json").read_text())
    token = keychain["OrbitAutoPilot::session"]
    assert "student" not in token and "KEY-1" not in token
    assert os.path.exists(session_path)
    assert stat.S_IMODE(os.stat(session_path).st_mode) == 0o600

    restarted = session.SessionStore(
        hwid=primary, path=session_path, is_mac=True, keychain=True
    )
    assert restarted.load() == payload
    assert restarted.backend == "keychain"

    # A corrupted Keychain entry must fall back to the mirrored encrypted file.
    (sim.state / "keychain.json").write_text(json.dumps({"OrbitAutoPilot::session": "junk"}))
    degraded = session.SessionStore(
        hwid=primary, path=session_path, is_mac=True, keychain=True
    )
    assert degraded.load() == payload
    assert degraded.backend == "file"

    # A truncated file with no Keychain entry: no crash, no stale credentials.
    (sim.state / "keychain.json").write_text("{}")
    with open(session_path, "w", encoding="ascii") as handle:
        handle.write("not-a-token")
    assert session.SessionStore(
        hwid=primary, path=session_path, is_mac=True, keychain=True
    ).load() is None

    cleanup = session.SessionStore(hwid=primary, path=session_path, is_mac=True, keychain=True)
    assert cleanup.clear() is True
    assert not os.path.exists(session_path)

    # The security CLI was really driven through all three subcommands.
    actions = [call["argv"][0] for call in sim.calls("security")]
    assert {"add-generic-password", "find-generic-password", "delete-generic-password"} <= set(actions)


# ---------------------------------------------------------------------------
# 2. Browser discovery, Chromium bootstrap, shortcuts and Retina geometry.
# ---------------------------------------------------------------------------
def test_browser_priority_then_chromium_bootstrap(sim, monkeypatch):
    make_browser(sim.apps, "Google Chrome")
    make_browser(sim.apps, "Microsoft Edge")
    make_browser(sim.apps, "Brave Browser", "Brave Browser")

    candidates = engine.mac_browser_candidates(str(sim.apps))
    installed = engine.detect_installed_browsers(candidates=candidates)
    assert [candidate.name for candidate in installed] == [
        "Google Chrome",
        "Microsoft Edge",
        "Brave Browser",
    ]
    assert engine.browser_status_message(installed, False) == (
        "Browser detected: Google Chrome, Microsoft Edge, Brave Browser"
    )

    plan = engine.build_launch_plan("/profile", ["--no-first-run"], installed, False)
    assert plan[0][1]["channel"] == "chrome"
    assert plan[2][1]["executable_path"] == str(
        sim.apps / "Brave Browser.app" / "Contents" / "MacOS" / "Brave Browser"
    )

    for name in ("Google Chrome", "Microsoft Edge", "Brave Browser"):
        shutil.rmtree(sim.apps / f"{name}.app")

    # The machine now has no supported browser at all: first run must bootstrap.
    candidates_after = engine.mac_browser_candidates(str(sim.apps))
    detect = engine.detect_installed_browsers
    monkeypatch.setattr(
        engine,
        "detect_installed_browsers",
        lambda *args, **kwargs: detect(candidates=candidates_after),
    )

    cache = sim.root / "ms-playwright"
    logs = []
    statuses = []

    def installer(log):
        (cache / "chromium-1200").mkdir(parents=True, exist_ok=True)
        log("[SETUP] Chromium downloaded")
        return True

    installed_after, chromium_ready = engine.ensure_browser(
        logs.append, statuses.append, is_mac=True, installer=installer
    )
    assert installed_after == []
    assert chromium_ready is True
    assert statuses == ["Installing Chromium..."]
    assert engine.browser_status_message([], True) == "Chromium engine installed"
    assert sim.calls("ditto") == []


class FakeRoot:
    def __init__(self):
        self.bindings = {}
        self.events = []
        self.pending = []

    def bind_all(self, sequence, handler):
        self.bindings[sequence] = handler

    def after(self, delay, callback):
        self.pending.append(callback)

    def focus_get(self):
        return self

    def event_generate(self, virtual):
        self.events.append(virtual)


def test_macos_shortcuts_scaling_and_window_bounds(sim):
    root = FakeRoot()
    closed = []
    bindings = app_module.bind_shortcuts(
        root,
        lambda: closed.append("quit"),
        is_mac=True,
        on_close=lambda: closed.append("close"),
        on_minimize=lambda: closed.append("minimize"),
    )
    assert set(bindings) == {
        "<Command-c>",
        "<Command-v>",
        "<Command-x>",
        "<Command-a>",
        "<Command-q>",
        "<Command-w>",
        "<Command-m>",
        "<Command-r>",
        "<Command-Shift-p>",
    }
    assert set(root.bindings) == set(bindings)
    assert bindings["<Command-w>"] == macos.CLOSE_WINDOW
    assert bindings["<Command-m>"] == macos.MINIMIZE_WINDOW

    root.bindings["<Command-v>"]("event")
    assert root.events == ["<<Paste>>"]

    root.bindings["<Command-w>"]("event")
    root.bindings["<Command-m>"]("event")
    root.bindings["<Command-q>"]("event")
    assert closed == ["close", "minimize", "quit"]

    assert macos.desired_tk_scaling(144, is_mac=True) == 2.0
    assert macos.desired_tk_scaling(72, is_mac=True) == 1.0
    assert macos.fit_window_size(680, 780, 1280, 800) == (680, 682)
    assert macos.fit_window_size(680, 780, 1440, 900) == (680, 780)

    class FakeTk:
        class TclError(Exception):
            pass

        def __init__(self):
            self.calls = []

        def call(self, *args):
            self.calls.append(args)
            return "2.0"

    class RetinaRoot:
        def __init__(self):
            self.tk = FakeTk()

        def winfo_fpixels(self, value):
            return 144.0

    fake_tk = FakeTk()
    retina_root = RetinaRoot()
    assert macos.apply_scaling(fake_tk, retina_root, is_mac=True) == 2.0
    assert retina_root.tk.calls == [("tk", "scaling", 2.0)]


def test_first_run_screen_report_matches_the_simulated_machine(sim):
    """The dashboard's initial status line is derived from the real probe."""
    assert engine.browser_status_message(
        engine.detect_installed_browsers(candidates=engine.mac_browser_candidates(str(sim.apps))),
        engine.playwright_chromium_installed(),
    ).startswith("No compatible browser")


def test_support_bundle_redacts_the_simulated_machine_identity(sim):
    report = support.gather_diagnostics(
        is_mac=True,
        probes={"browsers": [], "chromium": False, "keychain": False, "session_file": False},
    )
    full = hwid.compute_hwid(is_mac=True)
    assert report["security"]["hwid_source"] == "ioreg"
    assert report["security"]["hwid_redacted"] != full
    assert full not in json.dumps(report)

    archive = support.write_support_bundle(
        str(sim.root), report=report, timestamp=datetime(2026, 1, 1, 0, 0, 0)
    )
    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        stored = bundle.read("diagnostics.json").decode("utf-8")
    assert {"diagnostics.json", "diagnostics.txt"} <= names
    assert full not in stored


# ---------------------------------------------------------------------------
# 3. Full self-update cycle against a real HTTPS server and a mounted DMG.
# ---------------------------------------------------------------------------
def test_full_update_cycle_downloads_verifies_mounts_and_replaces_the_bundle(
    sim, tls_material
):
    cert_path, key_path = tls_material
    release = sim.root / "release"
    release.mkdir()
    dmg = build_dmg(release, "3.4.9")
    digest = launcher.sha256_of(dmg)

    docs = sim.root / "docs"
    docs.mkdir()
    shutil.copy2(dmg, docs / dmg.name)

    server, thread = serve_https(docs, cert_path, key_path)
    try:
        port = server.server_address[1]
        manifest = {
            "version": "3.4.9",
            "macos_url": f"https://127.0.0.1:{port}/{dmg.name}",
            "sha256": digest,
            "notes": "simulation",
            "min_macos": "11.0",
        }
        (docs / "manifest.json").write_text(json.dumps(manifest))

        installed = build_app_tree(sim.root / "installed", "3.4.8")
        workdir = sim.root / "update-work"
        spawned = []

        def spawn(argv, **kwargs):
            process = subprocess.Popen(argv, **kwargs)
            spawned.append(process)
            return process

        applied = launcher.run(
            f"https://127.0.0.1:{port}/manifest.json",
            target_app=str(installed),
            force=True,
            opener=https_opener(cert_path),
            workdir=str(workdir),
            parent_pid=dead_pid(),
            spawn=spawn,
        )
        assert applied["version"] == "3.4.9"
        assert len(spawned) == 1
        assert spawned[0].wait(timeout=120) == 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert (installed / "marker.txt").read_text() == "3.4.9"
    assert os.access(installed / "Contents" / "MacOS" / "OrbitAutoPilot", os.X_OK)
    assert sim.opened()[-1] == [str(installed)]

    quarantine = [call for call in sim.calls("xattr") if "com.apple.quarantine" in call["argv"]]
    assert quarantine, "the replaced bundle was not de-quarantined"
    assert not workdir.exists(), "the detached helper did not clean its staging directory"

    # hdiutil was really asked to attach and then detach the release.
    hdiutil = [call["argv"][0] for call in sim.calls("hdiutil")]
    assert "attach" in hdiutil and "detach" in hdiutil


def test_update_rejects_a_tampered_digest_before_touching_the_installed_app(
    sim, tls_material
):
    cert_path, key_path = tls_material
    docs = sim.root / "tampered"
    docs.mkdir()
    dmg = build_dmg(docs, "3.4.9")

    server, thread = serve_https(docs, cert_path, key_path)
    try:
        port = server.server_address[1]
        (docs / "manifest.json").write_text(
            json.dumps(
                {
                    "version": "3.4.9",
                    "macos_url": f"https://127.0.0.1:{port}/{dmg.name}",
                    "sha256": "0" * 64,
                }
            )
        )
        installed = build_app_tree(sim.root / "installed-tampered", "3.4.8")
        spawned = []

        with pytest.raises(launcher.UpdateError, match="condensat"):
            launcher.run(
                f"https://127.0.0.1:{port}/manifest.json",
                target_app=str(installed),
                force=True,
                opener=https_opener(cert_path),
                workdir=str(sim.root / "tampered-work"),
                parent_pid=dead_pid(),
                spawn=lambda argv, **kwargs: spawned.append(argv),
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert spawned == []
    assert (installed / "marker.txt").read_text() == "3.4.8"
    assert sim.opened() == []


def test_update_refuses_a_non_https_manifest_served_from_the_network(sim):
    manifest = launcher.parse_manifest(
        {
            "version": "3.4.9",
            "macos_url": "https://127.0.0.1:1/app.dmg",
            "sha256": "a" * 64,
        }
    )
    assert manifest["version"] == "3.4.9"
    with pytest.raises(launcher.UpdateError, match="macos_url"):
        launcher.parse_manifest(dict(manifest, macos_url="http://127.0.0.1:1/app.dmg"))

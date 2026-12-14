from client.orbit import hwid

IOREG_OUTPUT = """
+-o Root  <class IORegistryEntry, id 0x100000100, retain 15>
  {
    "IOPlatformSerialNumber" = "C02XXXXXXXXX"
    "IOPlatformUUID" = "6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60"
  }
"""

PROFILER_OUTPUT = """
Hardware:

    Hardware Overview:

      Model Name: MacBook Pro
      Chip: Apple M3
      Hardware UUID: 0A1B2C3D-4E5F-6071-8293-A4B5C6D7E8F9
      Memory: 18 GB
"""


def test_parse_ioreg_uuid():
    assert hwid.parse_ioreg_uuid(IOREG_OUTPUT) == "6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60"


def test_parse_ioreg_uuid_missing_or_empty():
    assert hwid.parse_ioreg_uuid("") is None
    assert hwid.parse_ioreg_uuid(None) is None
    assert hwid.parse_ioreg_uuid('"IOPlatformSerialNumber" = "X"') is None


def test_parse_system_profiler_uuid():
    assert hwid.parse_system_profiler_uuid(PROFILER_OUTPUT) == "0A1B2C3D-4E5F-6071-8293-A4B5C6D7E8F9"


def test_parse_system_profiler_uuid_missing():
    assert hwid.parse_system_profiler_uuid("Hardware UUID: ") is None
    assert hwid.parse_system_profiler_uuid("") is None


def test_read_platform_uuid_prefers_ioreg(completed):
    def runner(argv):
        if argv[0] == "ioreg":
            return completed(stdout=IOREG_OUTPUT)
        return completed(stdout=PROFILER_OUTPUT)

    assert hwid.read_platform_uuid(runner=runner, is_mac=True) == (
        "6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60",
        "ioreg",
    )


def test_read_platform_uuid_falls_back_to_system_profiler(completed):
    def runner(argv):
        if argv[0] == "ioreg":
            return completed(returncode=1, stderr="boom")
        return completed(stdout=PROFILER_OUTPUT)

    assert hwid.read_platform_uuid(runner=runner, is_mac=True) == (
        "0A1B2C3D-4E5F-6071-8293-A4B5C6D7E8F9",
        "system_profiler",
    )


def test_read_platform_uuid_survives_a_missing_binary(completed):
    calls = []

    def runner(argv):
        calls.append(argv[0])
        if len(calls) == 1:
            raise OSError("ioreg not found")
        return completed(stdout=PROFILER_OUTPUT)

    assert hwid.read_platform_uuid(runner=runner, is_mac=True)[1] == "system_profiler"


def test_read_platform_uuid_returns_nothing_when_all_sources_fail(completed):
    def runner(argv):
        return completed(returncode=127)

    assert hwid.read_platform_uuid(runner=runner, is_mac=True) == (None, None)
    assert hwid.read_platform_uuid(runner=runner, is_mac=False) == (None, None)


def test_read_platform_uuid_ignores_malformed_output(completed):
    def runner(argv):
        return completed(stdout="nothing useful here")

    assert hwid.read_platform_uuid(runner=runner, is_mac=True) == (None, None)


def test_fingerprint_is_prefixed_and_stable():
    value = hwid.fingerprint("6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60")
    assert value.startswith("mac-")
    assert len(value) == len("mac-") + 16
    assert value == hwid.fingerprint("6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60")
    assert value != hwid.fingerprint("0A1B2C3D-4E5F-6071-8293-A4B5C6D7E8F9")


def test_compute_hwid_uses_platform_uuid_on_mac():
    value = hwid.compute_hwid(
        is_mac=True,
        getnode=lambda: 123456,
        uuid_reader=lambda is_mac=True: ("PLATFORM-UUID", "ioreg"),
    )
    assert value == hwid.fingerprint("PLATFORM-UUID")


def test_compute_hwid_falls_back_to_mac_address():
    assert (
        hwid.compute_hwid(
            is_mac=True, getnode=lambda: 123456, uuid_reader=lambda is_mac=True: (None, None)
        )
        == "123456"
    )


def test_compute_hwid_falls_back_to_random_node():
    random_node = (1 << 40) | 4242
    assert (
        hwid.compute_hwid(
            is_mac=True, getnode=lambda: random_node, uuid_reader=lambda is_mac=True: (None, None)
        )
        == str(random_node)
    )


def test_compute_hwid_is_the_node_on_other_platforms():
    assert (
        hwid.compute_hwid(
            is_mac=False, getnode=lambda: 999, uuid_reader=lambda is_mac=True: ("X", "ioreg")
        )
        == "999"
    )


def test_hardware_address_rejects_the_random_fallback():
    assert hwid.hardware_address(getnode=lambda: 42) == "42"
    assert hwid.hardware_address(getnode=lambda: (1 << 40) | 42) is None


def test_legacy_hwid_is_the_bare_node():
    assert hwid.legacy_hwid(getnode=lambda: 777) == "777"


def test_candidate_hwids_keeps_the_legacy_value_for_migration():
    candidates = hwid.candidate_hwids(
        is_mac=True,
        getnode=lambda: 123456,
        uuid_reader=lambda is_mac=True: ("PLATFORM-UUID", "ioreg"),
    )
    assert candidates == [hwid.fingerprint("PLATFORM-UUID"), "123456"]


def test_candidate_hwids_deduplicates():
    candidates = hwid.candidate_hwids(
        is_mac=True,
        getnode=lambda: 123456,
        uuid_reader=lambda is_mac=True: (None, None),
    )
    assert candidates == ["123456"]


def test_deep_candidates_include_the_other_platform_uuid_source(completed):
    def runner(argv):
        if argv[0] == "ioreg":
            return completed(stdout=IOREG_OUTPUT)
        return completed(stdout=PROFILER_OUTPUT)

    values = hwid.candidate_hwids(
        is_mac=True,
        getnode=lambda: 123456,
        uuid_reader=lambda is_mac=True: ("6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60", "ioreg"),
        deep=True,
        uuid_runner=runner,
    )
    assert values[0] == hwid.fingerprint("6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60")
    assert hwid.fingerprint("0A1B2C3D-4E5F-6071-8293-A4B5C6D7E8F9") in values


def test_deep_probe_prefers_a_strong_fingerprint_over_a_weak_fallback(completed):
    def runner(argv):
        if argv[0] == "ioreg":
            return completed(stdout=IOREG_OUTPUT)
        return completed(returncode=1)

    values = hwid.candidate_hwids(
        is_mac=True,
        getnode=lambda: 123456,
        uuid_reader=lambda is_mac=True: (None, None),
        deep=True,
        uuid_runner=runner,
    )
    assert values[0] == hwid.fingerprint("6F1C0B2A-9A2E-4C7B-9D3F-1B2C3D4E5F60")
    assert "123456" in values


def test_deep_candidates_cover_uuid_letter_case(completed):
    lower = "6f1c0b2a-9a2e-4c7b-9d3f-1b2c3d4e5f60"

    def runner(argv):
        if argv[0] == "ioreg":
            return completed(stdout=f'\n  "IOPlatformUUID" = "{lower}"\n')
        return completed(returncode=1)

    values = hwid.candidate_hwids(
        is_mac=True,
        getnode=lambda: 123456,
        uuid_reader=lambda is_mac=True: (lower, "ioreg"),
        deep=True,
        uuid_runner=runner,
    )
    assert hwid.fingerprint(lower) in values
    assert hwid.fingerprint(lower.upper()) in values


def test_windows_hwid_uses_the_machine_guid():
    value = hwid.compute_hwid(
        is_mac=False,
        is_windows=True,
        getnode=lambda: 999,
        windows_guid_reader=lambda: "abc-123",
    )
    assert value == hwid.windows_fingerprint("abc-123")
    assert value.startswith("win-")
    assert len(value) == len("win-") + 16


def test_windows_hwid_falls_back_to_the_node_when_the_registry_is_missing():
    assert (
        hwid.compute_hwid(
            is_mac=False,
            is_windows=True,
            getnode=lambda: 999,
            windows_guid_reader=lambda: None,
        )
        == "999"
    )
    assert hwid.candidate_hwids(
        is_mac=False,
        is_windows=True,
        getnode=lambda: 999,
        windows_guid_reader=lambda: None,
    ) == ["999"]

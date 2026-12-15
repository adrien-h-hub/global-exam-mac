"""The English/French catalog must stay complete and never break the UI."""

import pytest

from client.orbit import i18n


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


class Result:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def test_both_languages_cover_every_english_key():
    assert i18n.missing_keys("en") == set()
    assert i18n.missing_keys("fr") == set()
    assert len(i18n.CATALOG["en"]) > 100


def test_placeholders_match_between_languages():
    for key, english in i18n.CATALOG["en"].items():
        french = i18n.CATALOG["fr"][key]
        assert i18n.placeholders(english) == i18n.placeholders(french), key


def test_next_step_copy_has_english_and_french_variants():
    assert i18n.translate("en", "next.action.resume") == "Resume batch"
    assert i18n.translate("fr", "next.action.resume") == "Reprendre le lot"
    assert "Réessayer" in i18n.translate("fr", "next.action.retry")
    assert i18n.translate("fr", "next.title.idle") == "Prochain lot"


def test_translate_formats_and_falls_back_safely():
    assert i18n.translate("en", "start") == "Start batch"
    assert i18n.translate("fr", "start") == "Démarrer le lot"
    assert i18n.translate("en", "progress.status", completed=2, total=5) == "Activity 2 / 5"
    assert i18n.translate("en", "does.not.exist") == "does.not.exist"
    # A missing substitution must not raise inside a Tk callback.
    assert "{completed}" in i18n.translate("en", "progress.status")


def test_missing_french_key_falls_back_to_english():
    i18n.CATALOG["fr"].pop("start", None)
    try:
        assert i18n.translate("fr", "start") == i18n.CATALOG["en"]["start"]
    finally:
        i18n.CATALOG["fr"]["start"] = "Démarrer le lot"


def test_set_language_only_accepts_known_values():
    assert i18n.set_language("FR") == "fr"
    assert i18n.get_language() == "fr"
    assert i18n.set_language("de") == "fr"
    assert i18n.set_language("en") == "en"


def test_t_uses_the_process_language():
    i18n.set_language("fr")
    assert i18n.t("pause") == "Pause"
    assert "Erreur" in i18n.t("engine.error_stopped")
    i18n.set_language("en")
    assert "Restart Engine" in i18n.t("engine.error_stopped")


def test_normalise_and_resolve_language():
    assert i18n.normalise_language(None) == "auto"
    assert i18n.normalise_language("FR") == "fr"
    assert i18n.normalise_language("de") == "auto"
    assert i18n.resolve_language("fr", detected="en") == "fr"
    assert i18n.resolve_language("auto", detected="fr-CA") == "fr"
    assert i18n.resolve_language("auto", detected="de") == "en"


def test_system_language_reads_macos_apple_languages():
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        return Result('(\n    "fr-FR",\n    "en-US"\n)\n')

    assert i18n.system_language(runner=runner, is_mac=True) == "fr"
    assert calls == [["defaults", "read", "-g", "AppleLanguages"]]
    assert i18n.system_language(
        runner=lambda *a, **k: Result('(\n    "en-US",\n    "fr-FR"\n)'), is_mac=True
    ) == "en"


def test_system_language_falls_back_to_the_posix_locale():
    assert i18n.system_language(environ={"LANG": "fr_FR.UTF-8"}, is_mac=False) == "fr"
    assert i18n.system_language(environ={"LC_ALL": "en_GB.UTF-8"}, is_mac=False) == "en"
    assert i18n.system_language(environ={}, is_mac=False) == "en"


def test_system_language_survives_a_broken_defaults_command():
    def runner(*args, **kwargs):
        raise OSError("defaults missing")

    assert i18n.system_language(runner=runner, environ={"LANG": "fr_FR"}, is_mac=True) == "fr"


def test_language_names_and_placeholders_helpers():
    assert i18n.LANGUAGE_NAMES["fr"] == "Français"
    assert i18n.placeholders("Hello {name}, {count:0.0f}") == {"name", "count"}
    assert i18n.available_languages() == ("en", "fr")
    assert i18n.missing_keys("de") == set(i18n.CATALOG["en"])


def test_update_popup_copy_exists_in_english_and_french():
    assert i18n.translate("en", "update.prompt.body", version="3.7.0") == (
        "A new version 3.7.0 is available."
    )
    assert i18n.translate("fr", "update.prompt.body", version="3.7.0") == (
        "Une nouvelle version 3.7.0 est disponible."
    )
    assert i18n.translate("en", "update.prompt.now") == "Update now"
    assert i18n.translate("fr", "update.prompt.now") == "Mettre à jour maintenant"
    assert i18n.translate("en", "update.prompt.later") == "Later"
    assert i18n.translate("fr", "update.prompt.later") == "Plus tard"

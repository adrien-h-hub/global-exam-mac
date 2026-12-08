from client.orbit import config, logging_setup


def test_configure_tees_emit_into_a_rotating_file(tmp_path):
    path = logging_setup.configure(directory=str(tmp_path))
    try:
        config.emit("engine ready")
        config.emit("browser launched")
    finally:
        logging_setup.shutdown()
    text = open(path, encoding="utf-8").read()
    assert "engine ready" in text
    assert "browser launched" in text
    assert path.endswith("orbitautopilot.log")


def test_reconfiguring_replaces_the_handler_instead_of_duplicating(tmp_path):
    first = logging_setup.configure(directory=str(tmp_path))
    config.emit("one")
    second = logging_setup.configure(directory=str(tmp_path))
    assert first == second
    config.emit("two")
    logging_setup.shutdown()
    lines = [line for line in open(second, encoding="utf-8").read().splitlines() if line]
    assert len(lines) == 2
    assert "one" in lines[0]
    assert "two" in lines[1]


def test_shutdown_removes_the_sink(tmp_path):
    logging_setup.configure(directory=str(tmp_path))
    logging_setup.shutdown()
    config.emit("after shutdown")
    text = open(tmp_path / "orbitautopilot.log", encoding="utf-8").read()
    assert "after shutdown" not in text


def test_a_broken_sink_never_breaks_emit(capsys):
    def sink(line):
        raise RuntimeError("disk full")

    config.set_log_sink(sink)
    try:
        config.emit("still printed")
    finally:
        config.set_log_sink(None)
    assert capsys.readouterr().out == "still printed\n"

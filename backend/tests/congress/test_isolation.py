"""Downloaded files are parsed in a separate process that can be killed."""
import os
import time

import pytest

from app.congress import Isolated
from app.congress.Common import SourceError


@pytest.fixture
def doubles(monkeypatch):
    monkeypatch.setenv("CONGRESS_ISOLATE_PARSERS", "1")
    for name in ("hang", "crash", "explode", "refuse", "echo_pid"):
        monkeypatch.setitem(Isolated._FUNCTIONS, name, ("tests.congress.parser_doubles", name))


def test_parsing_runs_in_another_process(doubles):
    assert Isolated.run("echo_pid", b"") != os.getpid()


def test_a_hung_parser_is_killed_at_the_timeout(doubles):
    started = time.monotonic()
    with pytest.raises(SourceError, match="too long"):
        Isolated.run("hang", b"", timeout=3)
    assert time.monotonic() - started < 20


def test_a_parser_that_dies_is_reported_not_fatal(doubles):
    with pytest.raises(SourceError, match="parser stopped"):
        Isolated.run("crash", b"")


def test_unexpected_errors_are_reported_by_type_only(doubles):
    with pytest.raises(SourceError) as e:
        Isolated.run("explode", b"")
    assert "ZeroDivisionError" in str(e.value) and "secret" not in str(e.value)


def test_source_errors_keep_their_message(doubles):
    with pytest.raises(SourceError, match="999 pages"):
        Isolated.run("refuse", b"")


def test_only_whitelisted_parsers_can_run():
    with pytest.raises(ValueError):
        Isolated.run("os.system", b"echo hi")

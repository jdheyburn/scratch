"""Streaming a remote command's output: curl's progress bar must reach the
terminal as curl wrote it, and the error message must be the last whole line."""

import pytest
from musiclib.errors import RemoteError

from musictrack.sources.dee import stream


def test_carriage_returns_reach_the_terminal_untouched(capfd):
    stream(["sh", "-c", "printf '##  10%%\\r####  20%%\\r' >&2"], "")
    assert "##  10%\r####  20%\r" in capfd.readouterr().err


def test_error_is_the_last_whole_line_even_across_chunks():
    filler = "x" * 250
    script = f"printf '{filler}\\nnot a zip\\n' >&2; exit 1"
    with pytest.raises(RemoteError, match=r"^not a zip$"):
        stream(["sh", "-c", script], "")


def test_stdin_reaches_the_command(capfd):
    stream(["sh", "-c", "cat >&2"], 'url = "x"\n')
    assert 'url = "x"' in capfd.readouterr().err

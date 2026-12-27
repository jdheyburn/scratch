"""The one way both tools reach dee: capture, streaming and interactive runs."""

import os

import pytest

from musicserver.ssh import (
    RemoteError,
    interactive_command,
    run_remote,
    run_with_input,
    stream,
)


@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    """An `ssh` on PATH that runs its last argument in sh, and logs its argv."""
    log = tmp_path / "argv"
    ssh = tmp_path / "ssh"
    ssh.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > {log}\nfor last; do :; done\nexec sh -c "$last"\n'
    )
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return log


def test_run_remote_returns_stdout_and_overrides_the_tmux_session(fake_ssh):
    assert run_remote("echo hello") == "hello\n"
    argv = fake_ssh.read_text().splitlines()
    assert argv == ["-o", "RemoteCommand=none", "-o", "RequestTTY=no", "dee", "echo hello"]


def test_run_with_input_feeds_stdin(fake_ssh):
    assert run_with_input("cat", "secret") == "secret"


@pytest.mark.parametrize(
    ("script", "message"),
    [("echo broken >&2; exit 3", r"^broken$"), ("exit 3", r"^ssh failed \(3\)$")],
)
@pytest.mark.parametrize("run", [run_remote, lambda script: run_with_input(script, "")])
def test_a_failed_command_raises(fake_ssh, run, script, message):
    with pytest.raises(RemoteError, match=message):
        run(script)


def test_interactive_command_asks_for_a_terminal():
    """`-t` with no RequestTTY=no, which would take away beets' prompts."""
    assert interactive_command("beet import x") == [
        "ssh",
        "-t",
        "-o",
        "RemoteCommand=none",
        "dee",
        "beet import x",
    ]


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

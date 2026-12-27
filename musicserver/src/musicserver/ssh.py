"""Running commands on dee, the music server.

Four ways in: a plain capture; with input on stdin, so a signed URL never sits
in anyone's argv; streaming, so curl's progress reaches the terminal; and
interactive, for beets' prompts.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence

HOST = "dee"

# `Host dee` sets RemoteCommand=tmux + RequestTTY, which makes ssh refuse to run
# a command at all. Override inline rather than depending on the -no-tmux alias.
SSH_OPTS = ["-o", "RemoteCommand=none", "-o", "RequestTTY=no"]


class RemoteError(Exception):
    """A command run on the music server failed."""


def _capture(script: str, stdin: str | None) -> str:
    result = subprocess.run(
        ["ssh", *SSH_OPTS, HOST, script], input=stdin, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RemoteError(result.stderr.strip() or f"ssh failed ({result.returncode})")
    return result.stdout


def run_remote(script: str) -> str:
    """Run a shell snippet on dee and return its stdout."""
    return _capture(script, None)


def run_with_input(script: str, stdin: str) -> str:
    """Run a snippet on dee with `stdin` fed to it, and return its stdout."""
    return _capture(script, stdin)


def run_streaming(script: str, stdin: str) -> None:
    """Like `run_with_input`, but stderr, where curl draws its progress bar,
    reaches the terminal as it arrives."""
    stream(["ssh", *SSH_OPTS, HOST, script], stdin)


def stream(argv: Sequence[str], stdin: str) -> None:
    """Run `argv`, echoing its stderr byte for byte and keeping it for the error.

    Bytes, not text: text mode turns curl's `\r` redraws into newlines, one
    line per redraw. The error is the last whole line, read once at the end.
    """
    process = subprocess.Popen(list(argv), stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert process.stdin is not None and process.stderr is not None
    process.stdin.write(stdin.encode())
    process.stdin.close()
    fd = process.stderr.fileno()
    kept = bytearray()
    # os.read returns whatever has arrived, so each redraw shows promptly.
    for chunk in iter(lambda: os.read(fd, 256), b""):
        sys.stderr.buffer.write(chunk)
        sys.stderr.buffer.flush()
        kept += chunk
    if process.wait() != 0:
        lines = [line.strip() for line in kept.decode(errors="replace").splitlines()]
        last = next((line for line in reversed(lines) if line), "")
        raise RemoteError(last or f"ssh failed ({process.returncode})")


def interactive_command(script: str) -> list[str]:
    """The ssh command that runs `script` on dee with a terminal attached."""
    return ["ssh", "-t", "-o", "RemoteCommand=none", HOST, script]


def run_interactive(argv: Sequence[str]) -> int:
    """Hand the terminal over, for prompts like beets'. Returns the exit code."""
    return subprocess.run(list(argv), check=False).returncode

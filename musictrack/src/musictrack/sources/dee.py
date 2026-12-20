"""Running things on dee beyond `run_remote`'s plain capture: with input on
stdin, so a signed URL never sits in anyone's argv; streaming, so curl's
progress reaches the terminal; and interactive, for beets' prompts."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence

from musiclib.errors import RemoteError
from musiclib.remote import HOST, SSH_OPTS


def run_with_input(script: str, stdin: str) -> str:
    """Run a snippet on dee with `stdin` fed to it, and return its stdout."""
    result = subprocess.run(
        ["ssh", *SSH_OPTS, HOST, script], input=stdin, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RemoteError(result.stderr.strip() or f"ssh failed ({result.returncode})")
    return result.stdout


def run_streaming(script: str, stdin: str) -> None:
    """Like `run_with_input`, but output goes straight to the terminal.

    stderr is still captured for the error message, so curl's progress bar,
    which curl writes to stderr, is passed through as it arrives.
    """
    process = subprocess.Popen(
        ["ssh", *SSH_OPTS, HOST, script],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdin is not None and process.stderr is not None
    process.stdin.write(stdin)
    process.stdin.close()
    stderr = process.stderr
    tail: list[str] = []
    for chunk in iter(lambda: stderr.read(256), ""):
        print(chunk, end="", flush=True)
        tail = (tail + chunk.splitlines())[-5:]
    if process.wait() != 0:
        raise RemoteError(tail[-1].strip() if tail else f"ssh failed ({process.returncode})")


def run_interactive(argv: Sequence[str]) -> int:
    """Hand the terminal over, for prompts like beets'. Returns the exit code."""
    return subprocess.run(list(argv), check=False).returncode

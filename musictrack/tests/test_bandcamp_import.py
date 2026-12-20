"""Importing Bandcamp downloads under supervision, and deciding afterwards
which ones beets actually took.

beets can't be run here, so the import script runs under zsh with a stand-in
`beet`, and verification is fed what `beet ls` would print.
"""

import os
import shlex
import shutil
import subprocess

import pytest

from musictrack.sources.bandcamp_import import (
    added_query,
    import_command,
    judge,
    markers_script,
    read_markers,
    verify,
)

ZSH = shutil.which("zsh") or ""
LIB = "/mnt/nfs/Backup/media/music"


def zsh(script, path=None):
    env = {**os.environ, "PATH": f"{path}:{os.environ['PATH']}"} if path else None
    result = subprocess.run([ZSH, "-c", script], capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.skipif(not ZSH, reason="needs zsh")
def test_import_command_marks_then_imports_each(tmp_path):
    dests = ["A - B (1)", "It's (2)"]
    argv = import_command(dests, str(tmp_path))
    assert argv[:5] == ["ssh", "-t", "-o", "RemoteCommand=none", "dee"]
    script = argv[5]
    first, second = script.index("beet import 'A - B (1)'"), script.index("beet import 'It'")
    assert script.index("'A - B (1)'/.import-started") < first < second
    assert "--search-id" not in script
    for dest in dests:
        (tmp_path / dest).mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "beet").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "beet").chmod(0o755)
    zsh(script, path=bin_dir)
    for dest in dests:
        assert (tmp_path / dest / ".import-started").read_text().startswith("20")


@pytest.mark.skipif(not ZSH, reason="needs zsh")
def test_markers_script_under_zsh(tmp_path):
    marked = tmp_path / "a (1)"
    marked.mkdir()
    (marked / ".import-started").write_text("2026-12-20T20:00:00\n")
    for n in range(3):
        (marked / f"{n}.flac").write_bytes(b"")
    (tmp_path / "b (2)").mkdir()
    marks, now = read_markers(zsh(markers_script(["a (1)", "b (2)"], str(tmp_path))))
    assert marks == {"a (1)": ("2026-12-20T20:00:00", 3)}
    assert now.startswith("20")


def test_added_query_quotes_format_and_range():
    query = added_query("2026-12-20T20:00:00", "2026-12-20T20:05:00")
    assert "'$album_id@@$path'" in query
    assert shlex.split(query) == [
        "beet",
        "ls",
        "-f",
        "$album_id@@$path",
        "added:2026-12-20T20:00:00..2026-12-20T20:05:00",
    ]


def test_judge_passes_album_with_enough_items():
    lines = [f"7@@{LIB}/X/Y/0{n} X - T.flac" for n in range(1, 4)]
    assert judge(3, lines) == f"{LIB}/X/Y"


def test_judge_multi_disc_returns_album_folder():
    lines = [f"7@@{LIB}/X/Y/CD1/01 a.flac", f"7@@{LIB}/X/Y/CD2/01 b.flac"]
    assert judge(2, lines) == f"{LIB}/X/Y"


def test_old_copy_in_library_does_not_pass():
    """Skipped at the prompt: nothing was added in the window, even though an
    older album of the same name sits in the library outside it."""
    assert judge(3, []) is None


def test_merge_counts_new_items_only():
    lines = [f"5@@{LIB}/Old/Album/01 a.flac", f"5@@{LIB}/Old/Album/02 b.flac"]
    assert judge(3, lines) is None
    assert judge(2, lines) == f"{LIB}/Old/Album"


def test_verify_uses_consecutive_windows():
    asked = []

    def run(script):
        if script.startswith("beet ls"):
            asked.append(script)
            if "added:S1..S2" in script:
                return f"1@@{LIB}/A/B/01.flac\n1@@{LIB}/A/B/02.flac\n"
            return ""
        return "d1@@S1@@2\nd2@@S2@@1\nnow@@NOW\n"

    result = verify(["d1", "d2", "d3"], run, "/pending")
    assert asked == [added_query("S1", "S2"), added_query("S2", "NOW")]
    assert result == {"d1": f"{LIB}/A/B", "d2": None, "d3": None}

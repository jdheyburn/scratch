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
    beet_import,
    import_command,
    judge,
    markers_script,
    read_markers,
    singleton_step,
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
def test_import_command_stamps_each_album_with_its_bandcamp_id(tmp_path):
    """The id outlives renames at the prompt and Use-as-is, so the backlog
    knows the album is owned whatever beets ends up calling it."""
    script = import_command(["Bok Bok - Vol 2 (85550951)", "hand made"], str(tmp_path))[5]
    assert "beet import --set bandcamp_id=85550951 'Bok Bok - Vol 2 (85550951)'" in script
    assert "beet import 'hand made'" in script


def test_import_command_marks_then_imports_each(tmp_path):
    dests = ["A - B (1)", "It's (2)"]
    argv = import_command(dests, str(tmp_path))
    assert argv[:5] == ["ssh", "-t", "-o", "RemoteCommand=none", "dee"]
    script = argv[5]
    first, second = script.index("bandcamp_id=1 'A - B (1)'"), script.index("bandcamp_id=2 'It'")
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
    track = tmp_path / "c (3)"
    track.mkdir()
    (track / ".import-started").write_text("2026-12-20T20:05:00\n")
    (track / ".singleton").touch()
    (track / "c (3).flac").write_bytes(b"")
    dests = ["a (1)", "b (2)", "c (3)"]
    marks, now = read_markers(zsh(markers_script(dests, str(tmp_path))))
    assert marks == {
        "a (1)": ("2026-12-20T20:00:00", 3, False),
        "c (3)": ("2026-12-20T20:05:00", 1, True),
    }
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


def test_added_query_can_scope_to_a_purchase():
    query = added_query("2026-12-20T20:00:00", "2026-12-20T20:05:00", "547528298")
    assert shlex.split(query)[-1] == "bandcamp_id::^547528298$"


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
            if "added:2026-12-20T20:00:00..2026-12-20T20:05:00" in script:
                return f"1@@{LIB}/A/B/01.flac\n1@@{LIB}/A/B/02.flac\n"
            return ""
        return (
            "d1@@2026-12-20T20:00:00@@2@@0\n"
            "d2@@2026-12-20T20:05:00@@1@@0\n"
            "now@@2026-12-20T20:09:00\n"
        )

    result = verify(["d1", "d2", "d3"], run, "/pending")
    assert asked == [
        added_query("2026-12-20T20:00:00", "2026-12-20T20:05:00"),
        added_query("2026-12-20T20:05:00", "2026-12-20T20:09:00"),
    ]
    assert result == {"d1": f"{LIB}/A/B", "d2": None, "d3": None}


def fake_beet(tmp_path, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "beet").write_text(f"#!/bin/sh\n{body}\n")
    (bin_dir / "beet").chmod(0o755)
    return bin_dir


@pytest.mark.skipif(not ZSH, reason="needs zsh")
def test_stale_markers_are_cleared_before_any_import(tmp_path):
    """A leftover keeps the marker from the run it was skipped in. If this
    session dies before reaching it, verify must not find that old marker."""
    for dest in ("a (1)", "b (2)"):
        (tmp_path / dest).mkdir()
    (tmp_path / "b (2)" / ".import-started").write_text("2026-12-20T20:00:00\n")
    bin_dir = fake_beet(tmp_path, "kill -KILL $PPID")
    script = import_command(["a (1)", "b (2)"], str(tmp_path))[5]
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    subprocess.run([ZSH, "-c", script], env=env, capture_output=True)
    assert (tmp_path / "a (1)" / ".import-started").exists()
    assert not (tmp_path / "b (2)" / ".import-started").exists()


@pytest.mark.skipif(not ZSH, reason="needs zsh")
def test_ctrl_c_at_one_prompt_still_runs_the_rest(tmp_path):
    """^C reaches the whole foreground process group. zsh, dee's login shell,
    would otherwise die with the beets it interrupted."""
    for dest in ("a (1)", "b (2)"):
        (tmp_path / dest).mkdir()
    bin_dir = fake_beet(
        tmp_path,
        'for d; do :; done; case "$d" in a*) kill -INT 0; sleep 1;; *) touch "$d/imported";; esac',
    )
    script = import_command(["a (1)", "b (2)"], str(tmp_path))[5]
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    subprocess.run([ZSH, "-c", script], env=env, capture_output=True, start_new_session=True)
    assert (tmp_path / "b (2)" / "imported").exists()


def test_verify_reversed_window_is_none():
    """An out-of-order marker must never become a beets range: beets swaps a
    reversed range, which would hand this album someone else's items."""
    asked = []

    def run(script):
        if script.startswith("beet ls"):
            asked.append(script)
            return f"1@@{LIB}/V/A/01.flac\n"
        return (
            "d1@@2026-12-22T10:00:00@@1@@0\n"
            "d2@@2026-12-20T20:00:00@@1@@0\n"
            "now@@2026-12-22T11:00:00\n"
        )

    result = verify(["d1", "d2"], run, "/pending")
    assert result["d1"] is None
    assert added_query("2026-12-22T10:00:00", "2026-12-20T20:00:00") not in asked


def test_a_singleton_import_adds_s():
    assert beet_import("Bok Bok - It's $5 (2)", singleton=True) == (
        "beet import -s --set bandcamp_id=2 'Bok Bok - It'\"'\"'s $5 (2)'"
    )


def test_singleton_step_fills_album_artist_and_album_only_where_empty():
    """Plex files a singleton with no album artist under Various Artists, and
    one with no album as "Unknown Album]"."""
    assert singleton_step("X (2)") == (
        "beet modify -y singleton:true 'bandcamp_id::^2$' 'albumartist::^$' 'albumartist=$artist'"
        "; beet modify -y singleton:true 'bandcamp_id::^2$' 'album::^$' 'album=$title'"
    )


def test_singleton_step_needs_an_id():
    assert singleton_step("hand made") == ""


@pytest.mark.skipif(not ZSH, reason="needs zsh")
def test_import_command_imports_marked_folders_as_singletons(tmp_path):
    """The marker is on disk, so a track left from an earlier run imports as
    a singleton too."""
    dests = ["A - B (1)", "Bok Bok - It's $5 (2)"]
    for dest in dests:
        (tmp_path / dest).mkdir()
    (tmp_path / dests[1] / ".singleton").touch()
    calls = tmp_path / "calls"
    bin_dir = fake_beet(tmp_path, f'echo "$*" >> {shlex.quote(str(calls))}')
    zsh(import_command(dests, str(tmp_path))[5], path=bin_dir)
    assert calls.read_text().splitlines() == [
        "import --set bandcamp_id=1 A - B (1)",
        "import -s --set bandcamp_id=2 Bok Bok - It's $5 (2)",
        "modify -y singleton:true bandcamp_id::^2$ albumartist::^$ albumartist=$artist",
        "modify -y singleton:true bandcamp_id::^2$ album::^$ album=$title",
    ]


def test_verify_passes_a_singleton():
    """beets prints an empty album id for a singleton: one FLAC in, one item out."""

    def run_with(listing):
        def run(script):
            if script.startswith("beet ls"):
                return listing
            return "d (5)@@2026-12-22T19:00:00@@1@@1\nnow@@2026-12-22T19:01:00\n"

        return run

    took = run_with(f"@@{LIB}/Singles/Bok Bok - Pure Shores.flac\n")
    assert verify(["d (5)"], took, "/pending") == {"d (5)": f"{LIB}/Singles"}
    assert verify(["d (5)"], run_with(""), "/pending") == {"d (5)": None}


def test_verify_counts_only_the_purchase_for_a_singleton():
    """Another singleton beets added in the window must not pass a track that
    was skipped at the prompt, or its download would be deleted."""
    asked = []

    def run(script):
        asked.append(script)
        if script.startswith("beet ls"):
            return ""
        return "d (5)@@2026-12-22T19:00:00@@1@@1\nnow@@2026-12-22T19:01:00\n"

    verify(["d (5)"], run, "/pending")
    assert asked[-1] == added_query("2026-12-22T19:00:00", "2026-12-22T19:01:00", "5")

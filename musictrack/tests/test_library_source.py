"""Reading beets. The runner is injected, so no test opens an SSH connection."""

import pytest

from musictrack.errors import LibraryError
from musictrack.sources.library import album_refs, track_refs


class _Runner:
    """A recording double for the injected runner. Matches the class-based
    spy convention already used in test_client.py, rather than bolting an
    attribute onto a bare function."""

    def __init__(self, output):
        self.output = output
        self.script = ""

    def __call__(self, script):
        self.script = script
        return self.output


def runner(output):
    return _Runner(output)


def test_albums_are_parsed_into_refs():
    run = runner("Theo Parrish@@Parallel Dimensions@@@@@@1\nzakè@@Lapis@@@@@@2\n")
    refs = album_refs(run)
    assert [(r.artist, r.album) for r in refs] == [
        ("Theo Parrish", "Parallel Dimensions"),
        ("zakè", "Lapis"),
    ]
    assert all(r.source == "beets" for r in refs)


def test_a_title_containing_a_pipe_survives():
    """The library holds 'Two Hands | One Engine'. A pipe delimiter would split
    that row in the wrong place and silently invent an album."""
    refs = album_refs(runner("Two Hands | One Engine@@Hecla@@@@@@3\n"))
    assert [(r.artist, r.album) for r in refs] == [("Two Hands | One Engine", "Hecla")]


def test_a_singleton_track_with_no_album_still_becomes_a_ref():
    """21 of 27 Bandcamp track purchases are singletons with an empty album."""
    refs = track_refs(runner("Zorrovian@@BIOS@@@@@@\n"))
    assert [(r.artist, r.album) for r in refs] == [("Zorrovian", "BIOS")]
    assert refs[0].source == "beets-track"


def test_blank_and_malformed_lines_are_skipped():
    refs = album_refs(runner("\nArtist@@Album@@@@@@4\ngarbage-with-no-delimiter\n"))
    assert len(refs) == 1


def test_the_album_query_asks_beets_for_albums_not_tracks():
    run = runner("")
    album_refs(run)
    assert "beet ls -a" in run.script
    assert "$albumartist@@$album" in run.script


def test_a_failing_runner_becomes_a_libraryerror():
    def boom(script):
        raise OSError("ssh: connect: host is down")

    with pytest.raises(LibraryError):
        album_refs(boom)


def test_albums_carry_their_bandcamp_id_and_address():
    """`bandcamp_id` is what (G)et stamps on an import; beets' Bandcamp plugin
    stores the album's page as `mb_albumid`. Either outlives a rename."""
    run = runner(
        "1-800 Techno@@For Several Eternals@@1845291423"
        "@@https://realdjcity.bandcamp.com/album/for-several-eternals@@2159\n"
        "Skee Mask@@Pool@@@@b0885c45-038f-40a7-8744-bd9e992df3a8@@5\n"
    )
    refs = album_refs(run)
    assert [(r.ref, r.url) for r in refs] == [
        ("1845291423", "https://realdjcity.bandcamp.com/album/for-several-eternals"),
        ("", ""),
    ]
    assert "%ifdef{bandcamp_id,$bandcamp_id}" in run.script
    assert "$mb_albumid" in run.script


def test_tracks_carry_their_bandcamp_id_and_address():
    run = runner("Zorrovian@@BIOS@@77@@https://zorrovian.bandcamp.com/track/bios@@\n")
    [ref] = track_refs(run)
    assert (ref.ref, ref.url) == ("77", "https://zorrovian.bandcamp.com/track/bios")
    assert "$mb_trackid" in run.script


def test_an_album_carries_its_beets_id():
    refs = album_refs(
        runner("Road Hog@@More Spares@@@@https://roadhog.bandcamp.com/album/more-spares@@1521\n")
    )
    assert refs[0].group == "1521"


def test_a_track_carries_its_album_id_and_a_singleton_none():
    """beets prints a singleton's `$album_id` as nothing."""
    run = runner("Road Hog@@Cylinder@@@@@@1521\nGirl Unit@@Wut@@@@@@\n")
    refs = track_refs(run)
    assert [r.group for r in refs] == ["1521", ""]
    assert "$album_id" in run.script

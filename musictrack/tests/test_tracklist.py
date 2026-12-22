"""Judging a backlog match by what the release contains. Each case is one
measured on the live library, 2026-12-22."""

import pytest

from musictrack.match import ABSENT, OWNED, PARTIAL, Match
from musictrack.models import AlbumRef
from musictrack.tracklist import judge, listed_titles, readings

ALBUM = AlbumRef(source="beets", artist="Artist", album="Album", ref="", group="1")
SINGLE = AlbumRef(source="beets-track", artist="Bok Bok", album="Ouais (River Moon Remix)", ref="")


def titles(prefix, count):
    return [f"{prefix} {n}" for n in range(1, count + 1)]


@pytest.mark.parametrize(
    ("bandcamp", "beets"),
    [
        ("Claes Algström-Ambient Nature", "Ambient Nature"),
        ("WYWD feat. Kelela", "WYWD"),
        ("Malon (featuring Marcus Price)", "Malon"),
        ("A1 Bedroom In My Bag", "Bedroom In My Bag"),
        ("Apiary [Digital Bonus]", "Apiary"),
        ("Bonus: Unsaid EP", "Unsaid EP"),
        ("Susumu Yokota - A1. Zenmai", "Zenmai"),
    ],
)
def test_known_spellings_agree(bandcamp, beets):
    assert readings(bandcamp) & readings(beets)


def test_different_titles_do_not_agree():
    assert not readings("Ouais") & readings("Ouais (River Moon Remix)")


def test_hekt_forever_is_a_different_release():
    """Palms Trax - Forever shares one title with Hekt - Forever, 1 of its 4."""
    held = ["Forever", "Equation", "Tonight", "Bonfire"]
    listed = ["Forever", *titles("Someday", 12)]
    assert judge(Match(OWNED, ALBUM, "title-only"), listed, held).verdict == ABSENT


def test_ikonika_warning_is_a_different_release():
    held = titles("Hot Chip", 12)
    listed = ["Warning", "Warning (Ikonika's Mix)", "Warning (Bok's Dub)"]
    assert judge(Match(OWNED, ALBUM, "title-only"), listed, held).verdict == ABSENT


def test_ouais_against_its_remix_single_is_absent():
    listed = ["Ouais", "Ouais (Instrumental)", "Sylvie", "Sylvie (Dub)"]
    found = judge(Match(OWNED, SINGLE, "track-loose"), listed, [SINGLE.album])
    assert found.verdict == ABSENT


def test_ablyss_is_partial_not_absent():
    """Measured from Bandcamp's side this reads 21/57, a different release.
    From beets' side every title is there: the loops were never downloaded."""
    held = titles("Ablyss", 21)
    listed = [*held, *(f"{t} (Loop)" for t in titles("Loop", 36))]
    found = judge(Match(OWNED, ALBUM, "album-exact"), listed, held)
    assert (found.verdict, found.held, found.listed, len(found.missing)) == (PARTIAL, 21, 57, 36)


def test_slow_dancing_society_is_partial():
    held = titles("Dim", 8)
    remixes = ["Radiance [awakened souls rework]", *titles("Remix", 7)]
    found = judge(Match(OWNED, ALBUM, "album-loose"), [*held, *remixes], held)
    assert (found.verdict, found.held, found.listed) == (PARTIAL, 8, 16)
    assert found.missing == tuple(remixes)
    assert found.library == ALBUM


def test_an_identity_match_with_retitled_tracks_is_owned():
    """Healing Sounds I titles its tracks `Title [Artist]`; beets doesn't."""
    found = judge(Match(OWNED, ALBUM, "bandcamp-id"), titles("Gaia", 28), titles("Leaf", 28))
    assert found.verdict == OWNED


def test_an_identity_match_short_of_tracks_is_partial():
    held = titles("Alpha", 5)
    extra = ["Drala (zakè remix)", "Alpha (Live)", "Amber (Demo)"]
    found = judge(Match(OWNED, ALBUM, "bandcamp-url"), [*held, *extra], held)
    assert (found.verdict, found.missing) == (PARTIAL, tuple(extra))


def test_a_name_match_with_most_titles_agreeing_is_owned():
    """Hearing the Water Before Seeing the Falls: 5 of 7 titles agree."""
    held = [*titles("Water", 5), "A Confluence (Edit)", "Dusk"]
    listed = [*titles("Water", 5), "A Confluence", "Dusk Above Delphinium Dew"]
    found = judge(Match(OWNED, ALBUM, "album-exact"), listed, held)
    assert found == Match(OWNED, ALBUM, "album-exact")


def test_short_count_with_every_title_found_names_only_the_unfound():
    held = ["Disappear", "Disappear"]
    listed = ["Disappear", "Between Thoughts", "Peace"]
    found = judge(Match(OWNED, ALBUM, "album-exact"), listed, held)
    assert (found.verdict, found.missing) == (PARTIAL, ("Between Thoughts", "Peace"))


@pytest.mark.parametrize(
    ("match", "listed", "held"),
    [
        (Match(OWNED, ALBUM, "album-exact"), [], ["A"]),
        (Match(OWNED, ALBUM, "album-exact"), ["A", "B"], []),
        (Match(OWNED, SINGLE, "bandcamp-id"), ["A", "B"], [SINGLE.album]),
        (Match(ABSENT), ["A"], ["A"]),
    ],
    ids=["no tracklist", "nothing held", "identity to a singleton", "no library row"],
)
def test_the_match_is_left_alone(match, listed, held):
    assert judge(match, listed, held) == match


def test_listed_titles_groups_tracks_by_purchase_in_order():
    rows = [
        AlbumRef(source="bandcamp-tracks", artist="A", album=title, ref=ref, group=ref)
        for ref, title in (("7", "One"), ("8", "Solo"), ("7", "Two"))
    ]
    assert listed_titles(rows) == {"7": ["One", "Two"], "8": ["Solo"]}

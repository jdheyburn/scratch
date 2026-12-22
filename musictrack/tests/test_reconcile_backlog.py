"""Bucketing the backlog once each match is judged by its tracklist."""

import pytest

from musictrack.commands.reconcile_backlog import (
    Backlog,
    is_track_purchase,
    judge_backlog,
    summary_line,
)
from musictrack.match import ABSENT, OWNED, POSSIBLE, LibraryIndex, Match
from musictrack.models import AlbumRef

RECORD = AlbumRef(source="beets", artist="36", album="Ablyss", ref="", group="1")
HELD = [f"Ablyss {n}" for n in range(1, 22)]
INDEX = LibraryIndex(
    albums=[RECORD],
    tracks=[
        AlbumRef(source="beets-track", artist="36", album=title, ref="", group="1")
        for title in HELD
    ],
)


def purchase(ref="77"):
    return AlbumRef(source="bandcamp-collection", artist="36", album="Ablyss", ref=ref)


def ablyss(extra):
    return {"77": [*HELD, *(f"Loop {n}" for n in range(1, extra + 1))]}


def test_a_kept_partial_is_hidden_while_the_count_matches():
    rows = [(purchase(), Match(OWNED, RECORD, "album-exact"))]
    backlog = judge_backlog(rows, ablyss(36), INDEX, {("bandcamp-collection", "77"): 57})
    assert (backlog.partial, backlog.kept) == ([], 1)


def test_a_kept_partial_shows_again_when_bandcamp_adds_tracks():
    rows = [(purchase(), Match(OWNED, RECORD, "album-exact"))]
    backlog = judge_backlog(rows, ablyss(36), INDEX, {("bandcamp-collection", "77"): 50})
    [(candidate, match)] = backlog.partial
    assert (candidate.ref, match.held, match.listed, backlog.kept) == ("77", 21, 57, 0)


def test_a_wrong_name_match_lands_in_absent():
    rows = [(purchase(), Match(OWNED, RECORD, "title-only"))]
    backlog = judge_backlog(rows, {"77": ["Someday", "Baby"]}, INDEX, {})
    [(_, match)] = backlog.absent
    assert match == Match(ABSENT)
    assert backlog.owned == []


def test_a_purchase_with_no_tracklist_keeps_its_verdict():
    rows = [(purchase(), Match(OWNED, RECORD, "album-exact"))]
    assert judge_backlog(rows, {}, INDEX, {}).owned == rows


def test_summary_line_counts_every_bucket():
    row = (purchase(), Match(OWNED, RECORD, "album-exact"))
    backlog = Backlog(owned=[row, row], possible=[row], partial=[row], absent=[], kept=3)
    assert summary_line(backlog) == "2 owned, 1 partial, 3 kept as they are, 1 worth a look"


HXC = AlbumRef(
    source="beets-track", artist="Bok Bok", album="Pure Shores [HXC Mix]", ref="", group="2155"
)
TUNE = AlbumRef(
    source="bandcamp-collection",
    artist="Bok Bok",
    album="Pure Shores [TOMMYTOMMY Bootleg] (2020)",
    ref="547528298",
    url="https://bokbok.bandcamp.com/track/pure-shores-tommytommy-bootleg-2020",
)


def test_a_track_purchase_with_only_a_loose_match_is_absent():
    backlog = judge_backlog([(TUNE, Match(POSSIBLE, HXC, "track-loose"))], {}, INDEX, {})
    assert backlog.absent == [(TUNE, Match(ABSENT, HXC, "track-loose"))]
    assert backlog.possible == []


def test_an_album_purchase_with_a_loose_match_stays_worth_a_look():
    rows = [(purchase(), Match(POSSIBLE, RECORD, "album-loose"))]
    assert judge_backlog(rows, {}, INDEX, {}).possible == rows


def test_a_track_purchase_owned_by_id_stays_owned():
    rows = [(TUNE, Match(OWNED, HXC, "bandcamp-id"))]
    assert judge_backlog(rows, {}, INDEX, {}).owned == rows


@pytest.mark.parametrize(
    ("url", "track"),
    [
        ("https://bokbok.bandcamp.com/track/x", True),
        ("https://3six.net/track/mist-2020-remaster", True),
        ("https://3six.net/album/ablyss", False),
        ("", False),
    ],
)
def test_is_track_purchase(url, track):
    candidate = AlbumRef(source="bandcamp-collection", artist="A", album="T", ref="1", url=url)
    assert is_track_purchase(candidate) is track

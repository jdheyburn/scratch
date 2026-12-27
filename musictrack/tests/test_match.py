"""Verdicts. The library here is tiny; the rules are the same ones the real
2020-album library was measured against."""

import pytest

from musictrack.match import ABSENT, OWNED, POSSIBLE, LibraryIndex, variants
from musictrack.models import AlbumRef


def album(artist, title):
    return AlbumRef(source="beets", artist=artist, album=title, ref="")


def track(artist, title):
    return AlbumRef(source="beets-track", artist=artist, album=title, ref="")


def want(artist, title):
    return AlbumRef(source="bandcamp-wishlist", artist=artist, album=title, ref="1")


@pytest.fixture
def library():
    return LibraryIndex(
        albums=[
            album("Theo Parrish", "Parallel Dimensions"),
            album("Shinichiro Yokota", "Pitstop Box LP"),
            album("Aly-Us, Classic Man, Suges", "Hardbody Dubs, Vol. 4"),
            album("Various Artists", "Pop Ambient 2026"),
            album("Skee Mask", "Pool"),
            album("Blue Channel", "Dubplate Vibing Part I"),
            album("Aaliyah feat. Drake", ""),
        ],
        tracks=[track("Zorrovian", "BIOS")],
    )


def test_an_exact_title_with_an_agreeing_artist_is_owned(library):
    found = library.look_up(want("Theo Parrish", "Parallel Dimensions"))
    assert found.verdict == OWNED
    assert found.library is not None and found.library.album == "Parallel Dimensions"


def test_a_loose_only_hit_is_never_owned(library):
    """'Pitstop Box' vs 'Pitstop Box LP' is the same record, but the loose tier
    also merges records that differ, so it can only ever suggest."""
    assert library.look_up(want("Shinichiro Yokota", "Pitstop Box")).verdict == POSSIBLE


def test_a_title_hit_with_a_disagreeing_artist_needs_a_look(library):
    found = library.look_up(want("Bok Bok", "Hardbody Dubs Vol 4"))
    assert found.verdict == POSSIBLE


def test_a_singleton_track_counts_as_owned(library):
    """21 of 27 Bandcamp track purchases live in beets with no album at all."""
    assert library.look_up(want("Zorrovian", "BIOS")).verdict == OWNED


def test_the_artist_is_read_out_of_the_title_when_band_name_is_a_label(library):
    """Bandcamp files this under the label 'Kontakt Records'."""
    found = library.look_up(want("Kontakt Records", "Blue Channel - Dubplate Vibing Part I"))
    assert found.verdict == OWNED


def test_a_catalogue_number_prefix_still_finds_the_album(library):
    """The prefix survives the exact tier but not the loose one, so this is an
    album-loose hit: worth a look, never owned outright."""
    found = library.look_up(want("Skee Mask", "ITLP09 - Pool"))
    assert found.verdict == POSSIBLE
    assert found.tier == "album-loose"


def test_two_compilations_match_each_other(library):
    assert library.look_up(want("Various", "Pop Ambient 2026")).verdict == OWNED


def test_nothing_like_it_is_absent(library):
    assert library.look_up(want("Lucy Gooch", "Rushing")).verdict == ABSENT


def test_a_title_with_no_ascii_equivalent_never_matches_a_blank_library_title(library):
    """`_fold` drops anything with no ASCII equivalent, so a title written
    entirely in another script collapses to the same empty key as a genuinely
    blank library title. Empty is not a title either side owns."""
    assert library.look_up(want("Some Artist", "キャット")).verdict == ABSENT


def test_a_symbol_only_title_never_matches_a_blank_library_title(library):
    assert library.look_up(want("Some Artist", "( ͡° ͜ʖ ͡°)")).verdict == ABSENT


def test_variants_offers_the_label_reading_second():
    assert variants("Kontakt Records", "Blue Channel - Dubplate Vibing") == [
        ("Kontakt Records", "Blue Channel - Dubplate Vibing"),
        ("Blue Channel", "Dubplate Vibing"),
        ("Kontakt Records", "Dubplate Vibing"),
    ]


def test_variants_leaves_a_title_without_a_dash_alone():
    assert variants("Zorrovian", "BIOS") == [("Zorrovian", "BIOS")]


def test_variants_reads_the_head_as_the_title_when_the_tail_is_the_artist():
    title = "CONTINENTAL TECHNO VERSION ONE - LEVON VINCENT"
    assert variants("Levon Vincent", title) == [
        ("Levon Vincent", title),
        ("Levon Vincent", "CONTINENTAL TECHNO VERSION ONE"),
    ]


def test_an_artist_suffix_never_matches_a_self_titled_album():
    """A track purchase has no tracklist, so nothing later corrects this."""
    library = LibraryIndex(albums=[album("Levon Vincent", "Levon Vincent")], tracks=[])
    bought = want("Levon Vincent", "CONTINENTAL TECHNO VERSION ONE - LEVON VINCENT")
    assert library.look_up(bought).verdict == ABSENT


def test_an_artist_suffix_still_finds_the_track():
    library = LibraryIndex(
        albums=[], tracks=[track("Levon Vincent", "Continental Techno Version One")]
    )
    bought = want("Levon Vincent", "CONTINENTAL TECHNO VERSION ONE - LEVON VINCENT")
    assert library.look_up(bought).verdict == OWNED


def test_a_self_titled_album_under_its_own_name_twice_is_owned():
    library = LibraryIndex(albums=[album("Levon Vincent", "Levon Vincent")], tracks=[])
    assert library.look_up(want("Levon Vincent", "Levon Vincent - Levon Vincent")).verdict == OWNED


def test_a_bandcamp_id_beats_any_renaming():
    """(G)et stamps `bandcamp_id`; a rename at the beets prompt keeps it."""
    library = LibraryIndex(
        albums=[AlbumRef("beets", "Ohm & Kvadrant", "Treasure Of King's Garden", "2443184114")],
        tracks=[],
    )
    bought = AlbumRef(
        "bandcamp-collection",
        "Kontakt Records",
        "Ohm & Kvadrant - Treasure Of King's Garden / Levon Vincent & Deadbeat RMX",
        "2443184114",
    )
    found = library.look_up(bought)
    assert (found.verdict, found.tier) == (OWNED, "bandcamp-id")


@pytest.mark.parametrize(
    "address",
    [
        "https://pitp.bandcamp.com/album/rushing",
        "http://pitp.bandcamp.com/album/rushing/",
        "https://PITP.bandcamp.com/album/rushing?from=fanpub",
    ],
)
def test_a_bandcamp_address_beats_any_renaming(address):
    library = LibraryIndex(
        albums=[AlbumRef("beets", "1-800 Techno", "Renamed", "", address)],
        tracks=[],
    )
    bought = AlbumRef(
        "bandcamp-collection", "Dj City", "Rushing", "9", "https://pitp.bandcamp.com/album/rushing"
    )
    found = library.look_up(bought)
    assert (found.verdict, found.tier) == (OWNED, "bandcamp-url")


def test_a_singleton_track_purchase_matches_by_address():
    library = LibraryIndex(
        albums=[],
        tracks=[
            AlbumRef(
                "beets-track", "Zorrovian", "BIOS (edit)", "", "https://z.bandcamp.com/track/bios"
            )
        ],
    )
    bought = AlbumRef(
        "bandcamp-collection", "Zorrovian", "BIOS", "5", "https://z.bandcamp.com/track/bios"
    )
    assert library.look_up(bought).tier == "bandcamp-url"


def test_another_shops_id_never_matches_a_bandcamp_id():
    """Spotify and Raindrop refs are their own ids; one equal to a stamped
    Bandcamp id is a coincidence, not ownership."""
    library = LibraryIndex(albums=[AlbumRef("beets", "A", "B", "42")], tracks=[])
    assert library.look_up(AlbumRef("spotify", "X", "Y", "42")).verdict == ABSENT


def test_a_musicbrainz_id_is_not_an_address():
    library = LibraryIndex(albums=[AlbumRef("beets", "A", "B", "", "")], tracks=[])
    assert library.look_up(AlbumRef("bandcamp-collection", "X", "Y", "", "")).verdict == ABSENT


def test_held_lists_an_albums_tracks_by_group():
    record = AlbumRef(source="beets", artist="Road Hog", album="More Spares", ref="", group="1521")
    tracks = [
        AlbumRef(source="beets-track", artist="Road Hog", album=title, ref="", group=group)
        for title, group in (("Engine Bake", "1521"), ("Cylinder", "1521"), ("Elsewhere", "9"))
    ]
    index = LibraryIndex(albums=[record], tracks=tracks)
    assert index.held(record) == ["Engine Bake", "Cylinder"]


def test_an_album_without_a_group_holds_nothing():
    record = AlbumRef(source="beets", artist="Road Hog", album="More Spares", ref="")
    track = AlbumRef(source="beets-track", artist="Road Hog", album="Cylinder", ref="")
    assert LibraryIndex(albums=[record], tracks=[track]).held(record) == []


def test_a_matched_track_holds_itself():
    track = AlbumRef(
        source="beets-track", artist="Bok Bok", album="Ouais (River Moon Remix)", ref=""
    )
    assert LibraryIndex(albums=[], tracks=[track]).held(track) == ["Ouais (River Moon Remix)"]

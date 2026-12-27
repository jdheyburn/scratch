"""Which library record a candidate is, if any.

Matches are trustworthy and absences are not. Across 338 collection matches an
exact key with an agreeing artist was right essentially every time, while `not
found` was wrong nine times in ten: shops and taggers name the same record
differently and every difference reads as absence. So the verdicts are graded,
and the caller is expected to present `ABSENT` as a candidate to check rather
than as work to do.

Identity comes before any of that. A Bandcamp purchase whose id or page address
beets holds is owned, whatever the album is called now.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from musictrack.albumkey import agree, artists, key, loose
from musictrack.models import AlbumRef

OWNED = "owned"
POSSIBLE = "possible"
ABSENT = "absent"
# Bought and in the library, but beets holds fewer tracks than Bandcamp lists.
PARTIAL = "partial"


@dataclass(frozen=True)
class Match:
    """A verdict, and what produced it. A partial also says how many tracks
    beets holds of how many listed, and which listed titles it lacks."""

    verdict: str
    library: AlbumRef | None = None
    tier: str = ""
    held: int = 0
    listed: int = 0
    missing: tuple[str, ...] = ()


def address(url: str) -> str:
    """A Bandcamp page address in one spelling: https, lower-case host, no
    query, no trailing slash. Anything else is no address at all."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if not host.endswith("bandcamp.com") or not parts.path.strip("/"):
        return ""
    return f"https://{host}/{parts.path.strip('/')}"


def variants(artist: str, album: str) -> list[tuple[str, str]]:
    """The artist/title readings worth trying, most trusted first.

    Bandcamp's `band_name` is often the label rather than the artist, with the
    real artist sitting in the title: `Kontakt Records` selling `Blue Channel -
    Dubplate Vibing Part I`. Sometimes it merely repeats itself, as in `Paul
    St. Hilaire - Paul St. Hilaire - Tikiman Vol.1`. Reading the title both
    ways took the unmatched count from 17 to 10.

    A tail that is the artist's own name is a credit, not a title: `Levon
    Vincent` selling `Continental Techno Version One - Levon Vincent` is not
    selling his self-titled album.
    """
    readings = [(artist, album)]
    if " - " in album:
        head, tail = album.split(" - ", 1)
        if key(tail) and key(tail) == key(artist):
            return [*readings, (artist, head)]
        readings.append((head, tail))
        readings.append((artist, tail))
    return readings


class LibraryIndex:
    """The library, keyed four ways: albums and tracks, at both tiers."""

    def __init__(self, albums: Sequence[AlbumRef], tracks: Sequence[AlbumRef]) -> None:
        self._album_exact: dict[str, list[AlbumRef]] = defaultdict(list)
        self._album_loose: dict[str, list[AlbumRef]] = defaultdict(list)
        self._track_exact: dict[str, list[AlbumRef]] = defaultdict(list)
        self._track_loose: dict[str, list[AlbumRef]] = defaultdict(list)
        self._by_id: dict[str, AlbumRef] = {}
        self._by_address: dict[str, AlbumRef] = {}
        self._by_group: dict[str, list[str]] = defaultdict(list)
        for ref in tracks:
            if ref.group:
                self._by_group[ref.group].append(ref.album)
        for ref in (*albums, *tracks):
            if ref.ref:
                self._by_id.setdefault(ref.ref, ref)
            if address(ref.url):
                self._by_address.setdefault(address(ref.url), ref)
        for ref in albums:
            self._album_exact[key(ref.album)].append(ref)
            self._album_loose[loose(ref.album)].append(ref)
        for ref in tracks:
            self._track_exact[key(ref.album)].append(ref)
            self._track_loose[loose(ref.album)].append(ref)

    def held(self, found: AlbumRef) -> list[str]:
        """The track titles a library row holds: an album's tracks, by album
        id, or a track's own title. An album with no id holds nothing known."""
        if found.source == "beets-track":
            return [found.album]
        return list(self._by_group.get(found.group, [])) if found.group else []

    def look_up(self, candidate: AlbumRef) -> Match:
        """Identity first, then albums before tracks, exact before loose, for
        each reading in turn."""
        if candidate.source.startswith("bandcamp") and candidate.ref in self._by_id:
            return Match(OWNED, self._by_id[candidate.ref], "bandcamp-id")
        if address(candidate.url) in self._by_address:
            return Match(OWNED, self._by_address[address(candidate.url)], "bandcamp-url")
        tiers = (
            (self._album_exact, key, OWNED, "album-exact"),
            (self._album_loose, loose, POSSIBLE, "album-loose"),
            (self._track_exact, key, OWNED, "track-exact"),
            (self._track_loose, loose, POSSIBLE, "track-loose"),
        )
        for artist_text, album_text in variants(candidate.artist, candidate.album):
            wanted = artists(artist_text)
            for index, make_key, verdict, tier in tiers:
                album_key = make_key(album_text)
                if not album_key:
                    continue
                for found in index.get(album_key, ()):
                    if agree(wanted, artists(found.artist)):
                        return Match(verdict, found, tier)
        # The title is in the library but under a different artist. Worth
        # showing: it is how a mis-credited release surfaces. Skipped when the
        # title folds to nothing — a title with no ASCII equivalent and a
        # genuinely blank library title would otherwise collide on "".
        for index, make_key in ((self._album_exact, key), (self._album_loose, loose)):
            album_key = make_key(candidate.album)
            hits = index.get(album_key) if album_key else None
            if hits:
                return Match(POSSIBLE, hits[0], "title-only")
        return Match(ABSENT)

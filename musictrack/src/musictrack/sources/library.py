"""What beets holds, as two dumps.

Both dumps are needed. A single-track purchase imports as a singleton with an
empty album field, so `beet ls -a` cannot see it: of 27 Bandcamp track
purchases, 21 are in the library and none of them appears in the album dump.
Reporting those as missing would be the tool's most common lie.

Each row also carries the album's Bandcamp identity, when beets has one:
`bandcamp_id`, which (G)et stamps on every import, and the page address
beets' Bandcamp plugin stores as `mb_albumid` (`mb_trackid` for a track).
Both outlive a rename at the import prompt, where artist and title do not.
And each row carries its beets album id as `group` (`$id` on an album,
`$album_id` on a track, empty for a singleton), so a matched album's tracks
can be listed against a Bandcamp tracklist.

Two dumps rather than a query per candidate. Asking beets about each of the
1897 candidates one at a time would be 1897 SSH round trips for the same
answer.
"""

from __future__ import annotations

from collections.abc import Callable

from musiclib.remote import run_remote

from musictrack.errors import LibraryError
from musictrack.models import AlbumRef

Runner = Callable[[str], str]

# Not `|`. The library holds `Two Hands | One Engine` as an album artist and
# `Bok Bok x Modjo - Raining x 'Lady'` as a track, and a pipe delimiter splits
# those rows in the wrong place without ever raising anything.
DELIMITER = "@@"

# `%ifdef` because beets prints an unset flexible field as its own name.
BANDCAMP_ID = "%ifdef{bandcamp_id,$bandcamp_id}"
ALBUM_FORMAT = DELIMITER.join(("$albumartist", "$album", BANDCAMP_ID, "$mb_albumid", "$id"))
TRACK_FORMAT = DELIMITER.join(("$artist", "$title", BANDCAMP_ID, "$mb_trackid", "$album_id"))


def _lines(run: Runner, script: str) -> list[str]:
    try:
        output = run(script)
    except Exception as problem:
        raise LibraryError(f"could not read the beets library: {problem}") from problem
    return [line for line in output.splitlines() if line.strip()]


def _refs(run: Runner, script: str, source: str) -> list[AlbumRef]:
    found = []
    for line in _lines(run, script):
        parts = line.split(DELIMITER)
        if len(parts) != 5:
            continue
        artist, title, bandcamp_id, release, group = parts
        # A MusicBrainz release id is a UUID; only an address can match a shop.
        url = release if release.startswith(("http://", "https://")) else ""
        found.append(
            AlbumRef(
                source=source, artist=artist, album=title, ref=bandcamp_id, url=url, group=group
            )
        )
    return found


def album_refs(run: Runner = run_remote) -> list[AlbumRef]:
    """Every album beets holds."""
    return _refs(run, f"beet ls -a -f '{ALBUM_FORMAT}'", "beets")


def track_refs(run: Runner = run_remote) -> list[AlbumRef]:
    """Every track beets holds, carried as its own release.

    `album` holds the track title, because for a singleton that is the only
    name the record has.
    """
    return _refs(run, f"beet ls -f '{TRACK_FORMAT}'", "beets-track")

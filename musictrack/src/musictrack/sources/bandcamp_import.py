"""Handing Bandcamp downloads to beets, then checking which ones it took.

The import is supervised: one `ssh -t` session runs `beet import` per album
and the human answers each prompt. Before each import a marker records when it
started, so afterwards each album has a window: from its own start to the next
album's start. An album passes when beets added at least as many items as the
download holds inside that window. Matching on artist and album alone would
pass an album that was skipped at the prompt but already sat in the library.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from collections import defaultdict
from collections.abc import Callable, Sequence

from musiclib.remote import HOST, run_remote

from musictrack.sources.bandcamp_dee import MARKER, PENDING, SINGLETON

DELIMITER = "@@"
BEETS_FORMAT = f"$album_id{DELIMITER}$path"
# Local time on purpose: beets reads the dates in a query as local time.
NOW = "date +%Y-%m-%dT%H:%M:%S"
# `destination` ends every folder with the purchase's item id.
ITEM_ID = re.compile(r"\((\d+)\)$")


def beet_import(dest: str, singleton: bool = False) -> str:
    """`beet import`, stamping the album with its Bandcamp id when the folder
    carries one. The id outlives a rename at the prompt and Use-as-is, so the
    backlog knows the album is owned whatever beets ends up calling it."""
    found = ITEM_ID.search(dest)
    stamp = f"--set bandcamp_id={found.group(1)} " if found else ""
    flag = "-s " if singleton else ""
    return f"beet import {flag}{stamp}{shlex.quote(dest)}"


def singleton_step(dest: str) -> str:
    """Give the singleton beets took for this download its artist as album
    artist and its title as album, each only where beets left it empty, so
    Plex files it under the artist (not Various Artists) with a real album
    name (not "Unknown Album]"). It matches nothing when the track was
    skipped at the prompt."""
    found = ITEM_ID.search(dest)
    if not found:
        return ""
    # `field:value` is a substring query in beets; anchor the id so it can't
    # match a longer one.
    item = f"bandcamp_id::^{found.group(1)}$"
    fills = (("albumartist::^$", "albumartist=$artist"), ("album::^$", "album=$title"))
    return "; ".join(
        f"beet modify -y singleton:true {' '.join(shlex.quote(f) for f in (item, *fill))}"
        for fill in fills
    )


def import_step(dest: str) -> str:
    """Mark, then import one download: a folder holding `.singleton` is a
    track purchase, imported with `-s` and then given its album artist and
    album."""
    d = shlex.quote(dest)
    track = "; ".join(filter(None, (beet_import(dest, singleton=True), singleton_step(dest))))
    album = beet_import(dest)
    return f"{NOW} > {d}/{MARKER}; if [ -f {d}/{SINGLETON} ]; then {track}; else {album}; fi"


def import_command(dests: Sequence[str], directory: str = PENDING) -> list[str]:
    """One supervised session: mark, then `beet import`, for each album.

    No `--search-id`: a Bandcamp download has no release id to pin, so beets
    searches and the human picks. `;` so a skip or abort still runs the rest,
    and `trap : INT` so a ^C at one prompt does too: zsh, dee's login shell,
    otherwise dies with the beets it interrupted. Every marker is cleared
    first, so an album this session never reaches can't be judged by the one
    left from an earlier run.
    """
    markers = " ".join(f"{shlex.quote(dest)}/{MARKER}" for dest in dests)
    steps = "; ".join(import_step(dest) for dest in dests)
    return [
        "ssh",
        "-t",
        "-o",
        "RemoteCommand=none",
        HOST,
        f"trap : INT; cd {shlex.quote(directory)} && rm -f -- {markers}; {steps}",
    ]


def markers_script(dests: Sequence[str], directory: str = PENDING) -> str:
    """`dest@@started@@flac_count@@singleton` for each marked album, then
    `now@@<time>`. `singleton` is 1 for a track purchase's folder."""
    lines = [f"cd {shlex.quote(directory)} || exit 1"]
    for dest in dests:
        d = shlex.quote(dest)
        lines.append(
            f"if [ -f {d}/{MARKER} ]; then"
            f' n=$(find {d} -type f -name "*.flac" | wc -l | tr -d " ");'
            f" s=0; [ -f {d}/{SINGLETON} ] && s=1;"
            f' echo {d}"{DELIMITER}$(cat {d}/{MARKER}){DELIMITER}$n{DELIMITER}$s"; fi'
        )
    lines.append(f'echo "now{DELIMITER}$({NOW})"')
    return "\n".join(lines)


def read_markers(output: str) -> tuple[dict[str, tuple[str, int, bool]], str]:
    """Parse `markers_script`'s output, keeping the albums' import order."""
    marks: dict[str, tuple[str, int, bool]] = {}
    now = ""
    for line in filter(None, output.splitlines()):
        if line.startswith(f"now{DELIMITER}"):
            now = line.split(DELIMITER, 1)[1]
            continue
        dest, started, count, singleton = line.rsplit(DELIMITER, 3)
        marks[dest] = (started, int(count), singleton == "1")
    return marks, now


def added_query(start: str, end: str, item_id: str | None = None) -> str:
    """Every item beets added between two times, with its album and path:
    only the purchase's own items when given its id."""
    terms = [f"added:{start}..{end}"] + ([f"bandcamp_id::^{item_id}$"] if item_id else [])
    return f"beet ls -f {shlex.quote(BEETS_FORMAT)} {' '.join(map(shlex.quote, terms))}"


def judge(flac_count: int, beets_lines: Sequence[str]) -> str | None:
    """The folder of the album beets added for this download, or None.

    The album with the most new items wins; it passes only with at least as
    many items as the download had FLACs. A merge into an existing album
    counts only the items added in the window.
    """
    albums: dict[str, list[str]] = defaultdict(list)
    for line in beets_lines:
        if DELIMITER in line:
            album_id, path = line.split(DELIMITER, 1)
            albums[album_id].append(path)
    if not albums:
        return None
    paths = max(albums.values(), key=len)
    if len(paths) < max(flac_count, 1):
        return None
    # Multi-disc albums sit in CD1/, CD2/ under the album folder.
    return posixpath.commonpath([posixpath.dirname(path) for path in paths])


def verify(
    dests: Sequence[str],
    run: Callable[[str], str] = run_remote,
    directory: str = PENDING,
) -> dict[str, str | None]:
    """Each album's library folder if beets took it, else None."""
    marks, now = read_markers(run(markers_script(dests, directory)))
    ordered = [dest for dest in dests if dest in marks]
    result: dict[str, str | None] = dict.fromkeys(dests)
    for i, dest in enumerate(ordered):
        start, count, singleton = marks[dest]
        end = marks[ordered[i + 1]][0] if i + 1 < len(ordered) else now
        # Out of order means a marker this session didn't write. beets swaps a
        # reversed range, which would hand this album another one's items.
        if start >= end:
            continue
        # A singleton import is always stamped with its id, so any other
        # singleton added in the window can't pass a skipped track. Albums
        # aren't scoped: not every album's items carry the id.
        found = ITEM_ID.search(dest) if singleton else None
        item_id = found.group(1) if found else None
        result[dest] = judge(count, run(added_query(start, end, item_id)).splitlines())
    return result

"""The backlog: purchases judged by their tracklists, then walked.

A name match only says two records are called the same, so every backlog row
is judged again by what the release contains (see `tracklist`). Absent rows
are walked first, then partial ones, both offering (G)et into one queue. A
partial can also be kept as it is, which holds until Bandcamp's tracklist
changes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

from musictrack.commands.reconcile_get import GetDeps, run_backlog
from musictrack.commands.reconcile_views import (
    BACKLOG_TITLE,
    PARTIAL_TITLE,
    Dismissed,
    Row,
    backlog_table,
)
from musictrack.console import console
from musictrack.match import ABSENT, OWNED, PARTIAL, POSSIBLE, LibraryIndex
from musictrack.models import AlbumRef
from musictrack.store import Keeps
from musictrack.tracklist import judge, listed_titles

Keeper = Callable[[AlbumRef], None]
# title, rows, show_library, queue, keep
WalkRows = Callable[[str, list[Row], bool, list[AlbumRef], Keeper | None], None]


@dataclass
class Backlog:
    """Every purchase, in the bucket its tracklist put it in."""

    owned: list[Row] = field(default_factory=list)
    possible: list[Row] = field(default_factory=list)
    partial: list[Row] = field(default_factory=list)
    absent: list[Row] = field(default_factory=list)
    kept: int = 0


def is_track_purchase(candidate: AlbumRef) -> bool:
    """Bought as a single track: its page sits under `/track/`, on bandcamp.com
    or an artist's own domain."""
    return "/track/" in urlsplit(candidate.url).path


def judge_backlog(
    rows: Sequence[Row],
    listed: Mapping[str, list[str]],
    index: LibraryIndex,
    kept: Mapping[tuple[str, str], int],
) -> Backlog:
    """Judge each row by its tracklist. A partial kept at the count Bandcamp
    still lists is counted, not shown."""
    backlog = Backlog()
    buckets = {OWNED: backlog.owned, PARTIAL: backlog.partial, ABSENT: backlog.absent}
    for candidate, match in rows:
        held = index.held(match.library) if match.library is not None else []
        found = judge(match, listed.get(candidate.ref, []), held)
        # A loose key drops the bracketed version, which is all that tells a
        # track's remixes and edits apart.
        if found.verdict == POSSIBLE and is_track_purchase(candidate):
            found = replace(found, verdict=ABSENT)
        if found.verdict == PARTIAL and kept.get((candidate.source, candidate.ref)) == found.listed:
            backlog.kept += 1
            continue
        buckets.get(found.verdict, backlog.possible).append((candidate, found))
    return backlog


def summary_line(backlog: Backlog) -> str:
    return (
        f"{len(backlog.owned)} owned, {len(backlog.partial)} partial, "
        f"{backlog.kept} kept as they are, {len(backlog.possible)} worth a look"
    )


def backlog_report(
    rows: Sequence[Row],
    tracks: Sequence[AlbumRef],
    index: LibraryIndex,
    keeps: Keeps,
    dismissed: Dismissed | None,
    walk_rows: WalkRows,
) -> None:
    """With `dismissed`, the static audit table of absent rows; otherwise the
    walk, then whatever it queued."""
    backlog = judge_backlog(rows, listed_titles(tracks), index, keeps.counts())
    if dismissed is not None:
        console.print(backlog_table(backlog.absent, dismissed))
    else:
        counts = {candidate.ref: match.listed for candidate, match in backlog.partial}

        def keep(candidate: AlbumRef) -> None:
            keeps.add(candidate.source, candidate.ref, counts[candidate.ref])

        def walk_both(queue: list[AlbumRef]) -> None:
            walk_rows(BACKLOG_TITLE, backlog.absent, True, queue, None)
            walk_rows(PARTIAL_TITLE, backlog.partial, True, queue, keep)

        run_backlog(GetDeps.live(), walk_both, frozenset(counts))
    console.print("[dim]absent: not found by Bandcamp id, page address, title or tracklist[/]")
    console.print(f"[dim]{summary_line(backlog)}[/]")

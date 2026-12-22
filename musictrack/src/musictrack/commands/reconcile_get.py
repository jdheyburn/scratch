"""Getting the purchases the backlog walk queued with (G)et.

After the walk: resolve each to a FLAC link here, download and unzip on dee,
hand the batch to a supervised `beet import`, keep only what beets verifiably
took, delete those downloads, and ask Plex to rescan their folders. One
album's failure never stops the rest. Downloads beets didn't take stay in
`pending/bandcamp` and are offered again before the next walk.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import typer
from musiclib.errors import RemoteError
from musiclib.remote import run_remote
from rich.markup import escape

from musictrack.config import load_bandcamp_cookie
from musictrack.console import console
from musictrack.errors import DownloadError, MissingToken, SourceError
from musictrack.gather import forget_library
from musictrack.models import AlbumRef
from musictrack.sources.bandcamp import BandcampClient
from musictrack.sources.bandcamp_dee import delete_script, download, pending
from musictrack.sources.bandcamp_download import Download, fetch_page, resolve
from musictrack.sources.bandcamp_import import import_command, verify
from musictrack.sources.bandcamp_models import Purchase
from musictrack.sources.dee import run_interactive
from musictrack.sources.plex_rescan import rescan

PIPELINE_ERRORS = (SourceError, RemoteError, MissingToken)


# ssh's own failure: the session never ran, so no import happened.
SSH_FAILED = 255


@dataclass
class GetDeps:
    """Every step that leaves this process, so tests can stand each one in."""

    purchases: Callable[[], list[Purchase]]
    fetch_page: Callable[[str], str]
    download: Callable[[Download], str]
    pending: Callable[[], list[tuple[str, int]]]
    run_import: Callable[[Sequence[str]], int]
    verify: Callable[[Sequence[str]], dict[str, str | None]]
    delete: Callable[[Sequence[str]], None]
    rescan: Callable[[Sequence[str]], list[str]]
    confirm: Callable[[str], bool]
    forget_library: Callable[[], None]

    @classmethod
    def live(cls) -> GetDeps:
        """The real thing. The cookie is read on first use: a run that queues
        nothing never touches it."""
        jar: list[str] = []

        def cookie() -> str:
            if not jar:
                jar.append(load_bandcamp_cookie())
            return jar[0]

        def delete(dests: Sequence[str]) -> None:
            run_remote(delete_script(dests))

        return cls(
            purchases=lambda: BandcampClient(cookie()).purchases(),
            fetch_page=lambda url: fetch_page(url, cookie()),
            download=download,
            pending=pending,
            run_import=lambda dests: run_interactive(import_command(dests)),
            verify=verify,
            delete=delete,
            rescan=rescan,
            confirm=lambda prompt: typer.confirm(prompt, default=False),
            forget_library=forget_library,
        )


@dataclass
class GetSummary:
    imported: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    rescanned: list[str] = field(default_factory=list)


def get_albums(
    queued: Sequence[AlbumRef], deps: GetDeps, replacing: frozenset[str] = frozenset()
) -> GetSummary | None:
    """Download, import and tidy up everything the walk queued, on one yes.
    `replacing` names the queued partials: each zip is the whole current
    release, so beets' Remove old replaces the album, where Merge would keep
    two of every track."""
    if not queued:
        return None
    console.print(f"[bold]{len(queued)} album(s) queued[/]")
    for row in queued:
        note = " (replaces a partial album: choose R at beets' duplicate prompt)"
        note = note if row.ref in replacing else ""
        console.print(f"  {escape(row.artist)} - {escape(row.album)}{note}")
    if not deps.confirm(f"Download and import {len(queued)} album(s)?"):
        return None
    summary = GetSummary()
    purchases = deps.purchases()
    dests = []
    # One album at a time: download links are signed and may expire, so each
    # is read just before its download rather than all up front.
    for row in queued:
        downloads, dropped = resolve([row], purchases, deps.fetch_page)
        for gone in dropped:
            console.print(f"[yellow]{gone.artist} - {gone.album}: {gone.reason}[/]")
            summary.failed.append((f"{gone.artist} - {gone.album}", gone.reason))
        for item in downloads:
            label = f"{item.artist} - {item.album}"
            console.print(f"[bold]{label}[/] [dim]{item.size_mb}[/]")
            try:
                dests.append(deps.download(item))
            except DownloadError as problem:
                console.print(f"[red]{label}: {problem}[/]")
                summary.failed.append((label, str(problem)))
    return finish(dests, deps, summary) if dests else summary


def finish(dests: Sequence[str], deps: GetDeps, summary: GetSummary) -> GetSummary:
    """Import, keep what beets took, delete those downloads, rescan Plex."""
    if deps.run_import(dests) == SSH_FAILED:
        console.print("[red]could not start the import session on dee[/]")
        summary.skipped += list(dests)
        return summary
    # The session ran, so beets may have changed even where verify fails it.
    deps.forget_library()
    folders = deps.verify(dests)
    passed = [dest for dest in dests if folders.get(dest)]
    summary.skipped += [dest for dest in dests if not folders.get(dest)]
    if not passed:
        return summary
    summary.imported += passed
    try:
        deps.delete(passed)
    except PIPELINE_ERRORS as problem:
        console.print(f"[red]imported, but the downloads were not deleted: {problem}[/]")
    try:
        summary.rescanned += deps.rescan([folders[dest] or "" for dest in passed])
    except PIPELINE_ERRORS as problem:
        console.print(f"[red]Plex rescan failed: {problem}[/]")
    return summary


def offer_leftovers(deps: GetDeps) -> GetSummary | None:
    """Downloads still waiting from an earlier run get imported first, on a yes."""
    waiting = deps.pending()
    if not waiting:
        return None
    prompt = f"{len(waiting)} downloaded album(s) waiting to import. Import now?"
    if not deps.confirm(prompt):
        return None
    return finish([name for name, _ in waiting], deps, GetSummary())


def print_summary(summary: GetSummary) -> None:
    for dest in summary.imported:
        console.print(f"[green]imported[/] {dest}")
    if summary.imported:
        console.print(f"[dim]Plex rescanned {len(summary.rescanned)} of {len(summary.imported)}[/]")
    for dest in summary.skipped:
        console.print(f"[yellow]not imported, left in pending/bandcamp[/] {dest}")
    for label, reason in summary.failed:
        console.print(f"[red]failed[/] {label}: {reason}")


def _guarded(step: Callable[[], GetSummary | None]) -> None:
    """Run one stage; a failure reaching dee or Bandcamp is a message, not a crash."""
    try:
        summary = step()
    except PIPELINE_ERRORS as problem:
        console.print(f"[red]{problem}[/]")
        return
    if summary is not None:
        print_summary(summary)


def run_backlog(
    deps: GetDeps,
    walk_backlog: Callable[[list[AlbumRef]], None],
    replacing: frozenset[str] = frozenset(),
) -> None:
    """Leftovers first, then the walk, then whatever it queued."""
    _guarded(lambda: offer_leftovers(deps))
    queued: list[AlbumRef] = []
    walk_backlog(queued)
    if queued:
        _guarded(lambda: get_albums(queued, deps, replacing))

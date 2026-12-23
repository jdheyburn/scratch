"""Getting missing Bandcamp purchases: `G` in the backlog walk, then download,
supervised import, verification, cleanup and a Plex rescan. Every network and
ssh step is a fake that records what it was asked."""

import html
import json
from dataclasses import dataclass, field

import pytest
from musiclib.errors import RemoteError

import musictrack.commands.reconcile_walk as reconcile_walk_module
from musictrack.commands.reconcile_get import (
    GetDeps,
    GetSummary,
    finish,
    get_albums,
    offer_leftovers,
    run_backlog,
)
from musictrack.commands.reconcile_walk import walk
from musictrack.errors import DownloadError, PlexError
from musictrack.match import LibraryIndex
from musictrack.models import AlbumRef
from musictrack.sources.bandcamp_models import Purchase
from musictrack.store import Dismissals

LIB = "/mnt/nfs/Backup/media/music"


def row(ref):
    return AlbumRef("bandcamp-collection", f"Artist {ref}", f"Album {ref}", ref)


def rows(*refs):
    index = LibraryIndex(albums=[], tracks=[])
    return [(row(ref), index.look_up(row(ref))) for ref in refs]


FLAC = {"url": "https://x/download/album?sig=SIG", "size_mb": "1MB"}
BLOB = {"digital_items": [{"downloads": {"flac": FLAC}}]}
PAGE = f'<div data-blob="{html.escape(json.dumps(BLOB))}"></div>'
STAT = 'Downloads.statResult ( {"result":"ok","download_url":"https://x/zip"} )'


def bandcamp(url):
    """The download page, or statdownload's reply when that's what's asked."""
    return STAT if "/statdownload/" in url else PAGE


@dataclass
class Fakes:
    """Every dependency, recording its calls."""

    confirm_answer: bool = True
    waiting: list = field(default_factory=list)
    verified: dict = field(default_factory=dict)
    failing_downloads: set = field(default_factory=set)
    rescan_error: Exception | None = None
    calls: dict = field(default_factory=dict)

    def record(self, name, value):
        self.calls.setdefault(name, []).append(value)

    def deps(self, refs=("1", "2", "3")):
        def download(item):
            self.record("download", item.ref)
            if item.ref in self.failing_downloads:
                raise DownloadError("not a zip")
            return f"dest {item.ref}"

        def rescan(folders):
            self.record("rescan", list(folders))
            if self.rescan_error:
                raise self.rescan_error
            return list(folders)

        def confirm(prompt):
            self.record("confirm", prompt)
            return self.confirm_answer

        return GetDeps(
            purchases=lambda: [
                Purchase(r, track=False, downloadable=True, download_page=f"page {r}") for r in refs
            ],
            fetch_page=bandcamp,
            download=download,
            pending=lambda: list(self.waiting),
            run_import=lambda dests: self.record("import", list(dests)) or 0,
            verify=lambda dests: {d: self.verified.get(d) for d in dests},
            delete=lambda dests: self.record("delete", list(dests)),
            rescan=rescan,
            confirm=confirm,
            forget_library=lambda: self.record("forget", True),
        )


def answers(monkeypatch, *letters):
    """Feed the walk's prompts, and keep each prompt it showed."""
    replies = iter(letters)
    prompts = []

    def ask(prompt, *args, **kwargs):
        prompts.append(prompt)
        return next(replies)

    monkeypatch.setattr(reconcile_walk_module.Prompt, "ask", ask)
    return prompts


def test_g_queues_and_prints_queued(monkeypatch, capsys, tmp_path):
    answers(monkeypatch, "g", "s")
    queue = []
    walk(Dismissals(tmp_path / "d.sqlite"), {}, "missing", rows("1", "2"), False, queue=queue)
    assert queue == [row("1")]
    assert "queued" in capsys.readouterr().out


def test_walk_without_queue_rejects_g(monkeypatch, tmp_path):
    prompts = answers(monkeypatch, "g", "s")
    walk(Dismissals(tmp_path / "d.sqlite"), {}, "missing", rows("1"), show_library=False)
    assert len(prompts) == 2
    assert "Get" not in prompts[0].replace("[bold cyan]", "").replace("[/bold cyan]", "")


def test_declining_downloads_nothing():
    fakes = Fakes(confirm_answer=False)
    assert get_albums([row("1")], fakes.deps()) is None
    assert "download" not in fakes.calls


def test_one_failed_download_does_not_stop_the_rest():
    fakes = Fakes(failing_downloads={"2"})
    summary = get_albums([row("1"), row("2"), row("3")], fakes.deps())
    assert fakes.calls["download"] == ["1", "2", "3"]
    assert fakes.calls["import"] == [["dest 1", "dest 3"]]
    assert summary is not None
    assert summary.failed == [("Artist 2 - Album 2", "not a zip")]


def test_unresolvable_rows_are_reported_as_failed():
    fakes = Fakes()
    summary = get_albums([row("9")], fakes.deps())
    assert summary is not None
    assert summary.failed == [("Artist 9 - Album 9", "not in the live collection")]
    assert "import" not in fakes.calls


def test_only_verified_dests_are_deleted_and_rescanned():
    fakes = Fakes(verified={"d1": f"{LIB}/A/B"})
    summary = finish(["d1", "d2"], fakes.deps(), GetSummary())
    assert fakes.calls["delete"] == [["d1"]]
    assert fakes.calls["rescan"] == [[f"{LIB}/A/B"]]
    assert (summary.imported, summary.skipped) == (["d1"], ["d2"])
    assert summary.rescanned == [f"{LIB}/A/B"]


def test_an_import_makes_the_next_run_read_beets_again():
    """Otherwise the next walk offers what was just imported."""
    fakes = Fakes(verified={"d1": f"{LIB}/A/B"})
    finish(["d1"], fakes.deps(), GetSummary())
    assert fakes.calls["forget"] == [True]


def test_nothing_verified_deletes_and_rescans_nothing():
    fakes = Fakes()
    summary = finish(["d1"], fakes.deps(), GetSummary())
    assert "delete" not in fakes.calls and "rescan" not in fakes.calls
    # A partial import (11 of 12 tracks) still changed beets.
    assert fakes.calls["forget"] == [True]
    assert summary.skipped == ["d1"]


@pytest.mark.parametrize("error", [RemoteError("ssh failed"), PlexError("ssh failed")])
def test_rescan_failure_is_reported_not_fatal(error, capsys):
    fakes = Fakes(verified={"d1": f"{LIB}/A/B"}, rescan_error=error)
    summary = finish(["d1"], fakes.deps(), GetSummary())
    assert summary.imported == ["d1"]
    assert summary.rescanned == []
    assert "ssh failed" in capsys.readouterr().out


def test_leftovers_offered_before_walk():
    fakes = Fakes(waiting=[("left (1)", 3)], verified={"left (1)": f"{LIB}/L/O"})
    order = []
    deps = fakes.deps()
    pending = deps.pending
    deps.pending = lambda: order.append("pending") or pending()
    run_backlog(deps, lambda queue: order.append("walk"))
    assert order == ["pending", "walk"]
    assert fakes.calls["import"] == [["left (1)"]]


def test_no_leftovers_asks_nothing():
    fakes = Fakes()
    assert offer_leftovers(fakes.deps()) is None
    assert "confirm" not in fakes.calls


def test_run_backlog_gets_what_the_walk_queued():
    fakes = Fakes(verified={"dest 1": f"{LIB}/A/B"})
    run_backlog(fakes.deps(), lambda queue: queue.append(row("1")))
    assert fakes.calls["import"] == [["dest 1"]]
    assert fakes.calls["delete"] == [["dest 1"]]


def test_run_backlog_survives_an_unreachable_dee(capsys):
    fakes = Fakes()
    deps = fakes.deps()

    def unreachable():
        raise RemoteError("ssh: connect to host dee: timed out")

    deps.pending = unreachable
    walked = []
    run_backlog(deps, lambda queue: walked.append(True))
    assert walked == [True]
    assert "timed out" in capsys.readouterr().out


def test_ssh_failure_skips_verify():
    """ssh exiting 255 means no import ran, so every marker is stale."""
    fakes = Fakes(verified={"d1": f"{LIB}/A/B"})
    deps = fakes.deps()
    deps.run_import = lambda dests: 255
    summary = finish(["d1"], deps, GetSummary())
    assert summary.skipped == ["d1"] and summary.imported == []
    assert "delete" not in fakes.calls
    assert "forget" not in fakes.calls


def test_each_link_is_fetched_just_before_its_download():
    """Download links are signed and may expire; the spec fetches each one
    just before its download, not all up front."""
    order = []
    fakes = Fakes()
    deps = fakes.deps()
    deps.fetch_page = lambda url: order.append(f"fetch {url.split('?')[0]}") or bandcamp(url)
    download = deps.download
    deps.download = lambda item: order.append(f"download {item.ref}") or download(item)
    get_albums([row("1"), row("2")], deps)
    stat = "fetch https://x/statdownload/album"
    assert order == [
        "fetch page 1",
        stat,
        "download 1",
        "fetch page 2",
        stat,
        "download 2",
    ]


def test_a_queued_partial_is_told_to_replace_the_old_album(capsys):
    """The download is the whole current release, so beets' Remove old is the
    answer; Merge would keep two copies of every track already held."""
    fakes = Fakes(confirm_answer=False)
    get_albums([row("1"), row("2")], fakes.deps(), replacing=frozenset({"2"}))
    lines = capsys.readouterr().out.splitlines()
    [partial] = [line for line in lines if "Artist 2" in line]
    [absent] = [line for line in lines if "Artist 1" in line]
    assert "choose R" in partial
    assert "choose R" not in absent


def test_a_queued_title_with_brackets_prints_literally(capsys):
    """Rich reads lowercase bracket text as a style tag and swallows it."""
    fakes = Fakes(confirm_answer=False)
    queued = AlbumRef(
        source="bandcamp-collection",
        artist="Biosphere",
        album="Cirque [reissue with bonus album]",
        ref="1",
    )
    get_albums([queued], fakes.deps())
    assert "Cirque [reissue with bonus album]" in capsys.readouterr().out


def test_the_confirm_counts_purchases(capsys):
    """A queue can hold tracks as well as albums."""
    fakes = Fakes(confirm_answer=False)
    get_albums([row("1"), row("2")], fakes.deps())
    assert "2 purchase(s) queued" in capsys.readouterr().out
    assert fakes.calls["confirm"] == ["Download and import 2 purchase(s)?"]


def test_leftovers_are_counted_as_downloads():
    fakes = Fakes(confirm_answer=False, waiting=[("left (1)", 1)])
    offer_leftovers(fakes.deps())
    assert fakes.calls["confirm"] == ["1 download(s) waiting to import. Import now?"]

"""Turning queued backlog rows into FLAC download links. The download page is
a fixture; nothing here reaches the internet."""

from pathlib import Path

import pytest

from musictrack.errors import BandcampError
from musictrack.models import AlbumRef
from musictrack.sources import bandcamp_download
from musictrack.sources.bandcamp_download import (
    Download,
    Dropped,
    fetch_page,
    flac_link,
    ready_url,
    resolve,
    stat_url,
)
from musictrack.sources.bandcamp_models import Purchase

PAGE = (Path(__file__).parent / "fixtures" / "bandcamp_download_page.html").read_text()
FLAC = "https://popplers5.bandcamp.com/download/album?enc=flac&id=1&sig=SIG"
READY = "https://p4.bcbits.com/download/album/abc/flac/1"
# Bandcamp's reply to statdownload, captured live 2026-12-21, URLs replaced.
STAT_OK = (
    "if ( window.Downloads ) { Downloads.statResult ( "
    '{"result":"ok","url":"popplers5.bandcamp.com/statdownload/album?id=1","host":"x",'
    f'"download_url":"{READY}"}} ) }};'
)
STAT_BUSY = 'if ( window.Downloads ) { Downloads.statResult ( {"result":"err","retry_url":"x"} ) };'


def fetching(pages):
    """A fetch that answers every statdownload with `STAT_OK` unless told
    otherwise, and records what it was asked for."""
    fetched = []

    def fetch(url):
        fetched.append(url)
        if "/statdownload/" in url:
            return pages.get("stat", STAT_OK)
        return pages[url]

    return fetch, fetched


def queued(ref):
    return AlbumRef("bandcamp-collection", f"Artist {ref}", f"Album {ref}", ref)


def page_link(ref):
    return f"https://bandcamp.com/download?payment_id={ref}&sig=SIG"


def test_flac_link_reads_url_and_size():
    """The blob is HTML-escaped, so `&amp;` in the URL must come back as `&`."""
    assert flac_link(PAGE) == (FLAC, "472.1MB")


@pytest.mark.parametrize(
    "page",
    [
        "<html>no blob here</html>",
        '<div data-blob="{&quot;cfg&quot;: {}}"></div>',
        '<div data-blob="{&quot;digital_items&quot;: [{&quot;downloads&quot;: {}}]}"></div>',
    ],
)
def test_flac_link_none(page):
    assert flac_link(page) is None


def test_stat_url_asks_whether_the_zip_is_ready():
    assert stat_url(FLAC, "7") == (
        "https://popplers5.bandcamp.com/statdownload/album?enc=flac&id=1&sig=SIG&.rand=7&.vrs=1"
    )


@pytest.mark.parametrize(
    ("body", "url"),
    [
        (STAT_OK, READY),
        (STAT_BUSY, None),
        ("<html>sign in</html>", None),
        ("Downloads.statResult ( {not json} )", None),
    ],
)
def test_ready_url(body, url):
    assert ready_url(body) == url


def test_resolve_uses_the_ready_url():
    """A link bought through a bundle redirects to a web page until
    statdownload is asked; its `download_url` serves the zip."""
    fetch, fetched = fetching({page_link("1"): PAGE})
    purchases = [Purchase("1", track=False, downloadable=True, download_page=page_link("1"))]
    downloads, dropped = resolve([queued("1")], purchases, fetch)
    assert downloads == [Download("1", "Artist 1", "Album 1", "472.1MB", READY)]
    assert dropped == []
    assert fetched[0] == page_link("1")
    assert fetched[1].startswith(FLAC.replace("/download/", "/statdownload/"))


def test_resolve_drops_a_zip_bandcamp_has_not_prepared():
    fetch, _ = fetching({page_link("1"): PAGE, "stat": STAT_BUSY})
    purchases = [Purchase("1", track=False, downloadable=True, download_page=page_link("1"))]
    downloads, dropped = resolve([queued("1")], purchases, fetch)
    assert downloads == []
    assert [d.reason for d in dropped] == ["Bandcamp hasn't prepared the FLAC zip yet, try later"]


def test_resolve_drops_with_reasons():
    rows = [queued(r) for r in ("1", "2", "3", "4", "5", "6")]
    purchases = [
        Purchase("2", track=True, downloadable=True, download_page=page_link("2")),
        Purchase("3", track=False, downloadable=False, download_page=page_link("3")),
        Purchase("4", track=False, downloadable=True, download_page=None),
        Purchase("5", track=False, downloadable=True, download_page=page_link("5")),
        Purchase("6", track=False, downloadable=True, download_page=page_link("6")),
    ]
    fetch, fetched = fetching(
        {page_link("2"): PAGE, page_link("5"): "<html>no blob here</html>", page_link("6"): PAGE}
    )
    downloads, dropped = resolve(rows, purchases, fetch)
    assert downloads == [
        Download("2", "Artist 2", "Album 2", "472.1MB", READY, track=True),
        Download("6", "Artist 6", "Album 6", "472.1MB", READY),
    ]
    assert [(d.ref, d.reason) for d in dropped] == [
        ("1", "not in the live collection"),
        ("3", "no digital download (preorder or merch only)"),
        ("4", "no download page"),
        ("5", "no FLAC on the download page"),
    ]
    assert [url for url in fetched if "/statdownload/" not in url] == [
        page_link("2"),
        page_link("5"),
        page_link("6"),
    ]


def test_resolve_page_failure_drops_only_that_row():
    rows = [queued("1"), queued("2")]
    purchases = [
        Purchase("1", track=False, downloadable=True, download_page=page_link("1")),
        Purchase("2", track=False, downloadable=True, download_page=page_link("2")),
    ]

    def fetch(url):
        if url == page_link("1"):
            raise BandcampError("Bandcamp returned 500 for GET …")
        return STAT_OK if "/statdownload/" in url else PAGE

    downloads, dropped = resolve(rows, purchases, fetch)
    assert dropped == [
        Dropped("1", "Artist 1", "Album 1", "download page failed: Bandcamp returned 500 for GET …")
    ]
    assert [d.ref for d in downloads] == ["2"]


def test_download_repr_hides_url():
    assert "sig" not in repr(Download("6", "A", "B", "1MB", FLAC))


def test_a_track_download_says_it_is_a_track():
    track = Download("1", "A", "T", "1MB", FLAC, track=True)
    assert track.track is True
    assert "track=True" in repr(track)
    assert "sig" not in repr(track)


class Response:
    status_code = 200
    text = "page"


def recording_get(monkeypatch):
    calls = []

    def get(url, headers, timeout):
        calls.append((url, timeout))
        return Response()

    monkeypatch.setattr(bandcamp_download.requests, "get", get)
    return calls


def test_the_zip_check_waits_while_bandcamp_builds_the_zip(monkeypatch):
    """The first statdownload for an album can take longer than 30s to answer,
    seen twice live as a ReadTimeout; asked again later it took 0.5s."""
    calls = recording_get(monkeypatch)
    fetch_page(stat_url("https://popplers5.bandcamp.com/download/album?enc=flac&id=1", "1"), "c")
    [(_, timeout)] = calls
    assert timeout == bandcamp_download.STAT_TIMEOUT
    assert bandcamp_download.STAT_TIMEOUT >= 180


def test_a_download_page_keeps_the_short_timeout(monkeypatch):
    calls = recording_get(monkeypatch)
    fetch_page("https://bandcamp.com/download?from=collection&payment_id=1&sig=SIG", "c")
    assert calls == [("https://bandcamp.com/download?from=collection&payment_id=1&sig=SIG", 30)]

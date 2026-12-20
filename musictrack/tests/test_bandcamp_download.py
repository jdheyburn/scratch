"""Turning queued backlog rows into FLAC download links. The download page is
a fixture; nothing here reaches the internet."""

from pathlib import Path

import pytest

from musictrack.errors import BandcampError
from musictrack.models import AlbumRef
from musictrack.sources.bandcamp_download import Download, Dropped, flac_link, resolve
from musictrack.sources.bandcamp_models import Purchase

PAGE = (Path(__file__).parent / "fixtures" / "bandcamp_download_page.html").read_text()
FLAC = "https://popplers5.bandcamp.com/download/album?enc=flac&id=1&sig=SIG"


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


def test_resolve_drops_with_reasons():
    rows = [queued(r) for r in ("1", "2", "3", "4", "5", "6")]
    purchases = [
        Purchase("2", track=True, downloadable=True, download_page=page_link("2")),
        Purchase("3", track=False, downloadable=False, download_page=page_link("3")),
        Purchase("4", track=False, downloadable=True, download_page=None),
        Purchase("5", track=False, downloadable=True, download_page=page_link("5")),
        Purchase("6", track=False, downloadable=True, download_page=page_link("6")),
    ]
    pages = {page_link("5"): "<html>no blob here</html>", page_link("6"): PAGE}
    fetched = []

    def fetch(url):
        fetched.append(url)
        return pages[url]

    downloads, dropped = resolve(rows, purchases, fetch)
    assert downloads == [Download("6", "Artist 6", "Album 6", "472.1MB", FLAC)]
    assert [(d.ref, d.reason) for d in dropped] == [
        ("1", "not in the live collection"),
        ("2", "track purchase, fetch by hand"),
        ("3", "no digital download (preorder or merch only)"),
        ("4", "no download page"),
        ("5", "no FLAC on the download page"),
    ]
    assert fetched == [page_link("5"), page_link("6")]


def test_resolve_page_failure_drops_only_that_row():
    rows = [queued("1"), queued("2")]
    purchases = [
        Purchase("1", track=False, downloadable=True, download_page=page_link("1")),
        Purchase("2", track=False, downloadable=True, download_page=page_link("2")),
    ]

    def fetch(url):
        if url == page_link("1"):
            raise BandcampError("Bandcamp returned 500 for GET …")
        return PAGE

    downloads, dropped = resolve(rows, purchases, fetch)
    assert dropped == [
        Dropped("1", "Artist 1", "Album 1", "download page failed: Bandcamp returned 500 for GET …")
    ]
    assert [d.ref for d in downloads] == ["2"]


def test_download_repr_hides_url():
    assert "sig" not in repr(Download("6", "A", "B", "1MB", FLAC))

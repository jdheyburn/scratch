"""From a queued backlog row to a FLAC link dee can fetch.

Each purchase's download page is HTML with the downloads in a `data-blob`
attribute: HTML-escaped JSON listing every format with a signed URL. That URL
is not always the zip: one bought through a bundle redirects to a web page.
Bandcamp's own page first asks `statdownload`, whose `download_url` serves the
zip with no cookie, so resolving does the same and only that URL ever leaves
this machine.
"""

from __future__ import annotations

import html
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import requests

from musictrack.errors import BandcampError
from musictrack.models import AlbumRef
from musictrack.sources.bandcamp import USER_AGENT
from musictrack.sources.bandcamp_models import Purchase

BLOB = re.compile(r'data-blob="([^"]*)"')
STAT_RESULT = re.compile(r"statResult \( (\{.*\}) \)", re.DOTALL)
NOT_READY = "Bandcamp hasn't prepared the FLAC zip yet, try later"
PAGE_TIMEOUT = 30
# statdownload can hold its answer while Bandcamp builds the zip: twice live it
# outlasted 30s on the first ask and took 0.5s when asked again later.
STAT_TIMEOUT = 180


@dataclass(frozen=True)
class Download:
    """One purchase to fetch: an album's zip, or a track's bare FLAC when
    `track`. `url` is signed, so it stays out of repr."""

    ref: str
    artist: str
    album: str
    size_mb: str
    url: str = field(repr=False)
    track: bool = False


@dataclass(frozen=True)
class Dropped:
    """One queued album that can't be fetched, and why."""

    ref: str
    artist: str
    album: str
    reason: str


def flac_link(page_html: str) -> tuple[str, str] | None:
    """The FLAC download's URL and size, or None when the page offers none."""
    found = BLOB.search(page_html)
    if not found:
        return None
    try:
        blob = json.loads(html.unescape(found.group(1)))
    except ValueError:
        return None
    items = blob.get("digital_items") if isinstance(blob, dict) else None
    if not items:
        return None
    flac = (items[0].get("downloads") or {}).get("flac") or {}
    if not flac.get("url"):
        return None
    return flac["url"], flac.get("size_mb") or ""


def stat_url(url: str, rand: str | None = None) -> str:
    """The question Bandcamp's download page asks before fetching: is it ready?"""
    rand = rand if rand is not None else str(int(time.time() * 1000))
    return f"{url.replace('/download/', '/statdownload/', 1)}&.rand={rand}&.vrs=1"


def ready_url(body: str) -> str | None:
    """The zip's URL from statdownload's JSONP reply, or None when it isn't ready."""
    found = STAT_RESULT.search(body)
    if not found:
        return None
    try:
        result = json.loads(found.group(1))
    except ValueError:
        return None
    if not isinstance(result, dict) or result.get("result") != "ok":
        return None
    return result.get("download_url") or None


def _reason(purchase: Purchase | None) -> str | None:
    """Why a row can't be fetched without reading its page, if it can't."""
    if purchase is None:
        return "not in the live collection"
    if not purchase.downloadable:
        return "no digital download (preorder or merch only)"
    if not purchase.download_page:
        return "no download page"
    return None


def resolve(
    queued: Sequence[AlbumRef],
    purchases: Sequence[Purchase],
    fetch_page: Callable[[str], str],
) -> tuple[list[Download], list[Dropped]]:
    """Split the queue into what can be fetched and what can't, in queue order."""
    by_id = {purchase.item_id: purchase for purchase in purchases}
    downloads: list[Download] = []
    dropped: list[Dropped] = []
    for row in queued:
        purchase = by_id.get(row.ref)
        reason = _reason(purchase)
        if reason is None:
            assert purchase is not None and purchase.download_page
            ready = None
            try:
                link = flac_link(fetch_page(purchase.download_page))
                if link is not None:
                    ready = ready_url(fetch_page(stat_url(link[0])))
            except BandcampError as problem:
                link, reason = None, f"download page failed: {problem}"
            if link is not None and ready is not None:
                downloads.append(
                    Download(row.ref, row.artist, row.album, link[1], ready, purchase.track)
                )
                continue
            reason = reason or (NOT_READY if link else "no FLAC on the download page")
        dropped.append(Dropped(row.ref, row.artist, row.album, reason))
    return downloads, dropped


def fetch_page(url: str, cookie: str) -> str:
    """Live default: the download page, or its statdownload check, read as
    the logged-in fan."""
    timeout = STAT_TIMEOUT if "/statdownload/" in url else PAGE_TIMEOUT
    try:
        response = requests.get(
            url, headers={"User-Agent": USER_AGENT, "Cookie": cookie}, timeout=timeout
        )
    except requests.RequestException as exc:
        # The URL is signed; name the page without it.
        raise BandcampError(
            f"could not reach Bandcamp's download page: {type(exc).__name__}"
        ) from None
    if response.status_code >= 400:
        raise BandcampError(f"Bandcamp returned {response.status_code} for a download page")
    return response.text

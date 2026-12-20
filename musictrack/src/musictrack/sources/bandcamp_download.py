"""From a queued backlog row to a FLAC link dee can fetch.

Each purchase's download page is HTML with the downloads in a `data-blob`
attribute: HTML-escaped JSON listing every format with a signed URL. That URL
serves the zip directly, with no cookie, so only it ever leaves this machine.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import requests

from musictrack.errors import BandcampError
from musictrack.models import AlbumRef
from musictrack.sources.bandcamp import USER_AGENT
from musictrack.sources.bandcamp_models import Purchase

BLOB = re.compile(r'data-blob="([^"]*)"')


@dataclass(frozen=True)
class Download:
    """One album to fetch. `url` is signed, so it stays out of repr."""

    ref: str
    artist: str
    album: str
    size_mb: str
    url: str = field(repr=False)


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


def _reason(purchase: Purchase | None) -> str | None:
    """Why a row can't be fetched without reading its page, if it can't."""
    if purchase is None:
        return "not in the live collection"
    if purchase.track:
        return "track purchase, fetch by hand"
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
            try:
                link = flac_link(fetch_page(purchase.download_page))
            except BandcampError as problem:
                link, reason = None, f"download page failed: {problem}"
            if link is not None:
                downloads.append(Download(row.ref, row.artist, row.album, link[1], link[0]))
                continue
            reason = reason or "no FLAC on the download page"
        dropped.append(Dropped(row.ref, row.artist, row.album, reason))
    return downloads, dropped


def fetch_page(url: str, cookie: str) -> str:
    """Live default: the download page, read as the logged-in fan."""
    try:
        response = requests.get(
            url, headers={"User-Agent": USER_AGENT, "Cookie": cookie}, timeout=30
        )
    except requests.RequestException as exc:
        # The URL is signed; name the page without it.
        raise BandcampError(
            f"could not reach Bandcamp's download page: {type(exc).__name__}"
        ) from None
    if response.status_code >= 400:
        raise BandcampError(f"Bandcamp returned {response.status_code} for a download page")
    return response.text

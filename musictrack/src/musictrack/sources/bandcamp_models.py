"""Bandcamp's items, reduced to what this tool reads from them."""

from __future__ import annotations

from dataclasses import dataclass, field

from musictrack.models import AlbumRef


@dataclass(frozen=True)
class Summary:
    """What the account says it holds, before anything is paged."""

    fan_id: int
    purchased: int
    wishlisted: int


@dataclass(frozen=True)
class Purchase:
    """One bought item, as much as downloading it needs.

    `item_id` is the same value the backlog stores as `AlbumRef.ref`.
    `download_page` is signed, so it stays out of repr and out of tracebacks.
    """

    item_id: str
    track: bool
    downloadable: bool
    download_page: str | None = field(default=None, repr=False)


def to_ref(item: dict, source: str) -> AlbumRef:
    item_id = item.get("item_id")
    return AlbumRef(
        source=source,
        artist=item.get("band_name") or "",
        album=item.get("item_title") or "",
        ref=str(item_id) if item_id is not None else "",
        url=item.get("item_url") or "",
    )


def to_purchase(item: dict, links: dict[str, str]) -> Purchase:
    """Bandcamp files each download page under the sale's type and id, which
    never equal `item_id`: 0 of 100 live items had them match.

    `has_digital_download` is not read: it was None on all 398 live items,
    digital albums included."""
    key = f"{item.get('sale_item_type')}{item.get('sale_item_id')}"
    return Purchase(
        item_id=str(item.get("item_id")),
        track=item.get("tralbum_type") == "t",
        downloadable=bool(item.get("download_available") and not item.get("is_preorder")),
        download_page=links.get(key),
    )


def to_tracks(item: dict, tracklists: dict[str, list[dict]]) -> list[AlbumRef]:
    """An album purchase's tracks, in order. Each entry's `file` holds stream
    URLs and is never read. A track purchase is one file, so it has none."""
    if item.get("tralbum_type") != "a":
        return []
    item_id = str(item.get("item_id"))
    return [
        AlbumRef(
            source="bandcamp-tracks",
            artist=entry.get("artist") or "",
            album=entry.get("title") or "",
            ref=item_id,
            group=item_id,
        )
        for entry in tracklists.get(f"a{item.get('tralbum_id')}") or []
    ]

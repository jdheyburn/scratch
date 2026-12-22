"""Talking to Bandcamp. The transport is injected; nothing here reaches the
internet."""

import pytest

from musictrack.errors import BandcampError
from musictrack.sources.bandcamp import BandcampClient, Purchase, to_ref


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, cookie, payload=None):
        self.calls.append((method, url, payload))
        if not self.responses:
            raise AssertionError(f"unexpected extra request: {method} {url}")
        return self.responses.pop(0)


def client(transport):
    return BandcampClient("identity=x; js_logged_in=1", request=transport, pause=0)


def summary_body(purchased=2, wishlisted=1):
    lookup = {f"p{i}": {"purchased": True} for i in range(purchased)}
    lookup.update({f"w{i}": {"purchased": False} for i in range(wishlisted)})
    return {"fan_id": 4242, "collection_summary": {"tralbum_lookup": lookup}}


def item(
    item_id,
    title="An Album",
    band="An Artist",
    item_type="album",
    *,
    sale_item_type="c",
    sale_item_id=None,
    tralbum_type="a",
    tralbum_id=None,
    download_available=True,
    has_digital_download=None,
    is_preorder=False,
):
    return {
        "item_id": item_id,
        "item_type": item_type,
        "band_name": band,
        "item_title": title,
        "item_url": f"https://example.bandcamp.com/album/{item_id}",
        "token": f"{item_id}::a::",
        "sale_item_type": sale_item_type,
        "sale_item_id": item_id + 1 if sale_item_id is None else sale_item_id,
        "tralbum_type": tralbum_type,
        "tralbum_id": item_id if tralbum_id is None else tralbum_id,
        "download_available": download_available,
        "has_digital_download": has_digital_download,
        "is_preorder": is_preorder,
    }


def page(items, more=True, last=None, redownload_urls=None, tracklists=None):
    return {
        "items": items,
        "more_available": more,
        "last_token": last or (items[-1]["token"] if items else None),
        "redownload_urls": redownload_urls or {},
        "tracklists": tracklists or {},
    }


STREAM = "https://t4.bcbits.com/stream/abc/mp3-128/1?token=SECRET"


def entry(number, title, artist="An Artist"):
    """One tracklist entry, with the fields the live API sends."""
    return {
        "id": 900 + number,
        "title": title,
        "artist": artist,
        "track_number": number,
        "duration": 300.0,
        "file": {"mp3-v0": STREAM},
    }


def test_the_summary_separates_purchases_from_wishes():
    transport = FakeTransport([summary_body(purchased=377, wishlisted=845)])
    found = client(transport).summary()
    assert found.fan_id == 4242
    assert (found.purchased, found.wishlisted) == (377, 845)


def test_a_logged_out_session_is_reported_as_expired_credentials():
    """Bandcamp answers an anonymous request with HTTP 200 and no fan, so a
    stale cookie otherwise looks like an account with nothing in it."""
    transport = FakeTransport([{"collection_summary": {}}])
    with pytest.raises(BandcampError) as problem:
        client(transport).summary()
    assert "log" in str(problem.value).lower() or "expired" in str(problem.value).lower()


def test_the_cookie_never_appears_in_an_error():
    transport = FakeTransport([{"collection_summary": {}}])
    with pytest.raises(BandcampError) as problem:
        client(transport).summary()
    assert "js_logged_in" not in str(problem.value)


def test_a_cycling_cursor_stops_instead_of_looping():
    """The real collection endpoint returns to an earlier token after about
    four pages and keeps saying more_available, serving the same items for
    ever. Followed naively this read 1497 rows holding 377 items."""
    first = page([item(1), item(2)])
    repeat = page([item(1), item(2)])
    transport = FakeTransport([summary_body(purchased=2, wishlisted=0), first, repeat])
    found = client(transport).collection()
    assert [r.ref for r in found] == ["1", "2"]


def test_a_short_read_is_an_error_rather_than_a_quiet_wrong_answer():
    """The summary says how many purchases exist. Reading fewer means records
    were lost, and a lost record reads as `not in the library`."""
    transport = FakeTransport(
        [summary_body(purchased=9, wishlisted=0), page([item(1)], more=False)]
    )
    with pytest.raises(BandcampError) as problem:
        client(transport).collection()
    assert "9" in str(problem.value)


def test_items_become_refs_carrying_the_source_id():
    transport = FakeTransport(
        [
            summary_body(purchased=1, wishlisted=0),
            page([item(7, "Interstate", "Monolake")], more=False),
        ]
    )
    [ref] = client(transport).collection()
    assert (ref.source, ref.artist, ref.album, ref.ref) == (
        "bandcamp-collection",
        "Monolake",
        "Interstate",
        "7",
    )


def test_the_wishlist_is_read_from_its_own_endpoint():
    transport = FakeTransport(
        [summary_body(purchased=0, wishlisted=1), page([item(3)], more=False)]
    )
    client(transport).wishlist()
    _, url, _ = transport.calls[1]
    assert url.endswith("/wishlist_items")


def test_a_missing_item_id_becomes_an_empty_ref_not_the_string_none():
    """A dismissal keyed off the literal text 'None' would hide every item
    missing an id under one dismissal."""
    ref = to_ref({"band_name": "An Artist", "item_title": "An Album"}, "bandcamp-collection")
    assert ref.ref == ""


def test_a_single_default_run_reads_the_summary_once():
    """collection() and wishlist() both need the summary. A default reconcile
    run calls both, and that must not mean two identical GETs."""
    transport = FakeTransport(
        [
            summary_body(purchased=1, wishlisted=1),
            page([item(1)], more=False),
            page([item(2)], more=False),
        ]
    )
    account = client(transport)
    account.collection()
    account.wishlist()
    summary_calls = [call for call in transport.calls if call[1].endswith("collection_summary")]
    assert len(summary_calls) == 1


def test_an_unusable_summary_is_an_error_not_a_silent_zero():
    """A summary with no tralbum_lookup at all would make `expected` 0, and a
    lost paged read of 0 never trips the shortfall guard."""
    transport = FakeTransport([{"fan_id": 4242, "collection_summary": {}}])
    with pytest.raises(BandcampError):
        client(transport).summary()


def link(n):
    return f"https://bandcamp.com/download?from=collection&payment_id={n}&sig=SIG"


def purchases_from(items, redownload_urls):
    transport = FakeTransport(
        [
            summary_body(purchased=len(items), wishlisted=0),
            page(items, more=False, redownload_urls=redownload_urls),
        ]
    )
    return client(transport).purchases()


def test_purchases_key_download_pages_by_sale_id():
    """`item_id` is what the backlog stores, but Bandcamp files each download
    page under the sale's type and id: 0 of 100 live items had them equal."""
    items = [
        item(10, sale_item_type="c", sale_item_id=11),
        item(20, sale_item_type="p", sale_item_id=21),
    ]
    found = purchases_from(items, {"c11": link(1), "p21": link(2)})
    assert [p.item_id for p in found] == ["10", "20"]
    assert [p.download_page for p in found] == [link(1), link(2)]


def test_purchase_without_a_redownload_key_has_no_page():
    [found] = purchases_from([item(10)], {})
    assert found.download_page is None


@pytest.mark.parametrize(
    ("overrides", "track", "downloadable"),
    [
        ({}, False, True),
        ({"tralbum_type": "t"}, True, True),
        ({"is_preorder": True}, False, False),
        ({"download_available": False}, False, False),
        # Live Bandcamp leaves this None on every item, digital albums included.
        ({"has_digital_download": None}, False, True),
    ],
)
def test_purchase_flags(overrides, track, downloadable):
    [found] = purchases_from([item(10, **overrides)], {"c11": link(1)})
    assert (found.track, found.downloadable) == (track, downloadable)


def test_download_page_hidden_from_repr():
    found = Purchase(item_id="10", track=False, downloadable=True, download_page=link(1))
    assert "sig" not in repr(found)


def test_purchases_merge_links_across_pages():
    transport = FakeTransport(
        [
            summary_body(purchased=2, wishlisted=0),
            page([item(10)], redownload_urls={"c11": link(1)}),
            page([item(20)], more=False, redownload_urls={"c21": link(2)}),
        ]
    )
    found = client(transport).purchases()
    assert [p.download_page for p in found] == [link(1), link(2)]


def test_tracks_lists_each_album_purchase_track():
    """Bandcamp keys a tracklist by type and tralbum id, as in `a41216582`."""
    tracklists = {"a7": [entry(1, "The Milky Sea"), entry(2, "Gift Song")]}
    transport = FakeTransport(
        [summary_body(purchased=1, wishlisted=0), page([item(7)], False, tracklists=tracklists)]
    )
    rows = client(transport).tracks()
    assert [(r.source, r.album, r.ref, r.group) for r in rows] == [
        ("bandcamp-tracks", "The Milky Sea", "7", "7"),
        ("bandcamp-tracks", "Gift Song", "7", "7"),
    ]
    assert rows[0].artist == "An Artist"


def test_a_track_purchase_has_no_tracklist_rows():
    tracklists = {"t7": [entry(1, "BIOS")]}
    transport = FakeTransport(
        [
            summary_body(purchased=1, wishlisted=0),
            page([item(7, tralbum_type="t")], False, tracklists=tracklists),
        ]
    )
    assert client(transport).tracks() == []


def test_no_stream_url_is_kept():
    tracklists = {"a7": [entry(1, "The Milky Sea")]}
    transport = FakeTransport(
        [summary_body(purchased=1, wishlisted=0), page([item(7)], False, tracklists=tracklists)]
    )
    [row] = client(transport).tracks()
    assert "SECRET" not in repr(row)


def test_collection_and_tracks_share_one_paged_read():
    tracklists = {"a7": [entry(1, "The Milky Sea")]}
    transport = FakeTransport(
        [summary_body(purchased=1, wishlisted=0), page([item(7)], False, tracklists=tracklists)]
    )
    reader = client(transport)
    reader.collection()
    reader.tracks()
    assert len(transport.calls) == 2

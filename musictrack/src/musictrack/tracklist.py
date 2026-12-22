"""Whether a backlog match holds the release Bandcamp sold.

A name match says two records are called the same. The tracklist says whether
they are the same: Hekt - Forever and Palms Trax - Forever share a title and
one track. So a match by name is re-judged against what beets holds.

The share that decides is of beets' titles found in Bandcamp's list, never the
other way round. 36 - Ablyss lists 57 tracks and beets holds 21, all of them on
the list: 21/57 reads as a different release, 21/21 as the partial it is.
Measured on the live library, every genuine match scored at least 5/7 this way
and every wrong one at most 1/4.

A match by Bandcamp id or page address is already proven, and its titles can
differ wholesale (Healing Sounds I spells every track `Title [Artist]`), so
only its track count is compared.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Sequence

from musictrack.match import ABSENT, OWNED, PARTIAL, Match
from musictrack.models import AlbumRef

THRESHOLD = 0.5
IDENTITY_TIERS = ("bandcamp-id", "bandcamp-url")


def normalise(title: str) -> str:
    """One spelling for the ways shops and taggers write the same track."""
    s = unicodedata.normalize("NFKD", title.lower()).encode("ascii", "ignore").decode()
    s = re.sub(r"^\s*([a-d]\d+|\d+)[.)]?\s+", "", s)
    s = re.sub(r"[\(\[]?\b(feat|ft|featuring)\b\.?[^)\]]*[\)\]]?", " ", s)
    s = re.sub(r"\[[^\]]*(bonus|digital)[^\]]*\]|\((bonus|digital)[^)]*\)|^bonus:?", " ", s)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def readings(title: str) -> set[str]:
    """The title, and the title without an `Artist - ` or `Artist-` prefix,
    which compilations put in front of every track."""
    found = {normalise(title)}
    for separator in (" - ", "-"):
        if separator in title:
            found.add(normalise(title.split(separator, 1)[1]))
            break
    return found - {""}


def _keys(titles: Iterable[str]) -> set[str]:
    return {reading for title in titles for reading in readings(title)}


def listed_titles(rows: Sequence[AlbumRef]) -> dict[str, list[str]]:
    """Each purchase's track titles, in Bandcamp's order."""
    found: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        found[row.ref].append(row.album)
    return dict(found)


def judge(match: Match, listed: Sequence[str], held: Sequence[str]) -> Match:
    """Owned, partial, or (for a name match) a different release: absent.

    Left alone when there is nothing to compare: no tracklist, nothing known
    to be held, or an identity match to a single track."""
    found = match.library
    if not listed or not held or found is None:
        return match
    identity = match.tier in IDENTITY_TIERS
    if identity and found.source != "beets":
        return match
    if not identity:
        listed_keys = _keys(listed)
        agreeing = sum(1 for title in held if readings(title) & listed_keys)
        if agreeing / len(held) < THRESHOLD:
            return Match(ABSENT)
    if len(held) < len(listed):
        held_keys = _keys(held)
        missing = tuple(title for title in listed if not readings(title) & held_keys)
        return Match(PARTIAL, found, match.tier, len(held), len(listed), missing)
    return Match(OWNED, found, match.tier)

# Backlog

Deliberately deferred work, and small findings parked rather than fixed.
Recorded here so the decision is visible rather than lost. Each item names
where it came from — a spec's Deferred section, or a review finding — so the
reasoning can be checked rather than taken on faith.

## Shipped

- **Judging purchases by their tracklists** (2026-12-22). Every backlog row
  is re-judged against Bandcamp's tracklist for the purchase. A name match
  where under half of beets' titles are on the list is a different release,
  so it's absent and (G)et can fetch it: Hekt - Forever had matched Palms
  Trax - Forever by title alone. An album where beets holds fewer tracks than
  Bandcamp lists is partial, walked after the absent rows with the missing
  titles named; (K)eep hides one until Bandcamp's track count changes, which
  is how a label adding tracks after release resurfaces. Replaces walking
  the "worth a look" rows, which this left holding only track purchases.
- **Get missing Bandcamp purchases** (2026-12-20). The backlog walk offers
  (G)et on each "not found" row. Queued albums download as FLAC on dee, go
  through a supervised `beet import`, and are verified by beets' `added`
  time before their downloads are deleted and Plex rescans their folders.
  Leftovers are offered before the next walk.
- **Plex album links** (2026-09-27). Every library match `reconcile` shows,
  in the walk and in `--include-dismissed`, now links to its album in Plex,
  read from Plex's own database on dee over SSH. A match on a single track
  links to the album the track is on, since a track has no album page of its
  own to open. A Plex read that fails only warns; the report still runs
  without links.
- **Raindrop dedupe** (PR #2, 2026-09-03). Exact-URL dedupe and filing into
  the `music` collection.
- **reconcile + dismiss** (PR #3, 2026-09-07). Compares the Bandcamp
  wishlist, Bandcamp collection, Spotify "To Listen", and the beets library.
- **Source cache** (PR #4, 2026-09-08). `reconcile` answers from a local
  copy by default; `--refresh` forces a refetch.
- **Empty-title match bug** (PR #5, 2026-09-09). A title with no ASCII
  equivalent folded to the same key as a genuinely blank library title,
  producing false "worth a look" matches. Fixed by refusing to match on an
  empty folded key.
- **Raindrop fuzzy dedupe** (PR #7, 2026-09-10). Cross-shop duplicates — the
  same album bookmarked on Bandcamp and also Boomkat, Bleep, Phonica, or
  Rubadub — are found by parsing each shop's page-title shape and matched
  with the same loose-album, agreeing-artist rules `reconcile` already uses
  against beets. A Bandcamp copy is kept when a group has one. The final
  review caught and fixed two real problems before merge: the confirm
  table was truncating the shop URLs a human needs to catch a wrong
  grouping, and three same-artist releases (a two-part release, a remix,
  a reconfiguration) were being wrongly merged by the same bracket-stripping
  that lets format tags like "LP" match across shops.
- **Interactive `dedupe` confirms** (PR #9, 2026-09-10). Raised after PR #7 shipped
  fuzzy matching, which carries more false-positive risk per group than the
  exact-URL case — a single bulk "Delete N duplicates?" made it easy to
  approve well over a hundred deletions on the strength of skimming one
  table. Replaced with a walk that confirms each duplicate group on its own;
  there was no remaining use for the bulk confirm, so it was removed rather
  than kept behind a flag. Stray filing still gets one confirm at the end,
  since strays aren't duplicate groups and don't carry that risk.
- **Separate raindrop-entry links** (PR #11, 2026-09-11). The shop link and
  the raindrop-entry link were sharing one cell — visible text was the shop
  URL, but the href pointed at the Raindrop entry. Split into two hyperlinked
  columns in the confirm panel and the fuzzy-match preview: the shop link
  opens the shop page it names, and a new `raindrop` column carries a short
  `open ↗` link straight to the entry.
- **Raindrop as a reconcile want source** (PR #13, 2026-09-11). Raindrop
  bookmarks (tagged `music`, minus anything `parse_release` can't identify)
  join the Bandcamp wishlist and Spotify "To Listen" as a third want,
  compared against beets and the Bandcamp collection the same way. Live-run
  on the real account: 83 Raindrop bookmarks correctly surfaced as already-
  owned wants.
- **Interactive `reconcile`** (2026-09-13). Every row `reconcile` shows —
  wants you already have, worth a look, and the backlog's not-found rows —
  is now walked one at a time with an inline confirm-to-dismiss (optional
  reason), the same pattern `dedupe` already used for duplicate groups.
  Replaces the old flow of reading a static table and then running a
  separate `dismiss <source>:<ref>` for anything wrong. `--include-dismissed`
  keeps the old static table, since it's an audit view rather than a place
  to make new decisions.

## Open

### Raindrop

1. **A count-vs-records-read check in `raindrop.py`.** Makes a mid-read page
   skip visible instead of silent. Blocked on the file sitting at 198 of its
   200-line layout cap — something else has to move out first.
2. **50 Raindrop links filed as "music" are Bandcamp Daily articles, not
   releases** (best-of lists, scene reports, album-of-the-day reviews — all
   on `daily.bandcamp.com`, counted live 2026-09-11). `parse_release`
   already refuses that whole domain, so these produce no false identity for
   `reconcile`'s Raindrop source. What's still open is `dedupe`, which has
   no way to tell one of these from a real release and files them as
   ordinary stray music links.
3. **Same-artist reissue/remaster/pre-order titles aren't fuzzy-matched, by
   design.** The bracket-stripping that lets `Album LP` match `Album` across
   shops also strips genuine edition differences, so the guard added after
   PR #7's final review refuses any pair where that stripped text differs —
   which correctly keeps `(Part 1)` away from `(Part 2)`, but also keeps a
   `(Remastered)` or `(Reissue)` copy from matching its plain counterpart.
   Accepted as-is (three known misses on the real account) rather than
   building a list of "noise" words to special-case, matching how
   `reconcile`'s own matching already accepts this exact tension elsewhere.
4. **Some shop links have gone dead (404) since they were saved** — seen on
   Phonica, where a product page's URL scheme changed and the old link no
   longer resolves. `dedupe` has no way to notice today: it never fetches a
   link, only reads the title Raindrop already cached at save time. Idea
   floated: when a dead link surfaces in a group, look the album up on
   Bandcamp and replace it with a fresh Bandcamp bookmark rather than leaving
   the 404 behind. Not scoped — needs a design for detecting "dead" (a fetch
   per link is new I/O this tool has avoided so far) and for the Bandcamp
   lookup (search by parsed artist/album, confidence threshold, what happens
   on no match).

### Matching

1. **Bundle titles are reported as owned on a partial match.** A title like
   `Fragments + Distancing`, where one half is in the library and the other
   isn't, is currently counted owned on the strength of the first half alone
   — a false positive risk in the "owned" bucket, which is otherwise close to
   fully trustworthy.
2. **Title-only fallback widening, measured but not applied.** Also checking
   the track indexes and the variant titles (not just the candidate's own
   album title) would move 90 rows from absent to possible: 48 on the
   Bandcamp wishlist, 42 on Spotify. Not applied because nobody has evaluated
   the behaviour change on its own.
3. **Title-only generic-word noise.** Live review of the "worth a look"
   rows (2026-09-09) found the `title-only` tier — which drops the artist
   check entirely — produces false matches whenever a candidate's title is a
   single common word or bare number (`Faith`, `Fire`, `1`, `Forever`,
   `Birds`, `Untitled`...). A length or word-count heuristic might cut this
   without losing real matches, but a quick check shows it wouldn't cleanly
   separate short real titles (`RÁS`, `Plush V`) from short noise (`X`,
   `Faith`) — needs measuring against the fixture set before it's applied,
   same as item 2.

4. **The wants report still judges by name only.** Tracklists decide the
   backlog since 2026-12-22. Whether the wishlist, Spotify and Raindrop
   sources can supply a tracklist to run the same check hasn't been looked at.

### Cache

1. **A `musictrack cache` command** to inspect or clear the cache.
   `--refresh` and deleting the database file cover both today.
2. **Cache the Bandcamp summary counts** to detect drift without a full
   refetch — "your wishlist has grown by 3 since this cache." One cheap
   request against a source whose count is already read, but an unmeasured
   behaviour change.

### Smaller

1. `AlbumRef.source` doesn't round-trip cleanly through the cache.
2. `Gathered.fetched` is written but never read.
3. `describe_age(None)` and `is_stale(None)` disagree on how they treat
   "never fetched."
4. The gathering spinner shows one message for all sources rather than
   per-source progress.
5. One command-level test name overstates what it actually asserts
   (`test_reconcile.py`).
6. Plex rows whose artist or title contains a literal `@@` are dropped, so
   the match gets no link (same trade-off as the beets dumps).
7. The Plex queries use bare `metadata_type`/`section_type` numbers (9
   album, 10 track, 8 music section).
8. `PlexIndex.links()` treats any source other than `beets-track` as an
   album hit.

### Getting purchases

Deferred from the (G)et design, 2026-12-20:

1. **Track purchases.** (G)et drops them with "fetch by hand": they're a
   single file, not a zip, and import as a beets singleton.
2. **Polling a zip Bandcamp is still building.** (G)et asks `statdownload`
   for every album and downloads its `download_url`; a link bought through a
   bundle only serves the zip that way. When the answer isn't "ok", (G)et
   drops the album with "try later" rather than polling. Every live answer
   so far has been "ok".
3. **Leftovers with awkward names.** A folder in pending whose name starts
   with `.` is never listed; one starting with `-` breaks `beet import`.
   (G)et never names folders that way, but a hand-made one could.
4. **Dropping a leftover.** The prompt can only import every leftover or
   none. One that beets skips as a duplicate comes back every run until it's
   deleted on dee by hand.
5. **Rescan status codes.** A folder Plex refuses is reported without the
   HTTP status it answered with.
6. **Verify failures lose the summary.** If the ssh read in verify fails,
   the failures listed before it aren't repeated at the end.
7. **Control characters in a download URL.** `curl_config` escapes quotes
   and backslashes but doesn't reject a newline. Bandcamp's signed URLs
   never contain one.
8. **Ending the walk early.** There's no key that stops the walk and still
   gets what's queued so far.
9. **A stray `response.json` in pending.** beets' Bandcamp plugin writes its
    search response into the directory `beet import` runs from, which is
    `pending/bandcamp`. It's harmless and not listed as a leftover, but it
    stays there until deleted by hand.

## Deliberately out of scope

Not backlog — decided against, recorded so it isn't re-proposed without a
reason to revisit:

- **Unsupervised writes to the library.** beets is written only through its
  own `beet import`, with a human at the prompt, when (G)et imports a
  purchase. Bandcamp has no published write API and is never written to.
- **Spotify saved albums.** A saved album means the opposite of a want.

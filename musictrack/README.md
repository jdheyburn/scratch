# musictrack

Keeps the places new music is tracked in agreement with each other.

New records arrive by record store newsletter and Bandcamp email, get
bookmarked in Raindrop, and end up bought on vinyl, wishlisted on Bandcamp, or
added to Spotify. Four places hold overlapping state. This tool reconciles
them, starting with Raindrop.

## Requirements

- `uv`
- A Raindrop personal test token at `~/.config/raindrop/token`
- For (G)et: `curl` and `unzip` on dee, and passwordless `sudo` there, which
  the Plex rescan uses to read Plex's token without it leaving dee

## Install

```sh
uv tool install --from . musictrack   # puts `musictrack` on PATH
uv run musictrack raindrop dedupe     # or run it straight from the checkout
```

## The token

Create an app at [the app management console](https://app.raindrop.io/settings/integrations),
open it, and copy its **Test token**. There is no OAuth flow: the tool only
ever reads one account, its own.

```sh
mkdir -p ~/.config/raindrop
read -s t && printf %s "$t" > ~/.config/raindrop/token
chmod 600 ~/.config/raindrop/token
```

## Commands

```text
musictrack raindrop dedupe [--dry-run]               remove duplicate music bookmarks, file the strays
musictrack reconcile [--wants|--backlog] [--refresh] what you want against what you already have
musictrack dismiss <source>:<ref>                    stop reporting one row
```

### dedupe

Reads every bookmark in the account, works out the whole plan, and shows it as
one table before writing anything.

```text
2021 raindrops read
┏━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ action                 ┃ count ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━┩
│ duplicate groups       │   146 │
│ raindrops to delete    │   149 │
│ survivors gaining tags │     1 │
│ survivors to file      │    69 │
│ stray links to file    │   582 │
└────────────────────────┴───────┘
```

Then it walks the 146 groups one at a time: each gets its own small panel
(what survives, what would be removed, and whether the match is an exact URL
or a fuzzy title match) and its own `Apply this group? [y/N]` prompt. Each
shop link sits next to its own `raindrop` column — an `open ↗` link, in a
terminal with hyperlink support, straight to that bookmark's entry in the
Raindrop app, kept apart from the shop link so each URL opens what it says it
does. Approving one group doesn't drag the rest along with it, and declining
one leaves just that group's extras in place. Filing the strays is a separate
confirmation after every group has been walked. `--dry-run` prints the table
and the fuzzy-match preview, then stops before any of that.

**What counts as a music link.** Anything tagged `music`, or filed in the
`music` collection. Roughly half the music bookmarks are tagged but sitting in
Unsorted, so neither test catches them all on its own.

The read is wider than that. Every bookmark in the account is paged, because a
music link stranded in Unsorted cannot be found by asking for the `music`
collection. Everything read is then filtered through the rule above, so nothing
outside the music set is ever written: no tag change, no move, no delete.

**What counts as the same link.** URLs are compared after being normalised:
`https`, lowercase host, no `www.`, no trailing slash, no fragment, tracking
params dropped, remaining params sorted. Only the last of those rules currently
finds anything — bleep.com sends the same release with and without a `_kx`
param — but the rest cost nothing.

**What counts as the same release, across shops.** Bandcamp, Boomkat, Bleep,
Phonica, and Rubadub each write the page title in a fixed shape (`Album |
Artist` on Bandcamp, `Artist - Album - Boomkat` on Boomkat, and so on), so an
artist and album can be read out of it without fetching anything beyond what
Raindrop already fetched. Two raindrops with a loosely matching album and an
agreeing artist are treated as the same release, wherever they were saved
from. This is weaker evidence than a shared URL, so the table gets a second
block naming what matched before you're asked to confirm.

**Which copy survives.** A Bandcamp copy if the group has one, otherwise the
oldest. Then its tags absorb any real tag its duplicates carried, and if it
was in Unsorted it moves to `music`. A survivor already filed in some other
collection is left where it is.

Date tags — `12/07/2026`, `June 25 2024` — record when a batch was saved, so
they are never copied from one bookmark onto another.

**Deletes go to Trash**, not permanent removal, so a run you regret is
recoverable in the Raindrop UI.

### reconcile

Reads the Bandcamp wishlist, the Spotify "To Listen" playlist, Raindrop
bookmarks, and the beets library, then walks what you want that you already
own and what you bought that never made it into the library, one row at a
time: (S)kip leaves it for next time, (D)ismiss hides it from future
reports, and every row also offers (X) to clear the entry itself — a
Raindrop bookmark and a Spotify playlist entry are deleted for real, through
their own APIs; Bandcamp has none, so its (X) prints the wishlist page and
asks you to confirm you removed it there yourself. `--wants` and
`--backlog` each walk one half of the report on their own; with neither,
both walk.

#### Getting a missing purchase

Each "bought, not found in the library" row also offers (G)et, which queues
the album. Nothing downloads during the walk. When it ends, you see the queue
and answer once:

```text
2 album(s) queued
  Barker - Utility
  Loidis - From The Toolkit Of Lovers
Download and import 2 album(s)? [y/N]:
```

On yes, for each album:

1. The FLAC download link is read from its Bandcamp download page, with your
   cookie, on this machine. Preorders and merch-only items are reported and
   dropped here. A track purchase is fetched as a bare FLAC and imported as a
   beets singleton.
2. dee downloads and unzips it into
   `/mnt/nfs/media/pending/bandcamp/<Artist - Album (id)>`. Only the signed
   link goes to dee, on curl's stdin; the cookie never leaves this machine.
3. One `ssh -t` session runs `beet import` per album and you answer each
   prompt as usual. Bandcamp downloads have no release id to pin, so beets
   searches and you pick.
4. An album counts as imported when beets added at least as many tracks as
   the download held, during that album's own import. Skipping it at the
   prompt never counts, even if an older copy is already in the library.
5. Imported albums' downloads are deleted (Bandcamp keeps every purchase
   available to download again), and Plex is asked to rescan just their
   folders.

One album failing never stops the rest. A download beets didn't take stays in
`pending/bandcamp`, and the next backlog run offers to import it before the
walk starts. beets is only ever written to through its own `beet import`,
with you at the prompt.

#### How a purchase counts as owned

The backlog checks three things in order: the purchase's Bandcamp id in the
beets field `bandcamp_id`, its page address in `mb_albumid` (`mb_trackid` for a
track), then its artist and title. The first two survive a rename at the
import prompt or a retag later; a name match doesn't, and is then judged by
tracklist.

(G)et stamps `bandcamp_id` on every import with `beet import --set`. Albums
tagged through beets' Bandcamp plugin carry the page address already. An
album tagged from Discogs or MusicBrainz has neither, because `mb_albumid`
holds that service's own id. Stamp one by hand once its name match is
confirmed:

```sh
beet modify -a -W -y id:<beets album id> bandcamp_id=<Bandcamp item id>
beet modify -W -y id:<beets item id> bandcamp_id=<Bandcamp item id>  # a single track
```

`-W` leaves the audio files alone: the field lives only in the beets
database.

Each library match also links to its album in Plex, opened in the server's
own web app at the address in `~/.config/plex/url` (just the scheme and host,
e.g. `https://plex.example`). Without that file the run warns and shows no
links. A match on a single track links to the album that track is on, which is
how a generic title like "Untitled" matching an unrelated record shows
itself. Plex is read from its own database on dee over SSH, read-only, with no
token; if that read fails, the run warns and carries on without links. A newly
imported record gets no Plex link until `--refresh plex`, since `--refresh
beets` leaves the Plex copy as it was.

The first run reads every source live and keeps a local copy. Later runs
answer from that copy instead of reading the accounts again, so every report
opens with a line naming each source and how old its copy is. `--refresh
all|beets|bandcamp|spotify|raindrop|plex` refetches before reporting, either
everything or just the one named source.

The Raindrop token from [the token setup above](#the-token) is reused here.
Two more credentials are needed, since this also reads two accounts beyond
Raindrop:

- A Bandcamp cookie jar at `~/.config/bandcamp/cookie`, mode 600. Log in at
  bandcamp.com in Firefox, then copy the whole jar; the `identity` cookie on
  its own answers as a logged-out visitor. The tool prints the exact command
  the first time it can't find one.
- A Spotify client id and secret, at `~/.config/spotify/client_id` and
  `~/.config/spotify/client_secret`, both mode 600, from an app registered at
  the [Spotify developer dashboard](https://developer.spotify.com/dashboard)
  with redirect URI `http://127.0.0.1:8888/callback`. The playlist-modify
  scope needed for (X) means the cached login no longer matches what's
  requested, so the next run that touches Spotify at all re-triggers the
  same one-time browser login as the very first run, not just a run that
  deletes something.

The two reports carry different weight. Owned rows are statements: an exact
title with an agreeing artist was right in essentially every one of 338
measured matches. Absent rows are questions: "not found" was wrong nine times
in ten, because a shop and a tagger name the same record differently and every
naming difference reads as absence. A "worth a look" row sits between the two:
not a certain match, and the tier column names the rule that produced it.

Measured 2026-09-03 against the live accounts and library:

```text
source                n     owned   worth a look   absent
Bandcamp wishlist      845      6             19       820
Spotify "To Listen"    675     19             14       642
Bandcamp collection    377    338             28        11
```

Of the original 10 absent collection items, five were genuinely missing from
the library and five were sitting under a different title. An eleventh title
turned out to be a matcher bug rather than a real absence: a title with no
ASCII equivalent folds to the same empty key as a genuinely blank library
title, so a symbol-only Bandcamp title was matching a library album with an
untagged name. Fixed by refusing to match on an empty folded key; the same bug
moved one Spotify row from "worth a look" to absent. (D)ismiss during the walk
does what a separate `musictrack dismiss <source>:<ref> [--reason]` used to
require as an extra step; that command still exists for fixing up a row after
the fact. `reconcile --include-dismissed` shows dismissed rows again, marked
with their reason, without walking them again.

## Development

```sh
uv run --group dev pytest -q      # tests
uv run --group dev ruff check .   # lint
uv run --group dev ruff format .  # format
uv run --group dev ty check       # types
```

All three run on commit via [prek](https://github.com/j178/prek), configured in
`prek.toml`. The repo root is a prek workspace, so these hooks run from this
directory rather than from the repo root.

Decision logic — `identity.py`, `tags.py`, `plan.py` — is pure functions over
frozen dataclasses, so the interesting cases are parametrized tests rather than
mocks. `raindrop.py` takes an injected transport; nothing in the suite reaches
the network. `tests/fixtures/raindrops.json` is a trimmed snapshot of the real
account, and `test_dedupe.py` asserts the plan it produces, so a rule change
that moves the numbers has to be deliberate.

`test_snapshot.py` does the same for `reconcile`, against fixtures built from
the wishlist, the collection, the playlist, and the whole beets library. Those
four counts are the evidence table above; a rule change that moves them has to
be argued for there too.

### Layout

```text
src/musictrack/
  cli.py         the Typer app; registers each command
  commands/      one module per command
  config.py      where the credentials live
  models.py      one bookmark or release, as much of it as this tool needs
  identity.py    what makes two bookmarks the same bookmark
  tags.py        which tags mean something, and what a survivor inherits
  plan.py        what the tool intends to do, before it does any of it
  raindrop.py    the only module that talks to Raindrop
  albumkey.py    what makes two releases the same release
  match.py       which library record a candidate is, if any
  store.py       decisions that outlive a run
  cache.py       a copy of what each source last returned, and its age
  gather.py      where a run's rows come from: the cache, or a live read
  sources/       one module per place music is tracked
  errors.py      every way this tool gives up, in one place
  console.py     the one console every command prints through
```
